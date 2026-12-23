//! Bounded request/response transfer for origin-signed advertisements.
//!
//! Transport-neutral admission only: no sockets, requester authentication, or
//! scheduling. Bind each receiver to an authenticated session, supply a local
//! monotonic tick, cancel on disconnect, and use a single-writer replay store.

use crate::discovery::NodeKey;
use crate::peer_exchange::{DiscoveryPacket, ExchangeError};
use crate::replay_store::{ReplayStore, ReplayStoreError};

const MAGIC: &[u8; 4] = b"PHAR";
const VERSION: u8 = 1;
const REQUEST_LEN: usize = 49;
pub const MAX_ADVERTISEMENT_BODY_BYTES: usize = 16 * 1024;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct AdvertisementRequest {
    pub origin: NodeKey,
    pub after_sequence: u64,
    pub request_id: [u8; 16],
    pub max_body_bytes: u32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TransferError {
    MalformedRequest,
    InvalidLimit,
    Expired,
    Cancelled,
    AlreadyCompleted,
    TooManyBytes,
    WrongOrigin,
    NotNewer,
    Exchange,
    ReplayStore,
}

impl std::fmt::Display for TransferError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "advertisement transfer error: {self:?}")
    }
}
impl std::error::Error for TransferError {}
impl From<ExchangeError> for TransferError {
    fn from(value: ExchangeError) -> Self {
        let _ = value;
        Self::Exchange
    }
}
impl From<ReplayStoreError> for TransferError {
    fn from(value: ReplayStoreError) -> Self {
        let _ = value;
        Self::ReplayStore
    }
}

impl AdvertisementRequest {
    pub fn encode(&self) -> Result<[u8; REQUEST_LEN], TransferError> {
        if self.max_body_bytes == 0 || self.max_body_bytes as usize > MAX_ADVERTISEMENT_BODY_BYTES {
            return Err(TransferError::InvalidLimit);
        }
        let mut out = [0u8; REQUEST_LEN];
        out[..4].copy_from_slice(MAGIC);
        out[4] = VERSION;
        out[5..21].copy_from_slice(&self.origin.0);
        out[21..29].copy_from_slice(&self.after_sequence.to_le_bytes());
        out[29..45].copy_from_slice(&self.request_id);
        out[45..49].copy_from_slice(&self.max_body_bytes.to_le_bytes());
        Ok(out)
    }

