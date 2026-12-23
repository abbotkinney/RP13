//! Signed inward self-references for Phonecian Oscar.
//!
//! A node identity is bound to its public key. Route offers are replaceable,
//! short-lived transport hints; changing them never changes the node identity.
//! Route identifiers are opaque adapter handles, not arbitrary URLs or commands.
//! This module authenticates descriptors but does not make routes reachable or
//! authorize their use. Hosts enforce local route policy before dialing.

use ed25519_dalek::{Signature, Signer, SigningKey, VerifyingKey};
use sha2::{Digest, Sha256};

use crate::authenticated_discovery::node_key_from_public_key;
use crate::discovery::NodeKey;

const DOMAIN: &[u8] = b"PHONECIAN-OSCAR-SELF-REFERENCE-V1";
const MAX_CAPABILITIES: usize = 32;
const MAX_ROUTES: usize = 8;
const MAX_LEASE_TICKS: u32 = 86_400;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
#[repr(u8)]
pub enum RouteKind {
    Lan = 1,
    DirectPeer = 2,
    WebRtc = 3,
    AuthorizedRelay = 4,
    StoreForward = 5,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RouteOffer {
    /// Stable only within the publishing host's route adapter.
    pub route_id: [u8; 16],
    pub kind: RouteKind,
    /// Receiver-local lease duration after this offer is accepted.
    pub lease_ticks: u32,
    /// Maximum application bytes this route offer is willing to carry.
    pub max_payload_bytes: u32,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SelfReferenceDescriptor {
    pub subject: NodeKey,
    /// Strictly increasing per-identity descriptor sequence.
    pub sequence: u64,
    pub lease_ticks: u32,
    pub capabilities: Vec<u16>,
    /// Current route offers; may change without changing subject identity.
    pub routes: Vec<RouteOffer>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SignedSelfReference {
    pub descriptor: SelfReferenceDescriptor,
    pub public_key: [u8; 32],
    pub signature: [u8; 64],
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SelfReferenceError {
    IdentityMismatch,
    InvalidSequenceOrLease,
    InvalidCapabilities,
    InvalidRoutes,
    InvalidPublicKey,
    InvalidSignature,
}

impl std::fmt::Display for SelfReferenceError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "Phonecian self-reference validation failed: {self:?}")
    }
}
impl std::error::Error for SelfReferenceError {}

impl SelfReferenceDescriptor {
    pub fn validate(&self) -> Result<(), SelfReferenceError> {
        if self.subject == NodeKey([0; 16])
            || self.sequence == 0
            || self.lease_ticks == 0
            || self.lease_ticks > MAX_LEASE_TICKS
        {
            return Err(SelfReferenceError::InvalidSequenceOrLease);
        }
        if self.capabilities.len() > MAX_CAPABILITIES
            || self.capabilities.iter().any(|id| *id == 0)
            || self.capabilities.windows(2).any(|w| w[0] >= w[1])
        {
            return Err(SelfReferenceError::InvalidCapabilities);
        }
        if self.routes.len() > MAX_ROUTES
            || self.routes.iter().any(|route| {
                route.route_id == [0; 16]
                    || route.lease_ticks == 0
                    || route.lease_ticks > self.lease_ticks
                    || route.max_payload_bytes == 0
            })
            || self
                .routes
                .windows(2)
                .any(|w| w[0].route_id >= w[1].route_id)
        {
            return Err(SelfReferenceError::InvalidRoutes);
        }
        Ok(())
    }
}

impl SignedSelfReference {
    pub fn sign(
        descriptor: SelfReferenceDescriptor,
        signing_key: &SigningKey,
    ) -> Result<Self, SelfReferenceError> {
        descriptor.validate()?;
        let public_key = signing_key.verifying_key().to_bytes();
        if node_key_from_public_key(&public_key) != descriptor.subject {
            return Err(SelfReferenceError::IdentityMismatch);
        }
        let signature = signing_key.sign(&canonical_bytes(&descriptor)).to_bytes();
        Ok(Self {
            descriptor,
            public_key,
            signature,
        })
    }

