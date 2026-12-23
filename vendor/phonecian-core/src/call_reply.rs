//! Authenticated replies bound to the exact signed call they answer.
//!
//! A reply carries no transport endpoint. The receiver correlates it with its
//! locally retained original call and applies a receiver-local deadline before
//! accepting payload bytes. Payload digest verification remains the host's job.

use ed25519_dalek::{Signature, Signer, SigningKey, VerifyingKey};
use sha2::{Digest, Sha256};

use crate::authenticated_discovery::node_key_from_public_key;
use crate::discovery::NodeKey;
use crate::reference_call::{CallEnvelope, CallValidationError, SignedCall};
use crate::time::LogicalTime;

const REPLY_DOMAIN: &[u8] = b"PHONECIAN-OSCAR-CALL-REPLY-V1";
const MAX_REPLY_BYTES: u32 = 16 * 1024;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CallReplyEnvelope {
    pub call_id: [u8; 16],
    pub from: NodeKey,
    pub to: NodeKey,
    pub request_fingerprint: [u8; 32],
    pub payload_digest: [u8; 32],
    pub payload_bytes: u32,
    pub issued_at: LogicalTime,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SignedCallReply {
    pub envelope: CallReplyEnvelope,
    pub public_key: [u8; 32],
    pub signature: [u8; 64],
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ReplyValidationError {
    InvalidCall(CallValidationError),
    InvalidIdentity,
    EmptyCallId,
    InvalidPayloadDigest,
    ReplyTooLarge,
    InvalidPublicKey,
    InvalidSignature,
    WrongCall,
    WrongRecipient,
    WrongResponder,
    RequestMismatch,
}

impl From<CallValidationError> for ReplyValidationError {
    fn from(value: CallValidationError) -> Self {
        Self::InvalidCall(value)
    }
}

impl std::fmt::Display for ReplyValidationError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "Phonecian call reply validation failed: {self:?}")
    }
}

impl std::error::Error for ReplyValidationError {}

impl CallReplyEnvelope {
    pub fn validate(&self) -> Result<(), ReplyValidationError> {
        if self.call_id == [0; 16] {
            return Err(ReplyValidationError::EmptyCallId);
        }
        if self.from == NodeKey([0; 16]) || self.to == NodeKey([0; 16]) {
            return Err(ReplyValidationError::InvalidIdentity);
        }
        if self.payload_digest == [0; 32] {
            return Err(ReplyValidationError::InvalidPayloadDigest);
        }
        if self.payload_bytes > MAX_REPLY_BYTES {
            return Err(ReplyValidationError::ReplyTooLarge);
        }
        Ok(())
    }
}

impl SignedCallReply {
    pub fn sign(
        envelope: CallReplyEnvelope,
        signing_key: &SigningKey,
    ) -> Result<Self, ReplyValidationError> {
        envelope.validate()?;
        let public_key = signing_key.verifying_key().to_bytes();
        if node_key_from_public_key(&public_key) != envelope.from {
            return Err(ReplyValidationError::InvalidIdentity);
        }
        let signature = signing_key
            .sign(&canonical_reply_bytes(&envelope))
            .to_bytes();
        Ok(Self {
            envelope,
            public_key,
            signature,
        })
    }

    pub fn verify(&self) -> Result<(), ReplyValidationError> {
        self.envelope.validate()?;
        if node_key_from_public_key(&self.public_key) != self.envelope.from {
            return Err(ReplyValidationError::InvalidIdentity);
        }
        let key = VerifyingKey::from_bytes(&self.public_key)
            .map_err(|_| ReplyValidationError::InvalidPublicKey)?;
        if key.is_weak() {
            return Err(ReplyValidationError::InvalidPublicKey);
        }
        let signature = Signature::from_bytes(&self.signature);
        key.verify_strict(&canonical_reply_bytes(&self.envelope), &signature)
            .map_err(|_| ReplyValidationError::InvalidSignature)
    }

