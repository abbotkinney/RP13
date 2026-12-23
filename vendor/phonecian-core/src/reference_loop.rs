//! Small bounded loops over Oscar's recursive reference-and-return protocol.
//!
//! A data reference points either to a public object or to an encrypted object.
//! The reference describes visibility and integrity metadata; it does not fetch,
//! decrypt, authorize, or grant access. Those actions remain host responsibilities.
//! Repeated peers and changing routes are allowed; repeated call IDs and the
//! local hop budget stop an unbounded cycle.

use crate::discovery::NodeKey;
use crate::reference_call::{ReferencePointer, MAX_CALL_DEPTH};

pub const MAX_LOOP_HOPS: u8 = MAX_CALL_DEPTH;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct DataReference {
    pub object_id: [u8; 32],
    pub visibility: ReferenceVisibility,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ReferenceVisibility {
    Public {
        content_digest: [u8; 32],
    },
    Encrypted {
        key_id: [u8; 16],
        ciphertext_digest: [u8; 32],
    },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct LoopHop {
    pub call_id: [u8; 16],
    pub from: NodeKey,
    pub to: NodeKey,
    pub return_to: Option<ReferencePointer>,
    pub data: DataReference,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LoopError {
    InvalidBudget,
    HopLimitReached,
    RepeatedCall,
    InvalidIdentity,
    InvalidReference,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ReferenceLoop {
    max_hops: u8,
    hops: Vec<LoopHop>,
}

impl ReferenceLoop {
    pub fn new(max_hops: u8) -> Result<Self, LoopError> {
        if max_hops == 0 || max_hops > MAX_LOOP_HOPS {
            return Err(LoopError::InvalidBudget);
        }
        Ok(Self {
            max_hops,
            hops: Vec::with_capacity(usize::from(max_hops)),
        })
    }

    /// Returning to a previously visited peer is allowed; replaying a call ID is not.
    pub fn push(&mut self, hop: LoopHop) -> Result<(), LoopError> {
        if self.hops.len() >= usize::from(self.max_hops) {
            return Err(LoopError::HopLimitReached);
        }
        if hop.call_id == [0; 16] || self.hops.iter().any(|seen| seen.call_id == hop.call_id) {
            return Err(LoopError::RepeatedCall);
        }
        if hop.from == NodeKey([0; 16]) || hop.to == NodeKey([0; 16]) {
            return Err(LoopError::InvalidIdentity);
        }
        if hop.data.object_id == [0; 32] {
            return Err(LoopError::InvalidReference);
        }
        match hop.data.visibility {
            ReferenceVisibility::Public { content_digest } if content_digest == [0; 32] => {
                return Err(LoopError::InvalidReference);
            }
            ReferenceVisibility::Encrypted {
                key_id,
                ciphertext_digest,
            } if key_id == [0; 16] || ciphertext_digest == [0; 32] => {
                return Err(LoopError::InvalidReference);
            }
            _ => {}
        }
        if let Some(reference) = hop.return_to {
            if reference.subject != hop.from
                || reference.descriptor_sequence == 0
                || reference.descriptor_digest == [0; 32]
                || reference.lease_ticks == 0
            {
                return Err(LoopError::InvalidReference);
            }
        }
        self.hops.push(hop);
        Ok(())
    }

    pub fn hops(&self) -> &[LoopHop] {
        &self.hops
    }

    pub fn remaining_hops(&self) -> u8 {
        self.max_hops.saturating_sub(self.hops.len() as u8)
    }

    pub fn is_complete(&self) -> bool {
        self.remaining_hops() == 0
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn data(visibility: ReferenceVisibility) -> DataReference {
        DataReference {
            object_id: [1; 32],
            visibility,
        }
    }

    fn hop(call_id: u8, from: u8, to: u8) -> LoopHop {
        LoopHop {
            call_id: [call_id; 16],
            from: NodeKey([from; 16]),
            to: NodeKey([to; 16]),
            return_to: None,
            data: data(ReferenceVisibility::Public {
                content_digest: [2; 32],
            }),
        }
    }

    #[test]
    fn permits_a_return_loop_but_stops_at_the_local_budget() {
        let mut flow = ReferenceLoop::new(3).unwrap();
        flow.push(hop(1, 1, 2)).unwrap();
        flow.push(hop(2, 2, 3)).unwrap();
        flow.push(hop(3, 3, 1)).unwrap();
        assert!(flow.is_complete());
        assert_eq!(flow.remaining_hops(), 0);
        assert_eq!(flow.push(hop(4, 1, 2)), Err(LoopError::HopLimitReached));
    }

    #[test]
    fn rejects_replayed_call_ids_without_forbidding_repeated_peers() {
        let mut flow = ReferenceLoop::new(4).unwrap();
        flow.push(hop(1, 1, 2)).unwrap();
        assert_eq!(flow.push(hop(1, 2, 1)), Err(LoopError::RepeatedCall));
        flow.push(hop(2, 2, 1)).unwrap();
        assert_eq!(flow.hops().len(), 2);
    }

    #[test]
    fn supports_public_and_encrypted_points_without_carrying_keys() {
        let mut flow = ReferenceLoop::new(2).unwrap();
        flow.push(hop(1, 1, 2)).unwrap();
        let mut encrypted = hop(2, 2, 1);
        encrypted.data = data(ReferenceVisibility::Encrypted {
            key_id: [3; 16],
            ciphertext_digest: [4; 32],
        });
        flow.push(encrypted).unwrap();
        assert!(flow.is_complete());
    }

    #[test]
    fn rejects_missing_encryption_metadata_and_invalid_budgets() {
        assert_eq!(ReferenceLoop::new(0), Err(LoopError::InvalidBudget));
        assert_eq!(
            ReferenceLoop::new(MAX_LOOP_HOPS + 1),
            Err(LoopError::InvalidBudget)
        );
        let mut flow = ReferenceLoop::new(1).unwrap();
        let mut invalid = hop(1, 1, 2);
        invalid.data.visibility = ReferenceVisibility::Encrypted {
            key_id: [0; 16],
            ciphertext_digest: [4; 32],
        };
        assert_eq!(flow.push(invalid), Err(LoopError::InvalidReference));
    }
}