    pub fn verify(&self) -> Result<(), SelfReferenceError> {
        self.descriptor.validate()?;
        if node_key_from_public_key(&self.public_key) != self.descriptor.subject {
            return Err(SelfReferenceError::IdentityMismatch);
        }
        let key = VerifyingKey::from_bytes(&self.public_key)
            .map_err(|_| SelfReferenceError::InvalidPublicKey)?;
        if key.is_weak() {
            return Err(SelfReferenceError::InvalidPublicKey);
        }
        let signature = Signature::from_bytes(&self.signature);
        key.verify_strict(&canonical_bytes(&self.descriptor), &signature)
            .map_err(|_| SelfReferenceError::InvalidSignature)
    }

    /// Digest binds the complete signed descriptor, including its signature.
    pub fn descriptor_digest(&self) -> Result<[u8; 32], SelfReferenceError> {
        self.verify()?;
        let mut bytes = canonical_bytes(&self.descriptor);
        bytes.extend_from_slice(&self.public_key);
        bytes.extend_from_slice(&self.signature);
        let digest = Sha256::digest(bytes);
        let mut out = [0u8; 32];
        out.copy_from_slice(&digest);
        Ok(out)
    }
}

fn canonical_bytes(descriptor: &SelfReferenceDescriptor) -> Vec<u8> {
    let mut bytes =
        Vec::with_capacity(64 + descriptor.capabilities.len() * 2 + descriptor.routes.len() * 25);
    bytes.extend_from_slice(DOMAIN);
    bytes.extend_from_slice(&descriptor.subject.0);
    bytes.extend_from_slice(&descriptor.sequence.to_le_bytes());
    bytes.extend_from_slice(&descriptor.lease_ticks.to_le_bytes());
    bytes.push(descriptor.capabilities.len() as u8);
    for capability in &descriptor.capabilities {
        bytes.extend_from_slice(&capability.to_le_bytes());
    }
    bytes.push(descriptor.routes.len() as u8);
    for route in &descriptor.routes {
        bytes.extend_from_slice(&route.route_id);
        bytes.push(route.kind as u8);
        bytes.extend_from_slice(&route.lease_ticks.to_le_bytes());
        bytes.extend_from_slice(&route.max_payload_bytes.to_le_bytes());
    }
    bytes
}

#[cfg(test)]
mod tests {
    use super::*;

    fn descriptor(subject: NodeKey, sequence: u64, route_id: [u8; 16]) -> SelfReferenceDescriptor {
        SelfReferenceDescriptor {
            subject,
            sequence,
            lease_ticks: 600,
            capabilities: vec![1, 4, 9],
            routes: vec![RouteOffer {
                route_id,
                kind: RouteKind::Lan,
                lease_ticks: 120,
                max_payload_bytes: 4096,
            }],
        }
    }

    #[test]
    fn signed_descriptor_keeps_identity_stable_as_routes_change() {
        let key = SigningKey::from_bytes(&[21; 32]);
        let subject = node_key_from_public_key(&key.verifying_key().to_bytes());
        let first = SignedSelfReference::sign(descriptor(subject, 1, [1; 16]), &key).unwrap();
        let second = SignedSelfReference::sign(descriptor(subject, 2, [2; 16]), &key).unwrap();
        assert!(first.verify().is_ok());
        assert!(second.verify().is_ok());
        assert_eq!(first.descriptor.subject, second.descriptor.subject);
        assert_ne!(
            first.descriptor_digest().unwrap(),
            second.descriptor_digest().unwrap()
        );
    }

    #[test]
    fn rejects_unsorted_duplicate_capabilities_and_routes() {
        let key = SigningKey::from_bytes(&[22; 32]);
        let subject = node_key_from_public_key(&key.verifying_key().to_bytes());
        let mut bad = descriptor(subject, 1, [1; 16]);
        bad.capabilities = vec![2, 1];
        assert_eq!(bad.validate(), Err(SelfReferenceError::InvalidCapabilities));
        let mut bad_route = descriptor(subject, 1, [1; 16]);
        bad_route.routes[0].lease_ticks = 601;
        assert_eq!(bad_route.validate(), Err(SelfReferenceError::InvalidRoutes));
    }

    #[test]
    fn tampered_route_offer_invalidates_signature() {
        let key = SigningKey::from_bytes(&[23; 32]);
        let subject = node_key_from_public_key(&key.verifying_key().to_bytes());
        let mut signed = SignedSelfReference::sign(descriptor(subject, 1, [1; 16]), &key).unwrap();
        signed.descriptor.routes[0].max_payload_bytes += 1;
        assert_eq!(signed.verify(), Err(SelfReferenceError::InvalidSignature));
    }
}