    /// Verify this reply against the exact locally retained signed request.
    /// The caller must additionally enforce its local deadline and verify the
    /// received payload bytes against payload_digest before delivering them.
    pub fn verify_for(
        &self,
        original: &SignedCall,
        local_node: NodeKey,
    ) -> Result<(), ReplyValidationError> {
        original.verify()?;
        self.verify()?;
        if self.envelope.call_id != original.envelope.call_id {
            return Err(ReplyValidationError::WrongCall);
        }
        if self.envelope.to != local_node || original.envelope.from != local_node {
            return Err(ReplyValidationError::WrongRecipient);
        }
        if self.envelope.from != original.envelope.to {
            return Err(ReplyValidationError::WrongResponder);
        }
        if self.envelope.request_fingerprint != original.fingerprint()? {
            return Err(ReplyValidationError::RequestMismatch);
        }
        if self.envelope.payload_bytes > original.envelope.max_reply_bytes {
            return Err(ReplyValidationError::ReplyTooLarge);
        }
        Ok(())
    }

    pub fn fingerprint(&self) -> Result<[u8; 32], ReplyValidationError> {
        self.verify()?;
        let mut bytes = canonical_reply_bytes(&self.envelope);
        bytes.extend_from_slice(&self.public_key);
        bytes.extend_from_slice(&self.signature);
        let digest = Sha256::digest(bytes);
        let mut out = [0u8; 32];
        out.copy_from_slice(&digest);
        Ok(out)
    }
}

fn canonical_reply_bytes(reply: &CallReplyEnvelope) -> Vec<u8> {
    let mut bytes = Vec::with_capacity(160);
    bytes.extend_from_slice(REPLY_DOMAIN);
    bytes.extend_from_slice(&reply.call_id);
    bytes.extend_from_slice(&reply.from.0);
    bytes.extend_from_slice(&reply.to.0);
    bytes.extend_from_slice(&reply.request_fingerprint);
    bytes.extend_from_slice(&reply.payload_digest);
    bytes.extend_from_slice(&reply.payload_bytes.to_le_bytes());
    bytes.extend_from_slice(&reply.issued_at.0.to_le_bytes());
    bytes
}

