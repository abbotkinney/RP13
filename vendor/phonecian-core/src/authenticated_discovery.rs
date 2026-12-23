//! Authenticated discovery advertisements.
//!
//! Ed25519 authenticates the origin and SHA-256 binds the public key to the
//! compact NodeKey. This module verifies signed statements; it does not prove
//! reachability, service health, or benign behavior. Callers must persist
//! sequence high-water marks before relying on replay protection across restart.

use std::collections::BTreeMap;

use ed25519_dalek::{Signature, Signer, SigningKey, VerifyingKey};
use sha2::{Digest, Sha256};

use crate::discovery::{DiscoveryAdvertisement, DiscoveryTable, IngestResult, NodeKey};

const DOMAIN: &[u8] = b"PHONECIAN-DISCOVERY-ADVERTISEMENT-V1";
const MAX_SERVICES: usize = 32;

/// Signed advertisement with a fixed-size Ed25519 public key and signature.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SignedAdvertisement {
    pub advertisement: DiscoveryAdvertisement,
    pub public_key: [u8; 32],
    pub signature: [u8; 64],
}

/// Errors returned while validating or signing discovery data.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AuthenticationError {
    InvalidPublicKey,
    OriginKeyMismatch,
    InvalidServiceList,
    TooManyServices,
    InvalidSignature,
    Replay,
    ReplayStateFull,
}

/// Derive the compact node identifier from an Ed25519 public key.
pub fn node_key_from_public_key(public_key: &[u8; 32]) -> NodeKey {
    let digest = Sha256::digest(public_key);
    let mut short = [0u8; 16];
    short.copy_from_slice(&digest[..16]);
    NodeKey(short)
}

impl SignedAdvertisement {
    /// Sign an advertisement using a caller-provided 32-byte secret seed.
    /// Seed generation and secure storage are the caller's responsibility.
    pub fn sign(
        advertisement: DiscoveryAdvertisement,
        signing_key: &SigningKey,
    ) -> Result<Self, AuthenticationError> {
        validate_advertisement(&advertisement)?;
        let public_key = signing_key.verifying_key().to_bytes();
        if node_key_from_public_key(&public_key) != advertisement.origin {
            return Err(AuthenticationError::OriginKeyMismatch);
        }

        let message = signing_bytes(&advertisement, &public_key);
        let signature = signing_key.sign(&message).to_bytes();
        Ok(Self {
            advertisement,
            public_key,
            signature,
        })
    }

    pub fn verify(&self) -> Result<(), AuthenticationError> {
        validate_advertisement(&self.advertisement)?;
        if node_key_from_public_key(&self.public_key) != self.advertisement.origin {
            return Err(AuthenticationError::OriginKeyMismatch);
        }

        let key = VerifyingKey::from_bytes(&self.public_key)
            .map_err(|_| AuthenticationError::InvalidPublicKey)?;
        if key.is_weak() {
            return Err(AuthenticationError::InvalidPublicKey);
        }
        let signature = Signature::from_bytes(&self.signature);
        key.verify_strict(
            &signing_bytes(&self.advertisement, &self.public_key),
            &signature,
        )
        .map_err(|_| AuthenticationError::InvalidSignature)
    }
}

fn validate_advertisement(
    advertisement: &DiscoveryAdvertisement,
) -> Result<(), AuthenticationError> {
    if advertisement.services.len() > MAX_SERVICES {
        return Err(AuthenticationError::TooManyServices);
    }
    if advertisement.lease_ticks == 0
        || advertisement
            .services
            .windows(2)
            .any(|pair| pair[0].service_id >= pair[1].service_id)
    {
        return Err(AuthenticationError::InvalidServiceList);
    }
    Ok(())
}

fn signing_bytes(advertisement: &DiscoveryAdvertisement, public_key: &[u8; 32]) -> Vec<u8> {
    let mut bytes = Vec::with_capacity(32 + 16 + 8 + 4 + 1 + advertisement.services.len() * 3);
    bytes.extend_from_slice(DOMAIN);
    bytes.extend_from_slice(public_key);
    bytes.extend_from_slice(&advertisement.origin.0);
    bytes.extend_from_slice(&advertisement.sequence.to_le_bytes());
    bytes.extend_from_slice(&advertisement.lease_ticks.to_le_bytes());
    bytes.push(advertisement.services.len() as u8);
    for service in &advertisement.services {
        bytes.extend_from_slice(&service.service_id.to_le_bytes());
        bytes.push(service.capacity_class);
    }
    bytes
}

/// Authenticated receive path with a bounded, per-origin sequence high-water mark.
/// The high-water mark survives advertisement lease expiry for this process.
pub struct AuthenticatedDiscovery {
    table: DiscoveryTable,
    highest_sequence: BTreeMap<NodeKey, u64>,
    max_replay_entries: usize,
}

impl AuthenticatedDiscovery {
    pub fn new(local_node: NodeKey, max_remote_entries: usize) -> Self {
        Self {
            table: DiscoveryTable::new(local_node, max_remote_entries),
            highest_sequence: BTreeMap::new(),
            max_replay_entries: max_remote_entries,
        }
    }

