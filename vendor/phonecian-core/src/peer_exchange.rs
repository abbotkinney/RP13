//! Transport-neutral authenticated discovery exchange.
//!
//! This module encodes signed advertisements into a bounded binary packet,
//! verifies them before state admission, suppresses replay through the durable
//! receiver, and returns direct-neighbor forwarding targets. A transport adapter
//! is responsible for actually sending returned packets.

use std::path::Path;

use sha2::{Digest, Sha256};

use crate::authenticated_discovery::{AuthenticationError, SignedAdvertisement};
use crate::discovery::{
    DirectNeighbor, DiscoveryAdvertisement, IngestResult, NodeKey, ServiceHint,
};
use crate::durable_discovery::{DurableAuthenticatedDiscovery, DurableDiscoveryError};
use crate::replay_store::ReplayStoreError;

const MAGIC: &[u8; 4] = b"PHNX";
const VERSION: u8 = 1;
const MAX_SERVICES: usize = 32;
const FIXED_LEN: usize = 4 + 1 + 1 + 16 + 8 + 4 + 1 + 32 + 64;

/// Maximum encoded packet size with the current service limit.
pub const MAX_PACKET_LEN: usize = FIXED_LEN + MAX_SERVICES * 3;

/// One signed advertisement and a bounded gossip hop budget.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DiscoveryPacket {
    pub advertisement: SignedAdvertisement,
    pub hops_remaining: u8,
}

#[derive(Debug)]
pub enum ExchangeError {
    MalformedPacket,
    InvalidSignature(AuthenticationError),
    Storage(ReplayStoreError),
    Receiver(DurableDiscoveryError),
}

impl std::fmt::Display for ExchangeError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::MalformedPacket => write!(f, "malformed discovery packet"),
            Self::InvalidSignature(error) => write!(f, "invalid discovery signature: {error:?}"),
            Self::Storage(error) => write!(f, "discovery storage error: {error}"),
            Self::Receiver(error) => write!(f, "discovery receive error: {error}"),
        }
    }
}

impl std::error::Error for ExchangeError {}

impl DiscoveryPacket {
    /// Encode a canonical, bounded packet. The signature is verified before
    /// encoding so callers cannot accidentally forward malformed structures.
    pub fn encode(&self) -> Result<Vec<u8>, ExchangeError> {
        self.advertisement
            .verify()
            .map_err(ExchangeError::InvalidSignature)?;
        let advertisement = &self.advertisement.advertisement;
        if advertisement.services.len() > MAX_SERVICES {
            return Err(ExchangeError::MalformedPacket);
        }

        let mut bytes = Vec::with_capacity(FIXED_LEN + advertisement.services.len() * 3);
        bytes.extend_from_slice(MAGIC);
        bytes.push(VERSION);
        bytes.push(self.hops_remaining);
        bytes.extend_from_slice(&advertisement.origin.0);
        bytes.extend_from_slice(&advertisement.sequence.to_le_bytes());
        bytes.extend_from_slice(&advertisement.lease_ticks.to_le_bytes());
        bytes.push(advertisement.services.len() as u8);
        for service in &advertisement.services {
            bytes.extend_from_slice(&service.service_id.to_le_bytes());
            bytes.push(service.capacity_class);
        }
        bytes.extend_from_slice(&self.advertisement.public_key);
        bytes.extend_from_slice(&self.advertisement.signature);
        if bytes.len() > MAX_PACKET_LEN {
            return Err(ExchangeError::MalformedPacket);
        }
        Ok(bytes)
    }