/// Validate that a nested call is a direct child of the supplied parent.
/// Nested calls must originate at the parent recipient and increase depth by
/// exactly one; the shared maximum depth is enforced by CallEnvelope::validate.
pub fn validate_nested_call(
    parent: &SignedCall,
    child: &SignedCall,
) -> Result<(), ReplyValidationError> {
    parent.verify()?;
    child.verify()?;
    if child.envelope.parent_call_id != Some(parent.envelope.call_id) {
        return Err(ReplyValidationError::WrongCall);
    }
    if child.envelope.from != parent.envelope.to {
        return Err(ReplyValidationError::WrongResponder);
    }
    if child.envelope.call_depth != parent.envelope.call_depth.saturating_add(1) {
        return Err(ReplyValidationError::WrongCall);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::reference_call::{CallEnvelope, ReferencePointer};
    use crate::time::LogicalTime;

    fn request(caller: &SigningKey, responder: NodeKey) -> SignedCall {
        let from = node_key_from_public_key(&caller.verifying_key().to_bytes());
        SignedCall::sign(
            CallEnvelope {
                call_id: [4; 16],
                parent_call_id: None,
                from,
                to: responder,
                return_to: Some(ReferencePointer {
                    subject: from,
                    descriptor_sequence: 1,
                    descriptor_digest: [7; 32],
                    lease_ticks: 20,
                }),
                capability_id: 2,
                payload_digest: [8; 32],
                payload_bytes: 10,
                max_reply_bytes: 64,
                lifetime_ticks: 20,
                call_depth: 0,
                issued_at: LogicalTime(1),
            },
            caller,
        )
        .unwrap()
    }

    fn reply(original: &SignedCall, responder: &SigningKey) -> SignedCallReply {
        SignedCallReply::sign(
            CallReplyEnvelope {
                call_id: original.envelope.call_id,
                from: original.envelope.to,
                to: original.envelope.from,
                request_fingerprint: original.fingerprint().unwrap(),
                payload_digest: [9; 32],
                payload_bytes: 32,
                issued_at: LogicalTime(2),
            },
            responder,
        )
        .unwrap()
    }

    #[test]
    fn reply_is_bound_to_exact_request_and_expected_peer() {
        let caller = SigningKey::from_bytes(&[21; 32]);
        let responder = SigningKey::from_bytes(&[22; 32]);
        let original = request(
            &caller,
            node_key_from_public_key(&responder.verifying_key().to_bytes()),
        );
        let signed_reply = reply(&original, &responder);
        assert!(signed_reply
            .verify_for(&original, original.envelope.from)
            .is_ok());
    }

    #[test]
    fn rejects_reply_for_other_call_or_wrong_responder() {
        let caller = SigningKey::from_bytes(&[23; 32]);
        let responder = SigningKey::from_bytes(&[24; 32]);
        let other = SigningKey::from_bytes(&[25; 32]);
        let original = request(
            &caller,
            node_key_from_public_key(&responder.verifying_key().to_bytes()),
        );
        let mut wrong_call = reply(&original, &responder);
        wrong_call.envelope.call_id = [5; 16];
        assert_eq!(
            wrong_call.verify_for(&original, original.envelope.from),
            Err(ReplyValidationError::InvalidSignature)
        );
        let wrong_responder = SignedCallReply::sign(
            CallReplyEnvelope {
                call_id: original.envelope.call_id,
                from: node_key_from_public_key(&other.verifying_key().to_bytes()),
                to: original.envelope.from,
                request_fingerprint: original.fingerprint().unwrap(),
                payload_digest: [9; 32],
                payload_bytes: 1,
                issued_at: LogicalTime(2),
            },
            &other,
        )
        .unwrap();
        assert_eq!(
            wrong_responder.verify_for(&original, original.envelope.from),
            Err(ReplyValidationError::WrongResponder)
        );
    }

    #[test]
    fn nested_call_must_point_to_parent_and_increment_depth() {
        let parent_key = SigningKey::from_bytes(&[26; 32]);
        let child_key = SigningKey::from_bytes(&[27; 32]);
        let parent = request(
            &parent_key,
            node_key_from_public_key(&child_key.verifying_key().to_bytes()),
        );
        let child_from = parent.envelope.to;
        let child = SignedCall::sign(
            CallEnvelope {
                call_id: [6; 16],
                parent_call_id: Some(parent.envelope.call_id),
                from: child_from,
                to: NodeKey([44; 16]),
                return_to: None,
                capability_id: 3,
                payload_digest: [3; 32],
                payload_bytes: 1,
                max_reply_bytes: 1,
                lifetime_ticks: 1,
                call_depth: 1,
                issued_at: LogicalTime(3),
            },
            &child_key,
        )
        .unwrap();
        assert!(validate_nested_call(&parent, &child).is_ok());
    }

    #[test]
    fn reply_size_cannot_exceed_request_budget() {
        let caller = SigningKey::from_bytes(&[28; 32]);
        let responder = SigningKey::from_bytes(&[29; 32]);
        let original = request(
            &caller,
            node_key_from_public_key(&responder.verifying_key().to_bytes()),
        );
        let oversized_reply = SignedCallReply::sign(
            CallReplyEnvelope {
                call_id: original.envelope.call_id,
                from: original.envelope.to,
                to: original.envelope.from,
                request_fingerprint: original.fingerprint().unwrap(),
                payload_digest: [9; 32],
                payload_bytes: 65,
                issued_at: LogicalTime(2),
            },
            &responder,
        )
        .unwrap();
        assert_eq!(
            oversized_reply.verify_for(&original, original.envelope.from),
            Err(ReplyValidationError::ReplyTooLarge)
        );
    }
}
