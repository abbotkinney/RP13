//! Recursive reference-and-return call primitives for Phonecian Oscar.
//!
//! This module defines authenticated, bounded call envelopes and stable return
//! references. It deliberately performs no network I/O, route resolution,
//! persistence, scheduling, or remote execution. A host/transport adapter must
//! enforce local capability policy, replay persistence, route authorization,
//! and byte limits before delivering payloads.
//!
//! Time values in this protocol are durations from local receipt, not wall-clock
//! timestamps. Monotonic ticks from different machines are never compared.

use ed25519_dalek::{Signature, Signer, SigningKey, VerifyingKey};
use sha2::{Digest, Sha256};

use crate::authenticated_discovery::node_key_from_public_key;
use crate::discovery::NodeKey;
use crate::time::LogicalTime;

const CALL_DOMAIN: &[u8] = b"PHONECIAN-OSCAR-REFERENCE-CALL-V1";
const MAX_CALL_BYTES: u32 = 16 * 1024;
const MAX_REPLY_BYTES: u32 = 16 * 1024;
pub const MAX_CALL_DEPTH: u8 = 8;
const MAX_REFERENCE_LEASE_TICKS: u32 = 60 * 60 * 24;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ReferencePointer {
    /// Stable node identity; never changes when routes change.
    pub subject: NodeKey,
    /// Monotonic descriptor sequence for this subject.
    pub descriptor_sequence: u64,
    /// Digest of the canonical signed self-reference descriptor.
    pub descriptor_digest: [u8; 32],
    /// Maximum lifetime measured from receipt by the resolving host.
    pub lease_ticks: u32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CallEnvelope {
    pub call_id: [u8; 16],
    pub parent_call_id: Option<[u8; 16]>,
    pub from: NodeKey,
    pub to: NodeKey,
    /// The caller's independently resolvable return address.
    pub return_to: Option<ReferencePointer>,
    pub capability_id: u16,
    pub payload_digest: [u8; 32],
    pub payload_bytes: u32,
    pub max_reply_bytes: u32,
    /// Receiver-local lifetime after admission; never compare remote clocks.
    pub lifetime_ticks: u32,
    pub call_depth: u8,
    /// Per-origin causal marker; not a global wall-clock timestamp.
    pub issued_at: LogicalTime,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SignedCall {
    pub envelope: CallEnvelope,
    pub public_key: [u8; 32],
    pub signature: [u8; 64],
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CallValidationError {
    InvalidIdentity,
    EmptyCallId,
    InvalidCapability,
    PayloadTooLarge,
    ReplyTooLarge,
    InvalidLifetime,
    InvalidDepth,
    InvalidReturnReference,
    InvalidPublicKey,
    InvalidSignature,
}

impl std::fmt::Display for CallValidationError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "Phonecian reference call validation failed: {self:?}")
    }
}

impl std::error::Error for CallValidationError {}

impl CallEnvelope {
    pub fn validate(&self) -> Result<(), CallValidationError> {
        if self.call_id == [0; 16] {
            return Err(CallValidationError::EmptyCallId);
        }
        if self.from == NodeKey([0; 16]) || self.to == NodeKey([0; 16]) {
            return Err(CallValidationError::InvalidIdentity);
        }
        if self.capability_id == 0 {
            return Err(CallValidationError::InvalidCapability);
        }
        if self.payload_bytes > MAX_CALL_BYTES {
            return Err(CallValidationError::PayloadTooLarge);
        }
        if self.max_reply_bytes > MAX_REPLY_BYTES {
            return Err(CallValidationError::ReplyTooLarge);
        }
        if self.lifetime_ticks == 0 || self.lifetime_ticks > MAX_REFERENCE_LEASE_TICKS {
            return Err(CallValidationError::InvalidLifetime);
        }
        if self.call_depth > MAX_CALL_DEPTH {
            return Err(CallValidationError::InvalidDepth);
        }
        if let Some(parent) = self.parent_call_id {
            if parent == [0; 16] || parent == self.call_id {
                return Err(CallValidationError::InvalidDepth);
            }
        }
        if let Some(reference) = self.return_to {
            if reference.subject != self.from
                || reference.descriptor_sequence == 0
                || reference.descriptor_digest == [0; 32]
                || reference.lease_ticks == 0
                || reference.lease_ticks > MAX_REFERENCE_LEASE_TICKS
            {
                return Err(CallValidationError::InvalidReturnReference);
            }
        }
        Ok(())
    }

    /// Stable digest of the canonical envelope fields, excluding the signature.
    pub fn digest(&self) -> Result<[u8; 32], CallValidationError> {
        self.validate()?;
        let bytes = canonical_call_bytes(self);
        let hash = Sha256::digest(bytes);
        let mut out = [0u8; 32];
        out.copy_from_slice(&hash);
        Ok(out)
    }
}

impl SignedCall {
    pub fn sign(
        envelope: CallEnvelope,
        signing_key: &SigningKey,
    ) -> Result<Self, CallValidationError> {
        envelope.validate()?;
        let public_key = signing_key.verifying_key().to_bytes();
        if node_key_from_public_key(&public_key) != envelope.from {
            return Err(CallValidationError::InvalidIdentity);
        }
        let signature = signing_key
            .sign(&canonical_call_bytes(&envelope))
            .to_bytes();
        Ok(Self {
            envelope,
            public_key,
            signature,
        })
    }