    /// Decode and authenticate a canonical packet. Trailing bytes, unknown
    /// versions, unsorted service lists, and invalid signatures are rejected.
    pub fn decode(bytes: &[u8]) -> Result<Self, ExchangeError> {
        if bytes.len() < FIXED_LEN
            || bytes.len() > MAX_PACKET_LEN
            || &bytes[..4] != MAGIC
            || bytes[4] != VERSION
        {
            return Err(ExchangeError::MalformedPacket);
        }

        let hops_remaining = bytes[5];
        let mut offset = 6;

        let mut origin = [0u8; 16];
        origin.copy_from_slice(&bytes[offset..offset + 16]);
        offset += 16;

        let sequence = u64::from_le_bytes(
            bytes[offset..offset + 8]
                .try_into()
                .map_err(|_| ExchangeError::MalformedPacket)?,
        );
        offset += 8;

        let lease_ticks = u32::from_le_bytes(
            bytes[offset..offset + 4]
                .try_into()
                .map_err(|_| ExchangeError::MalformedPacket)?,
        );
        offset += 4;

        let service_count = usize::from(bytes[offset]);
        offset += 1;
        if service_count > MAX_SERVICES || bytes.len() != FIXED_LEN + service_count * 3 {
            return Err(ExchangeError::MalformedPacket);
        }

        let mut services = Vec::with_capacity(service_count);
        for _ in 0..service_count {
            let service_id = u16::from_le_bytes(
                bytes[offset..offset + 2]
                    .try_into()
                    .map_err(|_| ExchangeError::MalformedPacket)?,
            );
            offset += 2;
            let capacity_class = bytes[offset];
            offset += 1;
            services.push(ServiceHint {
                service_id,
                capacity_class,
            });
        }

        let mut public_key = [0u8; 32];
        public_key.copy_from_slice(&bytes[offset..offset + 32]);
        offset += 32;

        let mut signature = [0u8; 64];
        signature.copy_from_slice(&bytes[offset..offset + 64]);

        let advertisement = SignedAdvertisement {
            advertisement: DiscoveryAdvertisement {
                origin: NodeKey(origin),
                sequence,
                lease_ticks,
                services,
            },
            public_key,
            signature,
        };
        advertisement
            .verify()
            .map_err(ExchangeError::InvalidSignature)?;

        Ok(Self {
            advertisement,
            hops_remaining,
        })
    }

