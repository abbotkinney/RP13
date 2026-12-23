//! Signed, bounded inventory pages for anti-entropy exchange.
//!
//! A page authenticates the peer that supplied the inventory snapshot. It does
//! not prove that every listed origin is reachable or that a corresponding
//! advertisement payload remains available. Requested advertisements must still
//! pass their own origin signature and durable replay checks.

use ed25519_dalek::{Signature, Signer, SigningKey, VerifyingKey};

use crate::anti_entropy::{InventoryEntry, InventoryError};
use crate::authenticated_discovery::node_key_from_public_key;
use crate::discovery::NodeKey;

const MAGIC: &[u8; 4] = b"PHNI";
const VERSION: u8 = 1;
const DOMAIN: &[u8] = b"PHONECIAN-INVENTORY-PAGE-V1";
const ENTRY_LEN: usize = 16 + 8;
const FIXED_LEN: usize = 4 + 1 + 4 + 1 + 2 + 32 + 64;

/// Maximum inventory entries carried by one signed page.
pub const MAX_PAGE_ENTRIES: usize = 64;
/// Maximum encoded size of a signed inventory page.
pub const MAX_INVENTORY_PAGE_LEN: usize = FIXED_LEN + MAX_PAGE_ENTRIES * ENTRY_LEN;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SignedInventoryPage {
    pub sender: NodeKey,
    pub page_index: u32,
    pub has_more: bool,
    pub entries: Vec<InventoryEntry>,
    pub public_key: [u8; 32],
    pub signature: [u8; 64],
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum InventoryPageError {
    TooManyEntries,
    InvalidOrdering,
    InvalidPublicKey,
    SenderKeyMismatch,
    InvalidSignature,
    MalformedPacket,
    Inventory(InventoryError),
}

impl std::fmt::Display for InventoryPageError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "inventory page error: {self:?}")
    }
}

impl std::error::Error for InventoryPageError {}

impl From<InventoryError> for InventoryPageError {
    fn from(value: InventoryError) -> Self {
        Self::Inventory(value)
    }
}

impl SignedInventoryPage {
    /// Create and sign one canonical page. Page pagination and session binding
    /// are handled by the caller; every page is independently signed.
    pub fn sign(
        sender: NodeKey,
        page_index: u32,
        has_more: bool,
        entries: Vec<InventoryEntry>,
        key: &SigningKey,
    ) -> Result<Self, InventoryPageError> {
        let public_key = key.verifying_key().to_bytes();
        if node_key_from_public_key(&public_key) != sender {
            return Err(InventoryPageError::SenderKeyMismatch);
        }
        validate_entries(&entries)?;
        let mut page = Self {
            sender,
            page_index,
            has_more,
            entries,
            public_key,
            signature: [0; 64],
        };
        page.signature = key.sign(&page.signing_bytes()).to_bytes();
        Ok(page)
    }

    pub fn verify(&self) -> Result<(), InventoryPageError> {
        validate_entries(&self.entries)?;
        if node_key_from_public_key(&self.public_key) != self.sender {
            return Err(InventoryPageError::SenderKeyMismatch);
        }
        let key = VerifyingKey::from_bytes(&self.public_key)
            .map_err(|_| InventoryPageError::InvalidPublicKey)?;
        if key.is_weak() {
            return Err(InventoryPageError::InvalidPublicKey);
        }
        key.verify_strict(
            &self.signing_bytes(),
            &Signature::from_bytes(&self.signature),
        )
        .map_err(|_| InventoryPageError::InvalidSignature)
    }

    /// Canonical binary encoding; signatures are checked before emission.
    pub fn encode(&self) -> Result<Vec<u8>, InventoryPageError> {
        self.verify()?;
        let mut out = Vec::with_capacity(FIXED_LEN + self.entries.len() * ENTRY_LEN);
        out.extend_from_slice(MAGIC);
        out.push(VERSION);
        out.extend_from_slice(&self.page_index.to_le_bytes());
        out.push(u8::from(self.has_more));
        out.extend_from_slice(&(self.entries.len() as u16).to_le_bytes());
        for entry in &self.entries {
            out.extend_from_slice(&entry.origin.0);
            out.extend_from_slice(&entry.highest_sequence.to_le_bytes());
        }
        out.extend_from_slice(&self.public_key);
        out.extend_from_slice(&self.signature);
        if out.len() > MAX_INVENTORY_PAGE_LEN {
            return Err(InventoryPageError::TooManyEntries);
        }
        Ok(out)
    }

