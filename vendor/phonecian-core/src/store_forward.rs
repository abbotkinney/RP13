//! Bounded store-and-forward admission queue for Oscar.
//!
//! This is transport- and storage-neutral queue state. It stores opaque work
//! metadata, not payload bytes, keys, URLs, or socket addresses. A host persists
//! snapshots atomically, encrypts sensitive payloads separately, and retries
//! delivery only through independently authorized route handles.
//!
//! Queue admission never grants access to a destination. Expired work is
//! discarded, and all limits are enforced locally before an item is accepted.

use std::collections::BTreeMap;

use crate::discovery::NodeKey;
use crate::resource::PriorityClass;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ForwardItem {
    pub item_id: [u8; 16],
    pub destination: NodeKey,
    pub created_at_tick: u64,
    pub expires_at_tick: u64,
    pub payload_bytes: u32,
    pub priority: PriorityClass,
    pub attempts: u16,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct QueueLimits {
    pub max_items: usize,
    pub max_total_bytes: u64,
    pub max_item_bytes: u32,
    /// Work waiting at least this long is promoted ahead of fresh priority work.
    pub starvation_ticks: u64,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ForwardQueueSnapshot {
    pub items: Vec<ForwardItem>,
    pub in_flight: Vec<ForwardItem>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum QueueError {
    InvalidLimits,
    InvalidItem,
    DuplicateItem,
    ItemTooLarge,
    ItemCapacityFull,
    ByteCapacityFull,
    InvalidSnapshot,
    UnknownInFlight,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ForwardQueue {
    limits: QueueLimits,
    items: Vec<ForwardItem>,
    in_flight: BTreeMap<[u8; 16], ForwardItem>,
    total_bytes: u64,
}

impl ForwardQueue {
    pub fn new(limits: QueueLimits) -> Result<Self, QueueError> {
        if limits.max_items == 0
            || limits.max_total_bytes == 0
            || limits.max_item_bytes == 0
            || limits.starvation_ticks == 0
            || u64::from(limits.max_item_bytes) > limits.max_total_bytes
        {
            return Err(QueueError::InvalidLimits);
        }
        Ok(Self {
            limits,
            items: Vec::new(),
            in_flight: BTreeMap::new(),
            total_bytes: 0,
        })
    }

    /// Restore a host-persisted snapshot, revalidating every item and aggregate limit.
    pub fn restore(
        snapshot: ForwardQueueSnapshot,
        limits: QueueLimits,
    ) -> Result<Self, QueueError> {
        let mut queue = Self::new(limits)?;
        if snapshot
            .items
            .len()
            .saturating_add(snapshot.in_flight.len())
            > limits.max_items
        {
            return Err(QueueError::InvalidSnapshot);
        }
        // In-flight work is restored as ready work: a crash may have occurred
        // before transmission or after transmission but before receipt.
        // Receiver-side deduplication by item_id makes retry safe.
        for item in snapshot.items.into_iter().chain(snapshot.in_flight) {
            queue.enqueue(item)?;
        }
        Ok(queue)
    }

    /// Add metadata for a payload already stored by the host.
    pub fn enqueue(&mut self, item: ForwardItem) -> Result<(), QueueError> {
        if item.item_id == [0; 16]
            || item.destination == NodeKey([0; 16])
            || item.payload_bytes == 0
            || item.created_at_tick >= item.expires_at_tick
        {
            return Err(QueueError::InvalidItem);
        }
        if self
            .items
            .iter()
            .any(|queued| queued.item_id == item.item_id)
            || self.in_flight.contains_key(&item.item_id)
        {
            return Err(QueueError::DuplicateItem);
        }
        if item.payload_bytes > self.limits.max_item_bytes {
            return Err(QueueError::ItemTooLarge);
        }
        if self.len() >= self.limits.max_items {
            return Err(QueueError::ItemCapacityFull);
        }
        let next_total = self
            .total_bytes
            .saturating_add(u64::from(item.payload_bytes));
        if next_total > self.limits.max_total_bytes {
            return Err(QueueError::ByteCapacityFull);
        }
        self.total_bytes = next_total;
        self.items.push(item);
        Ok(())
    }

    /// Complete delivery only after the host validates an authenticated receipt.
    pub fn acknowledge(&mut self, item_id: [u8; 16]) -> Result<ForwardItem, QueueError> {
        let item = self
            .in_flight
            .remove(&item_id)
            .ok_or(QueueError::UnknownInFlight)?;
        self.total_bytes = self
            .total_bytes
            .saturating_sub(u64::from(item.payload_bytes));
        Ok(item)
    }

    /// Requeue a failed or timed-out attempt. Route authorization must be repeated.
    pub fn retry(&mut self, item_id: [u8; 16]) -> Result<(), QueueError> {
        let item = self
            .in_flight
            .remove(&item_id)
            .ok_or(QueueError::UnknownInFlight)?;
        self.items.push(item);
        Ok(())
    }

    /// Remove expired work. The host should delete corresponding payload objects.
    pub fn expire(&mut self, now_tick: u64) -> Vec<ForwardItem> {
        let mut expired = Vec::new();
        let mut retained = Vec::with_capacity(self.items.len());
        for item in self.items.drain(..) {
            if now_tick >= item.expires_at_tick {
                self.total_bytes = self
                    .total_bytes
                    .saturating_sub(u64::from(item.payload_bytes));
                expired.push(item);
            } else {
                retained.push(item);
            }
        }
        self.items = retained;

        let expired_ids: Vec<[u8; 16]> = self
            .in_flight
            .iter()
            .filter(|(_, item)| now_tick >= item.expires_at_tick)
            .map(|(id, _)| *id)
            .collect();
        for id in expired_ids {
            if let Some(item) = self.in_flight.remove(&id) {
                self.total_bytes = self
                    .total_bytes
                    .saturating_sub(u64::from(item.payload_bytes));
                expired.push(item);
            }
        }
        expired
    }

    /// Select and remove the next item for an authorized delivery attempt.
    ///
    /// Once an item has waited for starvation_ticks, the oldest such item wins
    /// regardless of priority. Otherwise Reserved, AntiStarvationRequest,
    /// Normal, then Background priority is used, with FIFO tie-breaking.
    /// The caller must re-check destination authorization and route availability.
    pub fn take_next(&mut self, now_tick: u64) -> Option<ForwardItem> {
        self.expire(now_tick);
        if self.items.is_empty() {
            return None;
        }

        let starved = self
            .items
            .iter()
            .enumerate()
            .filter(|(_, item)| {
                now_tick.saturating_sub(item.created_at_tick) >= self.limits.starvation_ticks
            })
            .min_by_key(|(_, item)| item.created_at_tick)
            .map(|(index, _)| index);

        let index = starved.unwrap_or_else(|| {
            self.items
                .iter()
                .enumerate()
                .min_by_key(|(_, item)| (priority_rank(item.priority), item.created_at_tick))
                .map(|(index, _)| index)
                .unwrap_or(0)
        });

        let mut item = self.items.remove(index);
        item.attempts = item.attempts.saturating_add(1);
        self.in_flight.insert(item.item_id, item);
        Some(item)
    }

    pub fn snapshot(&self) -> ForwardQueueSnapshot {
        ForwardQueueSnapshot {
            items: self.items.clone(),
            in_flight: self.in_flight.values().copied().collect(),
        }
    }

    pub fn len(&self) -> usize {
        self.items.len() + self.in_flight.len()
    }

    pub fn queued_len(&self) -> usize {
        self.items.len()
    }

    pub fn in_flight_len(&self) -> usize {
        self.in_flight.len()
    }

    pub fn is_empty(&self) -> bool {
        self.items.is_empty() && self.in_flight.is_empty()
    }

    pub fn total_bytes(&self) -> u64 {
        self.total_bytes
    }

    pub fn limits(&self) -> QueueLimits {
        self.limits
    }
}

fn priority_rank(priority: PriorityClass) -> u8 {
    match priority {
        PriorityClass::Reserved => 0,
        PriorityClass::AntiStarvationRequest => 1,
        PriorityClass::Normal => 2,
        PriorityClass::Background => 3,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn limits() -> QueueLimits {
        QueueLimits {
            max_items: 4,
            max_total_bytes: 100,
            max_item_bytes: 60,
            starvation_ticks: 50,
        }
    }

    fn item(id: u8, priority: PriorityClass, created: u64, bytes: u32) -> ForwardItem {
        ForwardItem {
            item_id: [id; 16],
            destination: NodeKey([9; 16]),
            created_at_tick: created,
            expires_at_tick: created + 200,
            payload_bytes: bytes,
            priority,
            attempts: 0,
        }
    }

    #[test]
    fn enforces_item_and_byte_capacity_and_duplicate_ids() {
        let mut queue = ForwardQueue::new(limits()).unwrap();
        queue
            .enqueue(item(1, PriorityClass::Normal, 0, 60))
            .unwrap();
        assert_eq!(
            queue.enqueue(item(1, PriorityClass::Normal, 1, 1)),
            Err(QueueError::DuplicateItem)
        );
        assert_eq!(
            queue.enqueue(item(2, PriorityClass::Normal, 1, 50)),
            Err(QueueError::ByteCapacityFull)
        );
        assert_eq!(queue.total_bytes(), 60);
        assert_eq!(
            queue.enqueue(item(2, PriorityClass::Normal, 1, 61)),
            Err(QueueError::ItemTooLarge)
        );
    }

    #[test]
    fn priority_order_is_fifo_within_class() {
        let mut queue = ForwardQueue::new(limits()).unwrap();
        queue
            .enqueue(item(1, PriorityClass::Background, 1, 10))
            .unwrap();
        queue
            .enqueue(item(2, PriorityClass::Normal, 2, 10))
            .unwrap();
        queue
            .enqueue(item(3, PriorityClass::Reserved, 3, 10))
            .unwrap();
        assert_eq!(queue.take_next(4).unwrap().item_id, [3; 16]);
        assert_eq!(queue.take_next(4).unwrap().item_id, [2; 16]);
        assert_eq!(queue.take_next(4).unwrap().item_id, [1; 16]);
    }

    #[test]
    fn failed_attempt_can_be_retried_and_attempt_count_increments() {
        let mut queue = ForwardQueue::new(limits()).unwrap();
        queue
            .enqueue(item(1, PriorityClass::Normal, 1, 10))
            .unwrap();
        let first = queue.take_next(2).unwrap();
        assert_eq!(first.attempts, 1);
        queue.retry(first.item_id).unwrap();
        let second = queue.take_next(3).unwrap();
        assert_eq!(second.attempts, 2);
        assert_eq!(queue.in_flight_len(), 1);
    }

    #[test]
    fn interrupted_in_flight_work_is_recovered_after_restore() {
        let mut queue = ForwardQueue::new(limits()).unwrap();
        queue
            .enqueue(item(1, PriorityClass::Normal, 1, 10))
            .unwrap();
        let dispatched = queue.take_next(2).unwrap();
        let mut restored = ForwardQueue::restore(queue.snapshot(), limits()).unwrap();
        assert_eq!(restored.queued_len(), 1);
        assert_eq!(restored.in_flight_len(), 0);
        let recovered = restored.take_next(3).unwrap();
        assert_eq!(recovered.item_id, dispatched.item_id);
        assert_eq!(recovered.attempts, 2);
    }

    #[test]
    fn acknowledge_releases_capacity_only_after_receipt() {
        let mut queue = ForwardQueue::new(limits()).unwrap();
        queue
            .enqueue(item(1, PriorityClass::Normal, 1, 10))
            .unwrap();
        let dispatched = queue.take_next(2).unwrap();
        assert_eq!(queue.total_bytes(), 10);
        queue.acknowledge(dispatched.item_id).unwrap();
        assert_eq!(queue.total_bytes(), 0);
        assert_eq!(
            queue.acknowledge(dispatched.item_id),
            Err(QueueError::UnknownInFlight)
        );
    }

    #[test]
    fn old_background_work_cannot_starve() {
        let mut queue = ForwardQueue::new(limits()).unwrap();
        queue
            .enqueue(item(1, PriorityClass::Background, 0, 10))
            .unwrap();
        queue
            .enqueue(item(2, PriorityClass::Reserved, 49, 10))
            .unwrap();
        assert_eq!(queue.take_next(50).unwrap().item_id, [1; 16]);
    }

    #[test]
    fn expiry_releases_capacity_and_returns_payload_cleanup_metadata() {
        let mut queue = ForwardQueue::new(limits()).unwrap();
        queue
            .enqueue(item(1, PriorityClass::Normal, 0, 30))
            .unwrap();
        let expired = queue.expire(200);
        assert_eq!(expired.len(), 1);
        assert_eq!(expired[0].item_id, [1; 16]);
        assert_eq!(queue.total_bytes(), 0);
    }

    #[test]
    fn snapshot_restore_revalidates_and_preserves_order() {
        let mut queue = ForwardQueue::new(limits()).unwrap();
        queue
            .enqueue(item(1, PriorityClass::Normal, 1, 10))
            .unwrap();
        queue
            .enqueue(item(2, PriorityClass::Background, 2, 20))
            .unwrap();
        let mut restored = ForwardQueue::restore(queue.snapshot(), limits()).unwrap();
        assert_eq!(restored.len(), 2);
        assert_eq!(restored.total_bytes(), 30);
        assert_eq!(restored.take_next(3).unwrap().item_id, [1; 16]);
    }

    #[test]
    fn rejects_invalid_limits_and_items() {
        assert_eq!(
            ForwardQueue::new(QueueLimits {
                max_items: 0,
                ..limits()
            })
            .err(),
            Some(QueueError::InvalidLimits)
        );
        let mut queue = ForwardQueue::new(limits()).unwrap();
        assert_eq!(
            queue.enqueue(item(0, PriorityClass::Normal, 2, 1)),
            Err(QueueError::InvalidItem)
        );
        assert_eq!(
            queue.enqueue(item(1, PriorityClass::Normal, 2, 0)),
            Err(QueueError::InvalidItem)
        );
    }
}
