//! Bounded host-owned ledger for outgoing Oscar calls and their replies.
//!
//! The ledger is deliberately transport-neutral. Hosts persist snapshots using
//! their own atomic/encrypted storage, restore with signature verification, and
//! deliver accepted reply payloads only after checking their bytes against the
//! signed digest. This ledger tracks protocol state; it cannot make arbitrary
//! application side effects exactly-once.

use std::collections::BTreeMap;

use crate::call_reply::{ReplyValidationError, SignedCallReply};
use crate::discovery::NodeKey;
use crate::reference_call::SignedCall;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CallState {
    Pending,
    Completed,
    Expired,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CallRecord {
    pub request: SignedCall,
    pub admitted_at_tick: u64,
    pub expires_at_tick: u64,
    pub state: CallState,
    pub reply: Option<SignedCallReply>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CallLedgerSnapshot {
    pub local_node: NodeKey,
    pub records: BTreeMap<[u8; 16], CallRecord>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LedgerError {
    CapacityFull,
    WrongCaller,
    InvalidCall,
    DuplicateCall,
    UnknownCall,
    Expired,
    AlreadyCompleted,
    InvalidReply,
    ConflictingReply,
    InvalidSnapshot,
}

impl From<ReplyValidationError> for LedgerError {
    fn from(_: ReplyValidationError) -> Self {
        Self::InvalidReply
    }
}

/// Small bounded ledger. Capacity is explicit and full ledgers fail closed.
#[derive(Debug, Clone)]
pub struct CallLedger {
    local_node: NodeKey,
    max_records: usize,
    records: BTreeMap<[u8; 16], CallRecord>,
}

impl CallLedger {
    pub fn new(local_node: NodeKey, max_records: usize) -> Self {
        Self {
            local_node,
            max_records,
            records: BTreeMap::new(),
        }
    }

    /// Restore host-persisted state and re-verify every signed request/reply.
    pub fn restore(
        snapshot: CallLedgerSnapshot,
        max_records: usize,
        now_tick: u64,
    ) -> Result<Self, LedgerError> {
        if snapshot.records.len() > max_records {
            return Err(LedgerError::InvalidSnapshot);
        }
        for (call_id, record) in &snapshot.records {
            if *call_id != record.request.envelope.call_id
                || record.request.envelope.from != snapshot.local_node
                || record.request.verify().is_err()
                || record.expires_at_tick <= record.admitted_at_tick
                || record.admitted_at_tick > now_tick
            {
                return Err(LedgerError::InvalidSnapshot);
            }
            match (record.state, record.reply.as_ref()) {
                (CallState::Pending, None) | (CallState::Expired, None) => {}
                (CallState::Completed, Some(reply)) => {
                    reply
                        .verify_for(&record.request, snapshot.local_node)
                        .map_err(|_| LedgerError::InvalidSnapshot)?;
                }
                _ => return Err(LedgerError::InvalidSnapshot),
            }
        }
        let mut ledger = Self {
            local_node: snapshot.local_node,
            max_records,
            records: snapshot.records,
        };
        ledger.expire(now_tick);
        Ok(ledger)
    }

    pub fn snapshot(&self) -> CallLedgerSnapshot {
        CallLedgerSnapshot {
            local_node: self.local_node,
            records: self.records.clone(),
        }
    }

    /// Record an outgoing signed call. Its lifetime starts at local admission,
    /// never by comparing clocks from remote machines.
    pub fn admit(&mut self, request: SignedCall, admitted_at_tick: u64) -> Result<(), LedgerError> {
        request.verify().map_err(|_| LedgerError::InvalidCall)?;
        if request.envelope.from != self.local_node {
            return Err(LedgerError::WrongCaller);
        }
        let call_id = request.envelope.call_id;
        if self.records.contains_key(&call_id) {
            return Err(LedgerError::DuplicateCall);
        }
        if self.records.len() >= self.max_records {
            return Err(LedgerError::CapacityFull);
        }
        let expires_at_tick =
            admitted_at_tick.saturating_add(u64::from(request.envelope.lifetime_ticks));
        if expires_at_tick <= admitted_at_tick {
            return Err(LedgerError::Expired);
        }
        self.records.insert(
            call_id,
            CallRecord {
                request,
                admitted_at_tick,
                expires_at_tick,
                state: CallState::Pending,
                reply: None,
            },
        );
        Ok(())
    }

    /// Accept a signed reply for the exact pending request. An identical
    /// duplicate is harmless; a different second reply is rejected.
    pub fn accept_reply(
        &mut self,
        reply: SignedCallReply,
        now_tick: u64,
    ) -> Result<(), LedgerError> {
        let call_id = reply.envelope.call_id;
        let record = self
            .records
            .get_mut(&call_id)
            .ok_or(LedgerError::UnknownCall)?;
        if now_tick >= record.expires_at_tick {
            record.state = CallState::Expired;
            return Err(LedgerError::Expired);
        }
        if record.state == CallState::Completed {
            let existing = record.reply.as_ref().ok_or(LedgerError::InvalidSnapshot)?;
            return if existing.fingerprint().ok() == reply.fingerprint().ok() {
                Ok(())
            } else {
                Err(LedgerError::ConflictingReply)
            };
        }
        if record.state == CallState::Expired {
            return Err(LedgerError::Expired);
        }
        reply.verify_for(&record.request, self.local_node)?;
        record.reply = Some(reply);
        record.state = CallState::Completed;
        Ok(())
    }

    /// Mark overdue pending calls expired. Completed records remain available
    /// for duplicate-reply recognition until the host prunes its snapshot.
    pub fn expire(&mut self, now_tick: u64) -> usize {
        let mut count = 0;
        for record in self.records.values_mut() {
            if record.state == CallState::Pending && now_tick >= record.expires_at_tick {
                record.state = CallState::Expired;
                count += 1;
            }
        }
        count
    }

    pub fn get(&self, call_id: [u8; 16]) -> Option<&CallRecord> {
        self.records.get(&call_id)
    }

    pub fn pending_count(&self) -> usize {
        self.records
            .values()
            .filter(|record| record.state == CallState::Pending)
            .count()
    }

    pub fn len(&self) -> usize {
        self.records.len()
    }

    pub fn is_empty(&self) -> bool {
        self.records.is_empty()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::authenticated_discovery::node_key_from_public_key;
    use crate::call_reply::{CallReplyEnvelope, SignedCallReply};
    use crate::reference_call::{CallEnvelope, ReferencePointer};
    use crate::time::LogicalTime;
    use ed25519_dalek::SigningKey;

    fn request(caller: &SigningKey, responder: NodeKey, call_id: u8, lifetime: u32) -> SignedCall {
        let from = node_key_from_public_key(&caller.verifying_key().to_bytes());
        SignedCall::sign(
            CallEnvelope {
                call_id: [call_id; 16],
                parent_call_id: None,
                from,
                to: responder,
                return_to: Some(ReferencePointer {
                    subject: from,
                    descriptor_sequence: 1,
                    descriptor_digest: [7; 32],
                    lease_ticks: 100,
                }),
                capability_id: 1,
                payload_digest: [8; 32],
                payload_bytes: 4,
                max_reply_bytes: 64,
                lifetime_ticks: lifetime,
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
                payload_bytes: 8,
                issued_at: LogicalTime(2),
            },
            responder,
        )
        .unwrap()
    }

    #[test]
    fn tracks_call_reply_and_identical_duplicate() {
        let caller = SigningKey::from_bytes(&[31; 32]);
        let responder = SigningKey::from_bytes(&[32; 32]);
        let local = node_key_from_public_key(&caller.verifying_key().to_bytes());
        let request = request(
            &caller,
            node_key_from_public_key(&responder.verifying_key().to_bytes()),
            3,
            20,
        );
        let reply = reply(&request, &responder);
        let mut ledger = CallLedger::new(local, 4);
        ledger.admit(request, 10).unwrap();
        ledger.accept_reply(reply.clone(), 11).unwrap();
        ledger.accept_reply(reply, 12).unwrap();
        assert_eq!(ledger.get([3; 16]).unwrap().state, CallState::Completed);
        assert_eq!(ledger.pending_count(), 0);
    }

    #[test]
    fn expires_pending_calls_using_receiver_local_ticks() {
        let caller = SigningKey::from_bytes(&[33; 32]);
        let responder = SigningKey::from_bytes(&[34; 32]);
        let local = node_key_from_public_key(&caller.verifying_key().to_bytes());
        let mut ledger = CallLedger::new(local, 2);
        ledger
            .admit(
                request(
                    &caller,
                    node_key_from_public_key(&responder.verifying_key().to_bytes()),
                    4,
                    5,
                ),
                10,
            )
            .unwrap();
        assert_eq!(ledger.expire(14), 0);
        assert_eq!(ledger.expire(15), 1);
        assert_eq!(ledger.get([4; 16]).unwrap().state, CallState::Expired);
    }

    #[test]
    fn snapshot_restore_preserves_completed_call_and_verifies_it() {
        let caller = SigningKey::from_bytes(&[35; 32]);
        let responder = SigningKey::from_bytes(&[36; 32]);
        let local = node_key_from_public_key(&caller.verifying_key().to_bytes());
        let request = request(
            &caller,
            node_key_from_public_key(&responder.verifying_key().to_bytes()),
            5,
            30,
        );
        let mut ledger = CallLedger::new(local, 2);
        ledger.admit(request.clone(), 10).unwrap();
        ledger
            .accept_reply(reply(&request, &responder), 12)
            .unwrap();
        let restored = CallLedger::restore(ledger.snapshot(), 2, 13).unwrap();
        assert_eq!(restored.get([5; 16]).unwrap().state, CallState::Completed);
    }

    #[test]
    fn capacity_and_duplicate_call_ids_fail_closed() {
        let caller = SigningKey::from_bytes(&[37; 32]);
        let responder = SigningKey::from_bytes(&[38; 32]);
        let local = node_key_from_public_key(&caller.verifying_key().to_bytes());
        let mut ledger = CallLedger::new(local, 1);
        let req = request(
            &caller,
            node_key_from_public_key(&responder.verifying_key().to_bytes()),
            6,
            10,
        );
        ledger.admit(req.clone(), 1).unwrap();
        assert_eq!(ledger.admit(req, 2), Err(LedgerError::DuplicateCall));
        assert_eq!(
            ledger.admit(
                request(
                    &caller,
                    node_key_from_public_key(&responder.verifying_key().to_bytes()),
                    7,
                    10
                ),
                2
            ),
            Err(LedgerError::CapacityFull)
        );
    }
}