    pub fn verify(&self) -> Result<(), CallValidationError> {
        self.envelope.validate()?;
        if node_key_from_public_key(&self.public_key) != self.envelope.from {
            return Err(CallValidationError::InvalidIdentity);
        }
        let key = VerifyingKey::from_bytes(&self.public_key)
            .map_err(|_| CallValidationError::InvalidPublicKey)?;
        if key.is_weak() {
            return Err(CallValidationError::InvalidPublicKey);
        }
        let signature = Signature::from_bytes(&self.signature);
        key.verify_strict(&canonical_call_bytes(&self.envelope), &signature)
            .map_err(|_| CallValidationError::InvalidSignature)
    }

    /// Digest of the signed call, suitable for correlation and duplicate caches.
    pub fn fingerprint(&self) -> Result<[u8; 32], CallValidationError> {
        self.verify()?;
        let mut bytes = canonical_call_bytes(&self.envelope);
        bytes.extend_from_slice(&self.public_key);
        bytes.extend_from_slice(&self.signature);
        let hash = Sha256::digest(bytes);
        let mut out = [0u8; 32];
        out.copy_from_slice(&hash);
        Ok(out)
    }
}

fn canonical_call_bytes(call: &CallEnvelope) -> Vec<u8> {
    let mut bytes = Vec::with_capacity(256);
    bytes.extend_from_slice(CALL_DOMAIN);
    bytes.extend_from_slice(&call.call_id);
    match call.parent_call_id {
        Some(parent) => {
            bytes.push(1);
            bytes.extend_from_slice(&parent);
        }
        None => bytes.push(0),
    }
    bytes.extend_from_slice(&call.from.0);
    bytes.extend_from_slice(&call.to.0);
    match call.return_to {
        Some(reference) => {
            bytes.push(1);
            bytes.extend_from_slice(&reference.subject.0);
            bytes.extend_from_slice(&reference.descriptor_sequence.to_le_bytes());
            bytes.extend_from_slice(&reference.descriptor_digest);
            bytes.extend_from_slice(&reference.lease_ticks.to_le_bytes());
        }
        None => bytes.push(0),
    }
    bytes.extend_from_slice(&call.capability_id.to_le_bytes());
    bytes.extend_from_slice(&call.payload_digest);
    bytes.extend_from_slice(&call.payload_bytes.to_le_bytes());
    bytes.extend_from_slice(&call.max_reply_bytes.to_le_bytes());
    bytes.extend_from_slice(&call.lifetime_ticks.to_le_bytes());
    bytes.push(call.call_depth);
    bytes.extend_from_slice(&call.issued_at.0.to_le_bytes());
    bytes
}

#[cfg(test)]
mod tests {
    use super::*;

    fn envelope(from: NodeKey, to: NodeKey) -> CallEnvelope {
        CallEnvelope {
            call_id: [7; 16],
            parent_call_id: Some([6; 16]),
            from,
            to,
            return_to: Some(ReferencePointer {
                subject: from,
                descriptor_sequence: 4,
                descriptor_digest: [8; 32],
                lease_ticks: 300,
            }),
            capability_id: 3,
            payload_digest: [9; 32],
            payload_bytes: 128,
            max_reply_bytes: 256,
            lifetime_ticks: 30,
            call_depth: 1,
            issued_at: LogicalTime(42),
        }
    }

    #[test]
    fn signed_call_authenticates_origin_and_return_reference() {
        let key = SigningKey::from_bytes(&[11; 32]);
        let from = crate::authenticated_discovery::node_key_from_public_key(
            &key.verifying_key().to_bytes(),
        );
        let call = SignedCall::sign(envelope(from, NodeKey([2; 16])), &key).unwrap();
        assert!(call.verify().is_ok());
        assert_ne!(call.fingerprint().unwrap(), [0; 32]);
    }

    #[test]
    fn mutation_after_signing_is_rejected() {
        let key = SigningKey::from_bytes(&[12; 32]);
        let from = node_key_from_public_key(&key.verifying_key().to_bytes());
        let mut call = SignedCall::sign(envelope(from, NodeKey([3; 16])), &key).unwrap();
        call.envelope.to = NodeKey([4; 16]);
        assert_eq!(call.verify(), Err(CallValidationError::InvalidSignature));
    }

    #[test]
    fn rejects_oversized_payload_and_excessive_call_depth() {
        let key = SigningKey::from_bytes(&[13; 32]);
        let from = node_key_from_public_key(&key.verifying_key().to_bytes());
        let mut call = envelope(from, NodeKey([5; 16]));
        call.payload_bytes = MAX_CALL_BYTES + 1;
        assert_eq!(call.validate(), Err(CallValidationError::PayloadTooLarge));
        call.payload_bytes = 1;
        call.call_depth = MAX_CALL_DEPTH + 1;
        assert_eq!(call.validate(), Err(CallValidationError::InvalidDepth));
    }

    #[test]
    fn return_reference_must_belong_to_the_calling_identity() {
        let key = SigningKey::from_bytes(&[14; 32]);
        let from = node_key_from_public_key(&key.verifying_key().to_bytes());
        let mut call = envelope(from, NodeKey([6; 16]));
        call.return_to = Some(ReferencePointer {
            subject: NodeKey([99; 16]),
            descriptor_sequence: 1,
            descriptor_digest: [1; 32],
            lease_ticks: 10,
        });
        assert_eq!(
            call.validate(),
            Err(CallValidationError::InvalidReturnReference)
        );
    }
}