    /// Stable packet fingerprint for transport-level diagnostics and bounded
    /// duplicate caches. The durable per-origin sequence remains authoritative.
    pub fn fingerprint(&self) -> Result<[u8; 32], ExchangeError> {
        let encoded = self.encode()?;
        let digest = Sha256::digest(encoded);
        let mut output = [0u8; 32];
        output.copy_from_slice(&digest);
        Ok(output)
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ReceiveDisposition {
    Accepted {
        forward_to: Vec<NodeKey>,
        forwarded_packet: Option<Vec<u8>>,
    },
    Duplicate,
    HopLimitReached,
    NotAdmitted(IngestResult),
}

/// Stateful peer exchange over a durable authenticated discovery receiver.
/// Network I/O remains the responsibility of a separate adapter.
pub struct PeerExchange {
    receiver: DurableAuthenticatedDiscovery,
}

impl PeerExchange {
    pub fn open(
        local_node: NodeKey,
        max_remote_entries: usize,
        replay_path: impl AsRef<Path>,
    ) -> Result<Self, ReplayStoreError> {
        Ok(Self {
            receiver: DurableAuthenticatedDiscovery::open(
                local_node,
                max_remote_entries,
                replay_path,
            )?,
        })
    }

    pub fn observe_direct_neighbor(&mut self, neighbor: DirectNeighbor) {
        self.receiver.observe_neighbor(neighbor);
    }

    pub fn receive(
        &mut self,
        packet_bytes: &[u8],
        learned_from: NodeKey,
        received_at_tick: u64,
    ) -> Result<ReceiveDisposition, ExchangeError> {
        let packet = DiscoveryPacket::decode(packet_bytes)?;
        if packet.hops_remaining == 0 {
            return Ok(ReceiveDisposition::HopLimitReached);
        }

        match self
            .receiver
            .ingest(packet.advertisement.clone(), learned_from, received_at_tick)
        {
            Ok(IngestResult::Accepted) => {
                let mut forward_to: Vec<NodeKey> = self
                    .receiver
                    .direct_neighbors()
                    .map(|neighbor| neighbor.peer)
                    .filter(|peer| *peer != learned_from)
                    .collect();
                forward_to.sort_unstable();

                let forwarded_packet = if forward_to.is_empty() {
                    None
                } else {
                    Some(
                        DiscoveryPacket {
                            advertisement: packet.advertisement,
                            hops_remaining: packet.hops_remaining - 1,
                        }
                        .encode()?,
                    )
                };

                Ok(ReceiveDisposition::Accepted {
                    forward_to,
                    forwarded_packet,
                })
            }
            Ok(IngestResult::Duplicate) | Err(DurableDiscoveryError::Replay) => {
                Ok(ReceiveDisposition::Duplicate)
            }
            Ok(other) => Ok(ReceiveDisposition::NotAdmitted(other)),
            Err(DurableDiscoveryError::Authentication(error)) => {
                Err(ExchangeError::InvalidSignature(error))
            }
            Err(DurableDiscoveryError::ReplayStore(error)) => Err(ExchangeError::Storage(error)),
        }
    }

    pub fn expire(&mut self, now_tick: u64) -> usize {
        self.receiver.expire(now_tick)
    }

    pub fn remote_count(&self) -> usize {
        self.receiver.remote_advertisements().count()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::authenticated_discovery::{node_key_from_public_key, SignedAdvertisement};
    use ed25519_dalek::SigningKey;
    use std::fs;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn path() -> std::path::PathBuf {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        std::env::temp_dir().join(format!("phonecian-peer-exchange-{nonce}.bin"))
    }

    fn packet(seed: u8, sequence: u64, hops: u8) -> DiscoveryPacket {
        let key = SigningKey::from_bytes(&[seed; 32]);
        let public = key.verifying_key().to_bytes();
        let advertisement = DiscoveryAdvertisement {
            origin: node_key_from_public_key(&public),
            sequence,
            lease_ticks: 100,
            services: vec![
                ServiceHint {
                    service_id: 1,
                    capacity_class: 2,
                },
                ServiceHint {
                    service_id: 3,
                    capacity_class: 1,
                },
            ],
        };
        DiscoveryPacket {
            advertisement: SignedAdvertisement::sign(advertisement, &key).unwrap(),
            hops_remaining: hops,
        }
    }

    #[test]
    fn packet_round_trips_and_authenticates() {
        let original = packet(9, 4, 3);
        let encoded = original.encode().unwrap();
        assert_eq!(DiscoveryPacket::decode(&encoded).unwrap(), original);
    }

    #[test]
    fn packet_rejects_trailing_bytes_and_tampering() {
        let encoded = packet(9, 4, 3).encode().unwrap();
        let mut trailing = encoded.clone();
        trailing.push(0);
        assert!(matches!(
            DiscoveryPacket::decode(&trailing),
            Err(ExchangeError::MalformedPacket)
        ));

        let mut tampered = encoded;
        tampered[30] ^= 1;
        assert!(matches!(
            DiscoveryPacket::decode(&tampered),
            Err(ExchangeError::InvalidSignature(_))
        ));
    }

    #[test]
    fn accepted_packet_is_forwarded_to_other_direct_neighbors_only() {
        let file = path();
        let local = NodeKey([1; 16]);
        let incoming = NodeKey([2; 16]);
        let other = NodeKey([3; 16]);
        let mut exchange = PeerExchange::open(local, 8, &file).unwrap();
        exchange.observe_direct_neighbor(DirectNeighbor {
            peer: incoming,
            observed_at_tick: 1,
            link_quality_class: 3,
        });
        exchange.observe_direct_neighbor(DirectNeighbor {
            peer: other,
            observed_at_tick: 1,
            link_quality_class: 2,
        });

        let encoded = packet(9, 4, 3).encode().unwrap();
        let result = exchange.receive(&encoded, incoming, 10).unwrap();
        match result {
            ReceiveDisposition::Accepted {
                forward_to,
                forwarded_packet,
            } => {
                assert_eq!(forward_to, vec![other]);
                let forwarded = DiscoveryPacket::decode(&forwarded_packet.unwrap()).unwrap();
                assert_eq!(forwarded.hops_remaining, 2);
            }
            other => panic!("unexpected disposition: {other:?}"),
        }
        let _ = fs::remove_file(file);
    }

    #[test]
    fn replayed_packet_is_suppressed_and_zero_hop_is_not_forwarded() {
        let file = path();
        let local = NodeKey([1; 16]);
        let incoming = NodeKey([2; 16]);
        let mut exchange = PeerExchange::open(local, 8, &file).unwrap();

        let encoded = packet(9, 4, 3).encode().unwrap();
        assert!(matches!(
            exchange.receive(&encoded, incoming, 10).unwrap(),
            ReceiveDisposition::Accepted { .. }
        ));
        assert_eq!(
            exchange.receive(&encoded, incoming, 11).unwrap(),
            ReceiveDisposition::Duplicate
        );

        let no_hops = packet(10, 1, 0).encode().unwrap();
        assert_eq!(
            exchange.receive(&no_hops, incoming, 12).unwrap(),
            ReceiveDisposition::HopLimitReached
        );
        let _ = fs::remove_file(file);
    }
}
