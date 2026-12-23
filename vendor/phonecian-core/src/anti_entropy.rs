//! Bounded anti-entropy inventory comparison for partition recovery.
//!
//! This module computes deterministic offer/request actions from two peer
//! inventories. It performs no I/O, does not authenticate a session, and does
//! not make advertised services reachable or authorized. Callers must populate
//! local sequence values from durable replay state and exchange the resulting
//! actions over an authenticated transport.

use std::collections::BTreeMap;

use crate::discovery::NodeKey;

/// One origin's highest sequence known by a peer. This is a high-water mark,
/// not proof that the corresponding advertisement payload is still live.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct InventoryEntry {
    pub origin: NodeKey,
    pub highest_sequence: u64,
}

/// Deterministic action needed to reconcile one origin's sequence state.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum InventoryAction {
    /// Local high-water is newer; offer only if the caller still has the
    /// matching live signed advertisement. Never fabricate an expired payload.
    Offer { origin: NodeKey, sequence: u64 },
    /// Remote high-water is newer or unknown locally; request that exact
    /// sequence and verify the origin signature before accepting its payload.
    Request { origin: NodeKey, sequence: u64 },
    /// Both peers have the same high-water mark.
    Equal { origin: NodeKey, sequence: u64 },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum InventoryError {
    CapacityExceeded,
    DuplicateOrigin,
    Unsorted,
}

impl std::fmt::Display for InventoryError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::CapacityExceeded => write!(f, "inventory exceeds configured capacity"),
            Self::DuplicateOrigin => write!(f, "inventory contains a duplicate origin"),
            Self::Unsorted => write!(f, "inventory origins must be strictly sorted"),
        }
    }
}

impl std::error::Error for InventoryError {}

/// Validate and compare two bounded, strictly sorted inventories.
///
/// Output is sorted by origin and contains at most one action per origin.
/// Inputs must be canonical; duplicates and unsorted entries fail closed rather
/// than allowing peers to disagree about which sequence wins.
pub fn compare_inventories(
    local: &[InventoryEntry],
    remote: &[InventoryEntry],
    max_entries_per_peer: usize,
) -> Result<Vec<InventoryAction>, InventoryError> {
    if local.len() > max_entries_per_peer || remote.len() > max_entries_per_peer {
        return Err(InventoryError::CapacityExceeded);
    }
    validate(local)?;
    validate(remote)?;

    let local_map: BTreeMap<NodeKey, u64> = local
        .iter()
        .map(|entry| (entry.origin, entry.highest_sequence))
        .collect();
    let remote_map: BTreeMap<NodeKey, u64> = remote
        .iter()
        .map(|entry| (entry.origin, entry.highest_sequence))
        .collect();

    let mut origins: Vec<NodeKey> = local_map.keys().chain(remote_map.keys()).copied().collect();
    origins.sort_unstable();
    origins.dedup();

    let mut actions = Vec::with_capacity(origins.len());
    for origin in origins {
        match (local_map.get(&origin), remote_map.get(&origin)) {
            (Some(local_sequence), Some(remote_sequence)) if local_sequence > remote_sequence => {
                actions.push(InventoryAction::Offer {
                    origin,
                    sequence: *local_sequence,
                });
            }
            (Some(local_sequence), Some(remote_sequence)) if local_sequence < remote_sequence => {
                actions.push(InventoryAction::Request {
                    origin,
                    sequence: *remote_sequence,
                });
            }
            (Some(sequence), Some(_)) => actions.push(InventoryAction::Equal {
                origin,
                sequence: *sequence,
            }),
            (None, Some(sequence)) => actions.push(InventoryAction::Request {
                origin,
                sequence: *sequence,
            }),
            (Some(sequence), None) => actions.push(InventoryAction::Offer {
                origin,
                sequence: *sequence,
            }),
            (None, None) => unreachable!("origin came from at least one inventory"),
        }
    }
    Ok(actions)
}

fn validate(entries: &[InventoryEntry]) -> Result<(), InventoryError> {
    for pair in entries.windows(2) {
        if pair[0].origin == pair[1].origin {
            return Err(InventoryError::DuplicateOrigin);
        }
        if pair[0].origin > pair[1].origin {
            return Err(InventoryError::Unsorted);
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn entry(origin: u8, sequence: u64) -> InventoryEntry {
        InventoryEntry {
            origin: NodeKey([origin; 16]),
            highest_sequence: sequence,
        }
    }

    #[test]
    fn compares_newer_older_equal_and_unknown_origins() {
        let local = [entry(1, 8), entry(2, 3), entry(3, 5)];
        let remote = [entry(1, 4), entry(2, 9), entry(4, 2)];
        assert_eq!(
            compare_inventories(&local, &remote, 8).unwrap(),
            vec![
                InventoryAction::Offer {
                    origin: NodeKey([1; 16]),
                    sequence: 8
                },
                InventoryAction::Request {
                    origin: NodeKey([2; 16]),
                    sequence: 9
                },
                InventoryAction::Offer {
                    origin: NodeKey([3; 16]),
                    sequence: 5
                },
                InventoryAction::Request {
                    origin: NodeKey([4; 16]),
                    sequence: 2
                },
            ]
        );
    }

    #[test]
    fn equal_sequences_are_no_ops() {
        let entries = [entry(1, 7)];
        assert_eq!(
            compare_inventories(&entries, &entries, 1).unwrap(),
            vec![InventoryAction::Equal {
                origin: NodeKey([1; 16]),
                sequence: 7
            }]
        );
    }

    #[test]
    fn rejects_duplicate_and_unsorted_origins() {
        assert_eq!(
            compare_inventories(&[entry(1, 1), entry(1, 2)], &[], 4),
            Err(InventoryError::DuplicateOrigin)
        );
        assert_eq!(
            compare_inventories(&[entry(2, 1), entry(1, 1)], &[], 4),
            Err(InventoryError::Unsorted)
        );
    }

    #[test]
    fn rejects_oversized_inventory() {
        assert_eq!(
            compare_inventories(&[entry(1, 1), entry(2, 1)], &[], 1),
            Err(InventoryError::CapacityExceeded)
        );
    }
}
