//! Bounded TCP/IP adapter for Phonecian advertisement exchange.
//!
//! This adapter is intentionally narrow: one request and one response per TCP
//! connection. It does not provide peer identity or encryption. Deployments
//! must bind it to an authenticated/authorized channel (for example an
//! established mutually authenticated tunnel) before trusting the requester.
//! Frames are length-prefixed and checked before allocation.

use std::io::{self, Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::time::Duration;

use crate::advertisement_transfer::{
    AdvertisementRequest, AdvertisementTransfer, TransferError, MAX_ADVERTISEMENT_BODY_BYTES,
};
use crate::peer_exchange::DiscoveryPacket;
use crate::replay_store::ReplayStore;

const MAX_REQUEST_BYTES: usize = 49;
const FRAME_PREFIX_BYTES: usize = 4;

#[derive(Debug)]
pub enum IpAdapterError {
    Io(io::Error),
    InvalidFrame,
    ResponseRejected,
    Transfer(TransferError),
}

impl std::fmt::Display for IpAdapterError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "Phonecian IP adapter error: {self:?}")
    }
}
impl std::error::Error for IpAdapterError {}
impl From<io::Error> for IpAdapterError {
    fn from(value: io::Error) -> Self {
        Self::Io(value)
    }
}
impl From<TransferError> for IpAdapterError {
    fn from(value: TransferError) -> Self {
        Self::Transfer(value)
    }
}

/// Client-side one-shot TCP exchange. All reads/writes have socket timeouts;
/// response length is validated before allocating its body.
pub fn request_advertisement(
    address: SocketAddr,
    request: AdvertisementRequest,
    now_tick: u64,
    current_tick: impl Fn() -> u64,
    timeout_ticks: u64,
    socket_timeout: Duration,
    replay: &mut ReplayStore,
) -> Result<DiscoveryPacket, IpAdapterError> {
    let request_bytes = request.encode()?;
    let mut transfer = AdvertisementTransfer::new(request, now_tick, timeout_ticks)?;
    let started = std::time::Instant::now();
    let mut stream = TcpStream::connect_timeout(&address, socket_timeout)?;
    stream.set_read_timeout(Some(socket_timeout))?;
    stream.set_write_timeout(Some(socket_timeout))?;
    write_frame(&mut stream, &request_bytes)?;

    let response_len = read_length(&mut stream)?;
    let limit = (request.max_body_bytes as usize).min(MAX_ADVERTISEMENT_BODY_BYTES);
    if response_len == 0 || response_len > limit {
        return Err(IpAdapterError::InvalidFrame);
    }
    let mut body = vec![0u8; response_len];
    stream.read_exact(&mut body)?;

    if started.elapsed() > socket_timeout {
        return Err(IpAdapterError::Io(io::Error::new(
            io::ErrorKind::TimedOut,
            "exchange deadline exceeded",
        )));
    }
    Ok(transfer.accept_response(&body, current_tick(), replay)?)
}

/// Server-side single-connection handler. The callback chooses a response for
/// the decoded request; the adapter independently validates its signature,
/// origin, sequence floor, and size before sending it.
pub fn serve_one<F>(
    listener: &TcpListener,
    socket_timeout: Duration,
    provide: F,
) -> Result<(), IpAdapterError>
where
    F: FnOnce(&AdvertisementRequest) -> Option<Vec<u8>>,
{
    let (mut stream, _) = listener.accept()?;
    stream.set_read_timeout(Some(socket_timeout))?;
    stream.set_write_timeout(Some(socket_timeout))?;

    let request_len = read_length(&mut stream)?;
    if request_len != MAX_REQUEST_BYTES {
        return Err(IpAdapterError::InvalidFrame);
    }
    let mut bytes = [0u8; MAX_REQUEST_BYTES];
    stream.read_exact(&mut bytes)?;
    let request = AdvertisementRequest::decode(&bytes)?;

    let body = provide(&request).ok_or(IpAdapterError::ResponseRejected)?;
    if body.is_empty() || body.len() > request.max_body_bytes as usize {
        return Err(IpAdapterError::InvalidFrame);
    }
    let packet = DiscoveryPacket::decode(&body).map_err(|_| IpAdapterError::ResponseRejected)?;
    let advertisement = &packet.advertisement.advertisement;
    if advertisement.origin != request.origin || advertisement.sequence <= request.after_sequence {
        return Err(IpAdapterError::ResponseRejected);
    }
    write_frame(&mut stream, &body)?;
    Ok(())
}