    /// Decode a complete page, rejecting unknown versions, trailing bytes,
    /// invalid flags, noncanonical ordering, and invalid signatures.
    pub fn decode(bytes: &[u8]) -> Result<Self, InventoryPageError> {
        if bytes.len() < FIXED_LEN
            || bytes.len() > MAX_INVENTORY_PAGE_LEN
            || &bytes[..4] != MAGIC
            || bytes[4] != VERSION
            || bytes[9] > 1
        {
            return Err(InventoryPageError::MalformedPacket);
        }
        let page_index = u32::from_le_bytes(
            bytes[5..9]
                .try_into()
                .map_err(|_| InventoryPageError::MalformedPacket)?,
        );
        let has_more = bytes[9] == 1;
        let count = usize::from(u16::from_le_bytes(
            bytes[10..12]
                .try_into()
                .map_err(|_| InventoryPageError::MalformedPacket)?,
        ));
        if count > MAX_PAGE_ENTRIES || bytes.len() != FIXED_LEN + count * ENTRY_LEN {
            return Err(InventoryPageError::MalformedPacket);
        }
        let mut offset = 12;
        let mut entries = Vec::with_capacity(count);
        for _ in 0..count {
            let mut origin = [0; 16];
            origin.copy_from_slice(&bytes[offset..offset + 16]);
            offset += 16;
            let highest_sequence = u64::from_le_bytes(
                bytes[offset..offset + 8]
                    .try_into()
                    .map_err(|_| InventoryPageError::MalformedPacket)?,
            );
            offset += 8;
            entries.push(InventoryEntry {
                origin: NodeKey(origin),
                highest_sequence,
            });
        }
        let mut public_key = [0; 32];
        public_key.copy_from_slice(&bytes[offset..offset + 32]);
        offset += 32;
        let mut signature = [0; 64];
        signature.copy_from_slice(&bytes[offset..offset + 64]);
        let sender = node_key_from_public_key(&public_key);
        let page = Self {
            sender,
            page_index,
            has_more,
            entries,
            public_key,
            signature,
        };
        page.verify()?;
        Ok(page)
    }

    fn signing_bytes(&self) -> Vec<u8> {
        let mut bytes =
            Vec::with_capacity(DOMAIN.len() + 32 + 16 + 4 + 1 + 2 + self.entries.len() * ENTRY_LEN);
        bytes.extend_from_slice(DOMAIN);
        bytes.extend_from_slice(&self.public_key);
        bytes.extend_from_slice(&self.sender.0);
        bytes.extend_from_slice(&self.page_index.to_le_bytes());
        bytes.push(u8::from(self.has_more));
        bytes.extend_from_slice(&(self.entries.len() as u16).to_le_bytes());
        for entry in &self.entries {
            bytes.extend_from_slice(&entry.origin.0);
            bytes.extend_from_slice(&entry.highest_sequence.to_le_bytes());
        }
        bytes
    }
}

fn validate_entries(entries: &[InventoryEntry]) -> Result<(), InventoryPageError> {
    if entries.len() > MAX_PAGE_ENTRIES {
        return Err(InventoryPageError::TooManyEntries);
    }
    for pair in entries.windows(2) {
        if pair[0].origin >= pair[1].origin {
            return Err(InventoryPageError::InvalidOrdering);
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn key(seed: u8) -> SigningKey {
        SigningKey::from_bytes(&[seed; 32])
    }

    fn entry(id: u8, sequence: u64) -> InventoryEntry {
        InventoryEntry {
            origin: NodeKey([id; 16]),
            highest_sequence: sequence,
        }
    }

    #[test]
    fn signed_page_round_trips() {
        let signer = key(4);
        let sender = node_key_from_public_key(&signer.verifying_key().to_bytes());
        let page =
            SignedInventoryPage::sign(sender, 2, true, vec![entry(1, 8), entry(3, 12)], &signer)
                .unwrap();
        let bytes = page.encode().unwrap();
        assert_eq!(SignedInventoryPage::decode(&bytes).unwrap(), page);
    }

    #[test]
    fn tampered_inventory_is_rejected() {
        let signer = key(4);
        let sender = node_key_from_public_key(&signer.verifying_key().to_bytes());
        let page = SignedInventoryPage::sign(sender, 0, false, vec![entry(1, 8)], &signer).unwrap();
        let mut bytes = page.encode().unwrap();
        bytes[12 + 16] ^= 1;
        assert_eq!(
            SignedInventoryPage::decode(&bytes),
            Err(InventoryPageError::InvalidSignature)
        );
    }

    #[test]
    fn rejects_trailing_bytes_and_invalid_order() {
        let signer = key(4);
        let sender = node_key_from_public_key(&signer.verifying_key().to_bytes());
        let page = SignedInventoryPage::sign(sender, 0, false, vec![entry(1, 1)], &signer).unwrap();
        let mut bytes = page.encode().unwrap();
        bytes.push(0);
        assert_eq!(
            SignedInventoryPage::decode(&bytes),
            Err(InventoryPageError::MalformedPacket)
        );
        assert_eq!(
            SignedInventoryPage::sign(sender, 0, false, vec![entry(2, 1), entry(1, 1)], &signer)
                .err(),
            Some(InventoryPageError::InvalidOrdering)
        );
    }

    #[test]
    fn rejects_more_than_one_page_of_entries() {
        let signer = key(4);
        let sender = node_key_from_public_key(&signer.verifying_key().to_bytes());
        let entries = (0..=MAX_PAGE_ENTRIES)
            .map(|id| entry(id as u8, 1))
            .collect();
        assert_eq!(
            SignedInventoryPage::sign(sender, 0, false, entries, &signer).err(),
            Some(InventoryPageError::TooManyEntries)
        );
    }

    #[test]
    fn page_identity_is_bound_to_signing_key() {
        let signer = key(4);
        assert_eq!(
            SignedInventoryPage::sign(NodeKey([9; 16]), 0, false, vec![entry(1, 1)], &signer,)
                .err(),
            Some(InventoryPageError::SenderKeyMismatch)
        );
    }
}