    pub fn ingest(
        &mut self,
        signed: SignedAdvertisement,
        learned_from: NodeKey,
        received_at_tick: u64,
    ) -> Result<IngestResult, AuthenticationError> {
        signed.verify()?;
        let origin = signed.advertisement.origin;
        if self
            .highest_sequence
            .get(&origin)
            .is_some_and(|highest| signed.advertisement.sequence <= *highest)
        {
            return Err(AuthenticationError::Replay);
        }
        if !self.highest_sequence.contains_key(&origin)
            && self.highest_sequence.len() >= self.max_replay_entries
        {
            return Err(AuthenticationError::ReplayStateFull);
        }

        let sequence = signed.advertisement.sequence;
        let result = self
            .table
            .ingest(signed.advertisement, learned_from, received_at_tick);
        if result == IngestResult::Accepted {
            self.highest_sequence.insert(origin, sequence);
        }
        Ok(result)
    }

    pub fn expire(&mut self, now_tick: u64) -> usize {
        self.table.expire(now_tick)
    }

    pub fn remote_advertisements(
        &self,
    ) -> impl Iterator<Item = &crate::discovery::CachedAdvertisement> {
        self.table.remote_advertisements()
    }

    pub fn direct_neighbors(&self) -> impl Iterator<Item = &crate::discovery::DirectNeighbor> {
        self.table.direct_neighbors()
    }

    pub fn observe_neighbor(&mut self, neighbor: crate::discovery::DirectNeighbor) {
        self.table.observe_neighbor(neighbor);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::discovery::ServiceHint;

    fn signing_key(seed: u8) -> SigningKey {
        SigningKey::from_bytes(&[seed; 32])
    }

    fn signed(origin_key: &SigningKey, sequence: u64, lease_ticks: u32) -> SignedAdvertisement {
        let public_key = origin_key.verifying_key().to_bytes();
        let advertisement = DiscoveryAdvertisement {
            origin: node_key_from_public_key(&public_key),
            sequence,
            lease_ticks,
            services: vec![
                ServiceHint {
                    service_id: 7,
                    capacity_class: 2,
                },
                ServiceHint {
                    service_id: 9,
                    capacity_class: 1,
                },
            ],
        };
        SignedAdvertisement::sign(advertisement, origin_key).unwrap()
    }

    #[test]
    fn rejects_all_zero_public_key_and_signature_regression() {
        let public_key = [0u8; 32];
        let packet = SignedAdvertisement {
            advertisement: DiscoveryAdvertisement {
                origin: node_key_from_public_key(&public_key),
                sequence: 1,
                lease_ticks: 20,
                services: Vec::new(),
            },
            public_key,
            signature: [0u8; 64],
        };
        assert_eq!(packet.verify(), Err(AuthenticationError::InvalidPublicKey));
    }

    #[test]
    fn valid_signature_and_origin_binding_verify() {
        let key = signing_key(7);
        assert!(signed(&key, 1, 20).verify().is_ok());
    }

    #[test]
    fn tampering_with_signed_fields_is_rejected() {
        let key = signing_key(7);
        let mut packet = signed(&key, 1, 20);
        packet.advertisement.services[0].capacity_class ^= 1;
        assert_eq!(packet.verify(), Err(AuthenticationError::InvalidSignature));
    }

    #[test]
    fn public_key_cannot_claim_another_nodes_identity() {
        let key = signing_key(7);
        let other = signing_key(8);
        let mut packet = signed(&key, 1, 20);
        packet.public_key = other.verifying_key().to_bytes();
        assert_eq!(packet.verify(), Err(AuthenticationError::OriginKeyMismatch));
    }

    #[test]
    fn sequence_high_water_mark_survives_lease_expiry() {
        let origin = signing_key(7);
        let local = NodeKey([1; 16]);
        let relay = NodeKey([2; 16]);
        let mut receiver = AuthenticatedDiscovery::new(local, 4);
        assert_eq!(
            receiver.ingest(signed(&origin, 4, 2), relay, 5),
            Ok(IngestResult::Accepted)
        );
        assert_eq!(receiver.expire(7), 1);
        assert_eq!(
            receiver.ingest(signed(&origin, 4, 20), relay, 8),
            Err(AuthenticationError::Replay)
        );
        assert_eq!(
            receiver.ingest(signed(&origin, 5, 20), relay, 8),
            Ok(IngestResult::Accepted)
        );
    }

    #[test]
    fn invalid_order_and_duplicate_service_ids_are_rejected_before_signing() {
        let key = signing_key(7);
        let origin = node_key_from_public_key(&key.verifying_key().to_bytes());
        let advertisement = DiscoveryAdvertisement {
            origin,
            sequence: 1,
            lease_ticks: 10,
            services: vec![
                ServiceHint {
                    service_id: 9,
                    capacity_class: 1,
                },
                ServiceHint {
                    service_id: 7,
                    capacity_class: 1,
                },
            ],
        };
        assert_eq!(
            SignedAdvertisement::sign(advertisement, &key).err(),
            Some(AuthenticationError::InvalidServiceList)
        );
    }

    #[test]
    fn replay_state_is_bounded() {
        let local = NodeKey([1; 16]);
        let relay = NodeKey([2; 16]);
        let first = signing_key(7);
        let second = signing_key(8);
        let mut receiver = AuthenticatedDiscovery::new(local, 1);
        assert_eq!(
            receiver.ingest(signed(&first, 1, 10), relay, 0),
            Ok(IngestResult::Accepted)
        );
        assert_eq!(
            receiver.ingest(signed(&second, 1, 10), relay, 0),
            Err(AuthenticationError::ReplayStateFull)
        );
    }
}
