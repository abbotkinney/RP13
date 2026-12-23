//! Mutual identity handshake for Phonecian peer transports.
//!
//! This is a transport-neutral three-message proof. Both sides sign the same
//! nonce-bound transcript; hosts must generate unpredictable nonces, enforce
//! receiver-local deadlines, and persist/reject replayed challenge nonces.
//! Authentication does not itself authorize routes, capabilities, or data.

use ed25519_dalek::{Signature, Signer, SigningKey, VerifyingKey};
use sha2::{Digest, Sha256};

use crate::authenticated_discovery::node_key_from_public_key;
use crate::discovery::NodeKey;

const CHALLENGE_DOMAIN: &[u8] = b"PHONECIAN-PEER-HANDSHAKE-CHALLENGE-V1";
const RESPONSE_DOMAIN: &[u8] = b"PHONECIAN-PEER-HANDSHAKE-RESPONSE-V1";
const FINISH_DOMAIN: &[u8] = b"PHONECIAN-PEER-HANDSHAKE-FINISH-V1";
pub const MAX_HANDSHAKE_LIFETIME_TICKS: u32 = 3_600;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct HandshakeChallenge {
    pub initiator: NodeKey,
    pub responder: NodeKey,
    pub nonce: [u8; 32],
    pub lifetime_ticks: u32,
    pub public_key: [u8; 32],
    pub signature: [u8; 64],
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct HandshakeResponse {
    pub initiator: NodeKey,
    pub responder: NodeKey,
    pub challenge_digest: [u8; 32],
    pub responder_nonce: [u8; 32],
    pub public_key: [u8; 32],
    pub signature: [u8; 64],
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct HandshakeFinish {
    pub initiator: NodeKey,
    pub responder: NodeKey,
    pub transcript_digest: [u8; 32],
    pub public_key: [u8; 32],
    pub signature: [u8; 64],
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HandshakeError {
    InvalidIdentity,
    InvalidNonce,
    InvalidLifetime,
    InvalidPublicKey,
    InvalidSignature,
    WrongPeer,
    TranscriptMismatch,
}

impl HandshakeChallenge {
    pub fn sign(
        initiator: NodeKey,
        responder: NodeKey,
        nonce: [u8; 32],
        lifetime_ticks: u32,
        key: &SigningKey,
    ) -> Result<Self, HandshakeError> {
        if initiator == NodeKey([0; 16]) || responder == NodeKey([0; 16]) || initiator == responder
        {
            return Err(HandshakeError::InvalidIdentity);
        }
        if nonce == [0; 32] {
            return Err(HandshakeError::InvalidNonce);
        }
        if lifetime_ticks == 0 || lifetime_ticks > MAX_HANDSHAKE_LIFETIME_TICKS {
            return Err(HandshakeError::InvalidLifetime);
        }
        let public_key = key.verifying_key().to_bytes();
        if node_key_from_public_key(&public_key) != initiator {
            return Err(HandshakeError::InvalidIdentity);
        }
        let mut value = Self {
            initiator,
            responder,
            nonce,
            lifetime_ticks,
            public_key,
            signature: [0; 64],
        };
        value.signature = key.sign(&challenge_bytes(&value)).to_bytes();
        Ok(value)
    }

    pub fn verify(&self) -> Result<(), HandshakeError> {
        if self.initiator == NodeKey([0; 16])
            || self.responder == NodeKey([0; 16])
            || self.initiator == self.responder
        {
            return Err(HandshakeError::InvalidIdentity);
        }
        if self.nonce == [0; 32] {
            return Err(HandshakeError::InvalidNonce);
        }
        if self.lifetime_ticks == 0 || self.lifetime_ticks > MAX_HANDSHAKE_LIFETIME_TICKS {
            return Err(HandshakeError::InvalidLifetime);
        }
        verify_signature(
            &self.public_key,
            &self.signature,
            &challenge_bytes(self),
            self.initiator,
        )
    }

    pub fn digest(&self) -> Result<[u8; 32], HandshakeError> {
        self.verify()?;
        Ok(hash(&challenge_bytes(self)))
    }
}

impl HandshakeResponse {
    pub fn sign(
        challenge: &HandshakeChallenge,
        responder_nonce: [u8; 32],
        key: &SigningKey,
    ) -> Result<Self, HandshakeError> {
        challenge.verify()?;
        if responder_nonce == [0; 32] || responder_nonce == challenge.nonce {
            return Err(HandshakeError::InvalidNonce);
        }
        let public_key = key.verifying_key().to_bytes();
        if node_key_from_public_key(&public_key) != challenge.responder {
            return Err(HandshakeError::WrongPeer);
        }
        let mut value = Self {
            initiator: challenge.initiator,
            responder: challenge.responder,
            challenge_digest: challenge.digest()?,
            responder_nonce,
            public_key,
            signature: [0; 64],
        };
        value.signature = key.sign(&response_bytes(&value)).to_bytes();
        Ok(value)
    }

    pub fn verify_for(&self, challenge: &HandshakeChallenge) -> Result<(), HandshakeError> {
        challenge.verify()?;
        if self.initiator != challenge.initiator || self.responder != challenge.responder {
            return Err(HandshakeError::WrongPeer);
        }
        if self.responder_nonce == [0; 32] || self.responder_nonce == challenge.nonce {
            return Err(HandshakeError::InvalidNonce);
        }
        if self.challenge_digest != challenge.digest()? {
            return Err(HandshakeError::TranscriptMismatch);
        }
        verify_signature(
            &self.public_key,
            &self.signature,
            &response_bytes(self),
            self.responder,
        )
    }

    pub fn transcript_digest(
        &self,
        challenge: &HandshakeChallenge,
    ) -> Result<[u8; 32], HandshakeError> {
        self.verify_for(challenge)?;
        let mut bytes = challenge_bytes(challenge);
        bytes.extend_from_slice(&response_bytes(self));
        Ok(hash(&bytes))
    }
}

impl HandshakeFinish {
    /// Final proof from the initiator. The responder verifies this before
    /// treating the handshake as mutually authenticated.
    pub fn sign(
        challenge: &HandshakeChallenge,
        response: &HandshakeResponse,
        key: &SigningKey,
    ) -> Result<Self, HandshakeError> {
        response.verify_for(challenge)?;
        let public_key = key.verifying_key().to_bytes();
        if node_key_from_public_key(&public_key) != challenge.initiator {
            return Err(HandshakeError::WrongPeer);
        }
        let mut value = Self {
            initiator: challenge.initiator,
            responder: challenge.responder,
            transcript_digest: response.transcript_digest(challenge)?,
            public_key,
            signature: [0; 64],
        };
        value.signature = key.sign(&finish_bytes(&value)).to_bytes();
        Ok(value)
    }

    pub fn verify_for(
        &self,
        challenge: &HandshakeChallenge,
        response: &HandshakeResponse,
    ) -> Result<(), HandshakeError> {
        let digest = response.transcript_digest(challenge)?;
        if self.initiator != challenge.initiator
            || self.responder != challenge.responder
            || self.transcript_digest != digest
        {
            return Err(HandshakeError::TranscriptMismatch);
        }
        verify_signature(
            &self.public_key,
            &self.signature,
            &finish_bytes(self),
            self.initiator,
        )
    }
}

fn verify_signature(
    public_key: &[u8; 32],
    signature: &[u8; 64],
    message: &[u8],
    expected: NodeKey,
) -> Result<(), HandshakeError> {
    if node_key_from_public_key(public_key) != expected {
        return Err(HandshakeError::InvalidIdentity);
    }
    let key = VerifyingKey::from_bytes(public_key).map_err(|_| HandshakeError::InvalidPublicKey)?;
    if key.is_weak() {
        return Err(HandshakeError::InvalidPublicKey);
    }
    key.verify_strict(message, &Signature::from_bytes(signature))
        .map_err(|_| HandshakeError::InvalidSignature)
}

fn challenge_bytes(value: &HandshakeChallenge) -> Vec<u8> {
    let mut bytes = Vec::with_capacity(160);
    bytes.extend_from_slice(CHALLENGE_DOMAIN);
    bytes.extend_from_slice(&value.initiator.0);
    bytes.extend_from_slice(&value.responder.0);
    bytes.extend_from_slice(&value.nonce);
    bytes.extend_from_slice(&value.lifetime_ticks.to_le_bytes());
    bytes.extend_from_slice(&value.public_key);
    bytes
}

fn response_bytes(value: &HandshakeResponse) -> Vec<u8> {
    let mut bytes = Vec::with_capacity(160);
    bytes.extend_from_slice(RESPONSE_DOMAIN);
    bytes.extend_from_slice(&value.initiator.0);
    bytes.extend_from_slice(&value.responder.0);
    bytes.extend_from_slice(&value.challenge_digest);
    bytes.extend_from_slice(&value.responder_nonce);
    bytes.extend_from_slice(&value.public_key);
    bytes
}

fn finish_bytes(value: &HandshakeFinish) -> Vec<u8> {
    let mut bytes = Vec::with_capacity(128);
    bytes.extend_from_slice(FINISH_DOMAIN);
    bytes.extend_from_slice(&value.initiator.0);
    bytes.extend_from_slice(&value.responder.0);
    bytes.extend_from_slice(&value.transcript_digest);
    bytes.extend_from_slice(&value.public_key);
    bytes
}

fn hash(bytes: &[u8]) -> [u8; 32] {
    let digest = Sha256::digest(bytes);
    let mut out = [0; 32];
    out.copy_from_slice(&digest);
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn key(seed: u8) -> SigningKey {
        SigningKey::from_bytes(&[seed; 32])
    }

    #[test]
    fn three_message_exchange_authenticates_both_peers_and_transcript() {
        let initiator = key(51);
        let responder = key(52);
        let a = node_key_from_public_key(&initiator.verifying_key().to_bytes());
        let b = node_key_from_public_key(&responder.verifying_key().to_bytes());
        let challenge = HandshakeChallenge::sign(a, b, [1; 32], 100, &initiator).unwrap();
        let response = HandshakeResponse::sign(&challenge, [2; 32], &responder).unwrap();
        response.verify_for(&challenge).unwrap();
        let finish = HandshakeFinish::sign(&challenge, &response, &initiator).unwrap();
        finish.verify_for(&challenge, &response).unwrap();
    }

    #[test]
    fn rejects_wrong_peer_and_tampered_transcript() {
        let initiator = key(53);
        let responder = key(54);
        let other = key(55);
        let a = node_key_from_public_key(&initiator.verifying_key().to_bytes());
        let b = node_key_from_public_key(&responder.verifying_key().to_bytes());
        let challenge = HandshakeChallenge::sign(a, b, [3; 32], 100, &initiator).unwrap();
        assert!(HandshakeResponse::sign(&challenge, [4; 32], &other).is_err());
        let response = HandshakeResponse::sign(&challenge, [4; 32], &responder).unwrap();
        let mut changed = response;
        changed.responder_nonce = [5; 32];
        assert_eq!(
            changed.verify_for(&challenge),
            Err(HandshakeError::InvalidSignature)
        );
    }

    #[test]
    fn rejects_zero_nonce_and_excessive_lifetime() {
        let initiator = key(56);
        let responder = key(57);
        let a = node_key_from_public_key(&initiator.verifying_key().to_bytes());
        let b = node_key_from_public_key(&responder.verifying_key().to_bytes());
        assert_eq!(
            HandshakeChallenge::sign(a, b, [0; 32], 10, &initiator).err(),
            Some(HandshakeError::InvalidNonce)
        );
        assert_eq!(
            HandshakeChallenge::sign(a, b, [6; 32], MAX_HANDSHAKE_LIFETIME_TICKS + 1, &initiator)
                .err(),
            Some(HandshakeError::InvalidLifetime)
        );
    }
}