    pub fn decode(bytes: &[u8]) -> Result<Self, TransferError> {
        if bytes.len() != REQUEST_LEN || &bytes[..4] != MAGIC || bytes[4] != VERSION {
            return Err(TransferError::MalformedRequest);
        }
        let mut origin = [0; 16];
        origin.copy_from_slice(&bytes[5..21]);
        let mut request_id = [0; 16];
        request_id.copy_from_slice(&bytes[29..45]);
        let request = Self {
            origin: NodeKey(origin),
            after_sequence: u64::from_le_bytes(
                bytes[21..29]
                    .try_into()
                    .map_err(|_| TransferError::MalformedRequest)?,
            ),
            request_id,
            max_body_bytes: u32::from_le_bytes(
                bytes[45..49]
                    .try_into()
                    .map_err(|_| TransferError::MalformedRequest)?,
            ),
        };
        request.encode()?;
        Ok(request)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum TransferState {
    Active,
    Complete,
    Cancelled,
}

/// One-shot response receiver. Deadline is local monotonic time, not remote time.
pub struct AdvertisementTransfer {
    request: AdvertisementRequest,
    deadline_tick: u64,
    received_bytes: usize,
    state: TransferState,
}

impl AdvertisementTransfer {
    pub fn new(
        request: AdvertisementRequest,
        now_tick: u64,
        timeout_ticks: u64,
    ) -> Result<Self, TransferError> {
        request.encode()?;
        if timeout_ticks == 0 {
            return Err(TransferError::InvalidLimit);
        }
        Ok(Self {
            request,
            deadline_tick: now_tick.saturating_add(timeout_ticks),
            received_bytes: 0,
            state: TransferState::Active,
        })
    }

    /// Verifies the origin signature, request binding, byte/deadline limits, and
    /// durable replay high-water before exposing the response to the caller.
    pub fn accept_response(
        &mut self,
        body: &[u8],
        now_tick: u64,
        replay: &mut ReplayStore,
    ) -> Result<DiscoveryPacket, TransferError> {
        match self.state {
            TransferState::Complete => return Err(TransferError::AlreadyCompleted),
            TransferState::Cancelled => return Err(TransferError::Cancelled),
            TransferState::Active => {}
        }
        if now_tick >= self.deadline_tick {
            self.state = TransferState::Cancelled;
            return Err(TransferError::Expired);
        }
        let limit = self.request.max_body_bytes as usize;
        if body.is_empty()
            || body.len() > limit
            || self.received_bytes.saturating_add(body.len()) > limit
        {
            return Err(TransferError::TooManyBytes);
        }
        self.received_bytes += body.len();
        let packet = DiscoveryPacket::decode(body)?;
        let ad = &packet.advertisement.advertisement;
        if ad.origin != self.request.origin {
            return Err(TransferError::WrongOrigin);
        }
        if ad.sequence <= self.request.after_sequence {
            return Err(TransferError::NotNewer);
        }

        // Persist before reporting acceptance. Storage failure exposes no payload.
        replay.advance(ad.origin, ad.sequence)?;
        self.state = TransferState::Complete;
        Ok(packet)
    }

    pub fn cancel(&mut self) {
        if self.state == TransferState::Active {
            self.state = TransferState::Cancelled;
        }
    }
    pub fn is_complete(&self) -> bool {
        self.state == TransferState::Complete
    }
    pub fn received_bytes(&self) -> usize {
        self.received_bytes
    }
    pub fn deadline_tick(&self) -> u64 {
        self.deadline_tick
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::authenticated_discovery::{node_key_from_public_key, SignedAdvertisement};
    use crate::discovery::{DiscoveryAdvertisement, ServiceHint};
    use ed25519_dalek::SigningKey;
    use std::fs;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn path() -> std::path::PathBuf {
        let n = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        std::env::temp_dir().join(format!("phonecian-transfer-{n}.bin"))
    }
    fn packet(seed: u8, sequence: u64) -> DiscoveryPacket {
        let key = SigningKey::from_bytes(&[seed; 32]);
        let origin = node_key_from_public_key(&key.verifying_key().to_bytes());
        let ad = DiscoveryAdvertisement {
            origin,
            sequence,
            lease_ticks: 100,
            services: vec![ServiceHint {
                service_id: 2,
                capacity_class: 1,
            }],
        };
        DiscoveryPacket {
            advertisement: SignedAdvertisement::sign(ad, &key).unwrap(),
            hops_remaining: 0,
        }
    }
    fn request(origin: NodeKey) -> AdvertisementRequest {
        AdvertisementRequest {
            origin,
            after_sequence: 4,
            request_id: [9; 16],
            max_body_bytes: 1024,
        }
    }

    #[test]
    fn request_round_trip_and_limit_validation() {
        let req = request(NodeKey([1; 16]));
        assert_eq!(
            AdvertisementRequest::decode(&req.encode().unwrap()).unwrap(),
            req
        );
        assert_eq!(
            AdvertisementRequest {
                max_body_bytes: 0,
                ..req
            }
            .encode(),
            Err(TransferError::InvalidLimit)
        );
    }

    #[test]
    fn accepts_signed_newer_response_and_persists_replay_state() {
        let packet = packet(5, 5);
        let origin = packet.advertisement.advertisement.origin;
        let body = packet.encode().unwrap();
        let file = path();
        let mut replay = ReplayStore::open(&file, 8).unwrap();
        let mut transfer = AdvertisementTransfer::new(request(origin), 10, 20).unwrap();
        assert_eq!(
            transfer.accept_response(&body, 11, &mut replay).unwrap(),
            packet
        );
        assert!(transfer.is_complete());
        assert_eq!(
            ReplayStore::open(&file, 8).unwrap().highest(&origin),
            Some(5)
        );
        let _ = fs::remove_file(file);
    }

    #[test]
    fn rejects_wrong_origin_stale_and_tampered_responses() {
        let file = path();
        let mut replay = ReplayStore::open(&file, 8).unwrap();
        let expected = packet(5, 5);
        let wrong = packet(6, 5);
        let mut transfer =
            AdvertisementTransfer::new(request(expected.advertisement.advertisement.origin), 0, 10)
                .unwrap();
        assert_eq!(
            transfer
                .accept_response(&wrong.encode().unwrap(), 1, &mut replay)
                .err(),
            Some(TransferError::WrongOrigin)
        );
        assert_eq!(
            transfer
                .accept_response(&packet(5, 4).encode().unwrap(), 1, &mut replay)
                .err(),
            Some(TransferError::NotNewer)
        );
        let mut tampered = expected.encode().unwrap();
        tampered[30] ^= 1;
        assert!(matches!(
            transfer.accept_response(&tampered, 1, &mut replay),
            Err(TransferError::Exchange)
        ));
        let _ = fs::remove_file(file);
    }

    #[test]
    fn enforces_deadline_cap_cancel_and_one_shot_completion() {
        let packet = packet(5, 5);
        let origin = packet.advertisement.advertisement.origin;
        let body = packet.encode().unwrap();
        let file = path();
        let mut replay = ReplayStore::open(&file, 8).unwrap();
        let mut expired = AdvertisementTransfer::new(request(origin), 10, 2).unwrap();
        assert_eq!(
            expired.accept_response(&body, 12, &mut replay).err(),
            Some(TransferError::Expired)
        );
        let tiny = AdvertisementRequest {
            max_body_bytes: 1,
            ..request(origin)
        };
        let mut capped = AdvertisementTransfer::new(tiny, 0, 10).unwrap();
        assert_eq!(
            capped.accept_response(&body, 1, &mut replay).err(),
            Some(TransferError::TooManyBytes)
        );
        let mut cancelled = AdvertisementTransfer::new(request(origin), 0, 10).unwrap();
        cancelled.cancel();
        assert_eq!(
            cancelled.accept_response(&body, 1, &mut replay).err(),
            Some(TransferError::Cancelled)
        );
        let mut complete = AdvertisementTransfer::new(request(origin), 0, 10).unwrap();
        complete.accept_response(&body, 1, &mut replay).unwrap();
        assert_eq!(
            complete.accept_response(&body, 2, &mut replay).err(),
            Some(TransferError::AlreadyCompleted)
        );
        let _ = fs::remove_file(file);
    }
}