fn write_frame(stream: &mut TcpStream, bytes: &[u8]) -> Result<(), io::Error> {
    let len = u32::try_from(bytes.len())
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "frame too large"))?;
    stream.write_all(&len.to_be_bytes())?;
    stream.write_all(bytes)?;
    stream.flush()
}

fn read_length(stream: &mut TcpStream) -> Result<usize, IpAdapterError> {
    let mut prefix = [0u8; FRAME_PREFIX_BYTES];
    stream.read_exact(&mut prefix)?;
    let len = u32::from_be_bytes(prefix) as usize;
    if len == 0 || len > MAX_ADVERTISEMENT_BODY_BYTES.max(MAX_REQUEST_BYTES) {
        return Err(IpAdapterError::InvalidFrame);
    }
    Ok(len)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::authenticated_discovery::{node_key_from_public_key, SignedAdvertisement};
    use crate::discovery::{DiscoveryAdvertisement, NodeKey, ServiceHint};
    use ed25519_dalek::SigningKey;
    use std::fs;
    use std::thread;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn replay_path() -> std::path::PathBuf {
        let n = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        std::env::temp_dir().join(format!("phonecian-ip-{n}.bin"))
    }

    fn signed_packet() -> (NodeKey, Vec<u8>) {
        let key = SigningKey::from_bytes(&[17; 32]);
        let origin = node_key_from_public_key(&key.verifying_key().to_bytes());
        let advertisement = DiscoveryAdvertisement {
            origin,
            sequence: 9,
            lease_ticks: 100,
            services: vec![ServiceHint {
                service_id: 3,
                capacity_class: 2,
            }],
        };
        let packet = DiscoveryPacket {
            advertisement: SignedAdvertisement::sign(advertisement, &key).unwrap(),
            hops_remaining: 1,
        };
        (origin, packet.encode().unwrap())
    }

    #[test]
    fn two_independent_tcp_endpoints_exchange_signed_advertisement() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap();
        let (origin, body) = signed_packet();
        let server = thread::spawn(move || {
            serve_one(&listener, Duration::from_secs(2), |_| Some(body)).unwrap();
        });

        let file = replay_path();
        let mut replay = ReplayStore::open(&file, 4).unwrap();
        let request = AdvertisementRequest {
            origin,
            after_sequence: 8,
            request_id: [4; 16],
            max_body_bytes: 1024,
        };
        let received = request_advertisement(
            address,
            request,
            10,
            || 11,
            50,
            Duration::from_secs(2),
            &mut replay,
        )
        .unwrap();
        assert_eq!(received.advertisement.advertisement.sequence, 9);
        assert_eq!(replay.highest(&origin), Some(9));
        server.join().unwrap();
        let _ = fs::remove_file(file);
    }

    #[test]
    fn server_rejects_response_for_wrong_origin() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap();
        let (_, body) = signed_packet();
        let server =
            thread::spawn(move || serve_one(&listener, Duration::from_secs(2), |_| Some(body)));
        let file = replay_path();
        let mut replay = ReplayStore::open(&file, 4).unwrap();
        let request = AdvertisementRequest {
            origin: NodeKey([99; 16]),
            after_sequence: 0,
            request_id: [5; 16],
            max_body_bytes: 1024,
        };
        assert!(request_advertisement(
            address,
            request,
            0,
            || 1,
            10,
            Duration::from_secs(2),
            &mut replay,
        )
        .is_err());
        assert!(server.join().unwrap().is_err());
        let _ = fs::remove_file(file);
    }
}
