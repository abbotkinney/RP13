//! Bounded receiver state for a multi-page signed inventory snapshot.
//!
//! The caller must bind this receiver to an authenticated transport session.
//! This module validates page signatures, sender consistency, contiguous page
//! indexes, global ordering, duplicate origins, and total resource bounds. It
//! does not authenticate the transport or admit advertisements into discovery.

use std::collections::BTreeMap;

use crate::anti_entropy::InventoryEntry;
use crate::discovery::NodeKey;
use crate::inventory_protocol::{InventoryPageError, SignedInventoryPage};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum InventorySessionError {
    InvalidLimits,
    PageAfterCompletion,
    DuplicatePage,
    WrongSender,
    UnexpectedPageIndex,
    TooManyPages,
    TooManyEntries,
    DuplicateOrigin,
    NonGlobalOrdering,
    Page(InventoryPageError),
}

impl std::fmt::Display for InventorySessionError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "inventory session error: {self:?}")
    }
}

impl std::error::Error for InventorySessionError {}

impl From<InventoryPageError> for InventorySessionError {
    fn from(value: InventoryPageError) -> Self {
        Self::Page(value)
    }
}

/// Receives exactly one bounded inventory snapshot from one signed sender.
#[derive(Debug, Clone)]
pub struct InventorySession {
    expected_sender: Option<NodeKey>,
    next_page_index: u32,
    max_pages: u32,
    max_entries: usize,
    entries: BTreeMap<NodeKey, u64>,
    pending_pages: BTreeMap<u32, SignedInventoryPage>,
    complete: bool,
}

impl InventorySession {
    /// Limits are caller policy. Both must be nonzero and the page limit is
    /// additionally capped to prevent unbounded session duration.
    pub fn new(max_pages: u32, max_entries: usize) -> Result<Self, InventorySessionError> {
        if max_pages == 0 || max_pages > 1024 || max_entries == 0 || max_entries > 65_536 {
            return Err(InventorySessionError::InvalidLimits);
        }
        Ok(Self {
            expected_sender: None,
            next_page_index: 0,
            max_pages,
            max_entries,
            entries: BTreeMap::new(),
            pending_pages: BTreeMap::new(),
            complete: false,
        })
    }

    /// Accept one independently signed encoded page.
    ///
    /// Returns true only when the final page has been accepted. Invalid pages
    /// do not mutate the accumulated snapshot.
    pub fn accept_page(&mut self, encoded: &[u8]) -> Result<bool, InventorySessionError> {
        if self.complete {
            return Err(InventorySessionError::PageAfterCompletion);
        }
        let page = SignedInventoryPage::decode(encoded)?;
        self.accept_verified(page)
    }

    fn accept_verified(
        &mut self,
        page: SignedInventoryPage,
    ) -> Result<bool, InventorySessionError> {
        if page.page_index >= self.max_pages {
            return Err(InventorySessionError::TooManyPages);
        }
        if page.page_index + 1 == self.max_pages && page.has_more {
            return Err(InventorySessionError::TooManyPages);
        }
        if let Some(sender) = self.expected_sender {
            if page.sender != sender {
                return Err(InventorySessionError::WrongSender);
            }
        }
        if page.page_index < self.next_page_index
            || self.pending_pages.contains_key(&page.page_index)
        {
            return Err(InventorySessionError::DuplicatePage);
        }
        if self
            .pending_pages
            .range(..page.page_index)
            .any(|(_, pending)| !pending.has_more)
            || (!page.has_more
                && self
                    .pending_pages
                    .range((page.page_index + 1)..)
                    .next()
                    .is_some())
        {
            return Err(InventorySessionError::PageAfterCompletion);
        }

        // Buffer out-of-order arrivals. Work on copies so a bad page never
        // partially mutates the accepted snapshot or the reorder queue.
        let sender = self.expected_sender.unwrap_or(page.sender);
        let mut pending = self.pending_pages.clone();
        pending.insert(page.page_index, page);
        let mut entries = self.entries.clone();
        let mut next_page_index = self.next_page_index;
        let mut complete = false;

        while let Some(next_page) = pending.get(&next_page_index).cloned() {
            if entries.len().saturating_add(next_page.entries.len()) > self.max_entries {
                return Err(InventorySessionError::TooManyEntries);
            }
            if let (Some(last), Some(first)) = (
                entries.keys().next_back(),
                next_page.entries.first().map(|entry| &entry.origin),
            ) {
                if first <= last {
                    return Err(if first == last {
                        InventorySessionError::DuplicateOrigin
                    } else {
                        InventorySessionError::NonGlobalOrdering
                    });
                }
            }
            for entry in &next_page.entries {
                if entries.contains_key(&entry.origin) {
                    return Err(InventorySessionError::DuplicateOrigin);
                }
            }
            for InventoryEntry {
                origin,
                highest_sequence,
            } in &next_page.entries
            {
                entries.insert(*origin, *highest_sequence);
            }
            pending.remove(&next_page_index);
            next_page_index += 1;
            if !next_page.has_more {
                if !pending.is_empty() {
                    return Err(InventorySessionError::PageAfterCompletion);
                }
                complete = true;
                break;
            }
        }

        self.expected_sender = Some(sender);
        self.pending_pages = pending;
        self.entries = entries;
        self.next_page_index = next_page_index;
        self.complete = complete;
        Ok(self.complete)
    }

    pub fn is_complete(&self) -> bool {
        self.complete
    }

    pub fn sender(&self) -> Option<NodeKey> {
        self.expected_sender
    }

    /// Returns a stable sorted view only after the final page is received.
    pub fn completed_entries(&self) -> Option<Vec<InventoryEntry>> {
        self.complete.then(|| {
            self.entries
                .iter()
                .map(|(origin, highest_sequence)| InventoryEntry {
                    origin: *origin,
                    highest_sequence: *highest_sequence,
                })
                .collect()
        })
    }

    pub fn accepted_page_count(&self) -> u32 {
        self.next_page_index
    }

    /// Number of authenticated pages buffered while waiting for an earlier page.
    pub fn buffered_page_count(&self) -> usize {
        self.pending_pages.len()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::authenticated_discovery::node_key_from_public_key;
    use ed25519_dalek::SigningKey;

    fn key(seed: u8) -> SigningKey {
        SigningKey::from_bytes(&[seed; 32])
    }

    fn entry(id: u8, sequence: u64) -> InventoryEntry {
        InventoryEntry {
            origin: NodeKey([id; 16]),
            highest_sequence: sequence,
        }
    }

    fn page(key: &SigningKey, index: u32, more: bool, entries: Vec<InventoryEntry>) -> Vec<u8> {
        let sender = node_key_from_public_key(&key.verifying_key().to_bytes());
        SignedInventoryPage::sign(sender, index, more, entries, key)
            .unwrap()
            .encode()
            .unwrap()
    }

    #[test]
    fn accepts_contiguous_pages_and_exposes_only_completed_snapshot() {
        let signer = key(7);
        let mut session = InventorySession::new(4, 10).unwrap();
        assert!(!session
            .accept_page(&page(&signer, 0, true, vec![entry(1, 4)]))
            .unwrap());
        assert!(session.completed_entries().is_none());
        assert!(session
            .accept_page(&page(&signer, 1, false, vec![entry(2, 9)]))
            .unwrap());
        assert_eq!(
            session.completed_entries().unwrap(),
            vec![entry(1, 4), entry(2, 9)]
        );
    }

    #[test]
    fn buffers_multiple_out_of_order_pages_until_gap_is_filled() {
        let signer = key(9);
        let mut session = InventorySession::new(4, 10).unwrap();
        assert!(!session
            .accept_page(&page(&signer, 2, false, vec![entry(3, 7)]))
            .unwrap());
        assert!(!session
            .accept_page(&page(&signer, 1, true, vec![entry(2, 5)]))
            .unwrap());
        assert_eq!(session.buffered_page_count(), 2);
        assert_eq!(session.accepted_page_count(), 0);
        assert!(session
            .accept_page(&page(&signer, 0, true, vec![entry(1, 3)]))
            .unwrap());
        assert_eq!(session.buffered_page_count(), 0);
        assert_eq!(session.accepted_page_count(), 3);
        assert_eq!(
            session.completed_entries().unwrap(),
            vec![entry(1, 3), entry(2, 5), entry(3, 7)]
        );
    }

    #[test]
    fn rejects_duplicate_buffered_page_index() {
        let signer = key(9);
        let mut session = InventorySession::new(4, 10).unwrap();
        let second = page(&signer, 1, false, vec![entry(2, 5)]);
        assert!(!session.accept_page(&second).unwrap());
        assert_eq!(
            session.accept_page(&second),
            Err(InventorySessionError::DuplicatePage)
        );
        assert_eq!(session.buffered_page_count(), 1);
    }

    #[test]
    fn rejects_sender_switch_and_duplicate_or_unsorted_origins() {
        let first = key(7);
        let second = key(8);
        let mut session = InventorySession::new(4, 10).unwrap();
        session
            .accept_page(&page(&first, 0, true, vec![entry(2, 1)]))
            .unwrap();
        assert_eq!(
            session.accept_page(&page(&second, 1, false, vec![entry(3, 1)])),
            Err(InventorySessionError::WrongSender)
        );
        assert_eq!(
            session.accept_page(&page(&first, 1, false, vec![entry(2, 8)])),
            Err(InventorySessionError::DuplicateOrigin)
        );
        assert_eq!(
            session.accept_page(&page(&first, 1, false, vec![entry(1, 8)])),
            Err(InventorySessionError::NonGlobalOrdering)
        );
        assert_eq!(session.accepted_page_count(), 1);
    }

    #[test]
    fn enforces_page_and_entry_limits_and_rejects_after_completion() {
        let signer = key(7);
        assert_eq!(
            InventorySession::new(0, 1).err(),
            Some(InventorySessionError::InvalidLimits)
        );
        let mut session = InventorySession::new(1, 1).unwrap();
        assert!(session
            .accept_page(&page(&signer, 0, false, vec![entry(1, 1)]))
            .unwrap());
        assert_eq!(
            session.accept_page(&page(&signer, 1, false, vec![])),
            Err(InventorySessionError::PageAfterCompletion)
        );
    }

    #[test]
    fn rejects_more_pages_flag_on_last_permitted_page() {
        let signer = key(7);
        let mut session = InventorySession::new(2, 10).unwrap();
        assert_eq!(
            session.accept_page(&page(&signer, 1, true, vec![entry(2, 5)])),
            Err(InventorySessionError::TooManyPages)
        );
        assert_eq!(session.buffered_page_count(), 0);
        assert_eq!(session.accepted_page_count(), 0);
    }

    #[test]
    fn rejects_global_entry_limit() {
        let signer = key(7);
        let mut session = InventorySession::new(4, 1).unwrap();
        session
            .accept_page(&page(&signer, 0, true, vec![entry(1, 1)]))
            .unwrap();
        assert_eq!(
            session.accept_page(&page(&signer, 1, false, vec![entry(2, 1)])),
            Err(InventorySessionError::TooManyEntries)
        );
        assert_eq!(session.accepted_page_count(), 1);
    }
}
