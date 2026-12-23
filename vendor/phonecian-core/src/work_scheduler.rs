//! Deterministic, bounded ready queue for Oscar.
//!
//! Queue ordering is priority with wait-time aging, then earliest deadline,
//! submission time and stable work ID. The queue never grants resources: every
//! candidate must still pass ResourceSupervisor::request before execution.

use std::collections::BTreeMap;

use crate::resource_supervisor::WorkRequest;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct QueuedWork {
    pub request: WorkRequest,
    pub deadline_tick: Option<u64>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum QueueError {
    InvalidLimit,
    InvalidWorkId,
    DuplicateWork,
    QueueFull,
    InvalidAgingInterval,
    UnknownWork,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ReadyQueue {
    max_pending: usize,
    pending: BTreeMap<[u8; 16], QueuedWork>,
}

impl ReadyQueue {
    pub fn new(max_pending: usize) -> Result<Self, QueueError> {
        if max_pending == 0 {
            return Err(QueueError::InvalidLimit);
        }
        Ok(Self {
            max_pending,
            pending: BTreeMap::new(),
        })
    }

    pub fn enqueue(&mut self, work: QueuedWork) -> Result<(), QueueError> {
        if work.request.work_id == [0; 16] {
            return Err(QueueError::InvalidWorkId);
        }
        if self.pending.contains_key(&work.request.work_id) {
            return Err(QueueError::DuplicateWork);
        }
        if self.pending.len() >= self.max_pending {
            return Err(QueueError::QueueFull);
        }
        self.pending.insert(work.request.work_id, work);
        Ok(())
    }

    /// Remove jobs whose deadline has arrived and return them to the caller
    /// for an explicit expiry receipt or retry decision.
    pub fn expire(&mut self, now_tick: u64) -> Vec<QueuedWork> {
        let expired_ids: Vec<[u8; 16]> = self
            .pending
            .values()
            .filter(|work| {
                work.deadline_tick
                    .is_some_and(|deadline| now_tick >= deadline)
            })
            .map(|work| work.request.work_id)
            .collect();
        expired_ids
            .into_iter()
            .filter_map(|id| self.pending.remove(&id))
            .collect()
    }

    /// Return and remove the highest-ranked live candidate. Expired entries
    /// are skipped but not silently discarded; call expire() to collect them.
    /// The caller must obtain a supervisor grant before launching the request.
    pub fn take_next(
        &mut self,
        now_tick: u64,
        aging_interval: u64,
    ) -> Result<Option<QueuedWork>, QueueError> {
        if aging_interval == 0 {
            return Err(QueueError::InvalidAgingInterval);
        }
        let best_id = self
            .pending
            .values()
            .filter(|work| {
                work.deadline_tick
                    .map_or(true, |deadline| now_tick < deadline)
            })
            .max_by(|a, b| compare_rank(a, b, now_tick, aging_interval))
            .map(|work| work.request.work_id);
        Ok(best_id.and_then(|id| self.pending.remove(&id)))
    }

    pub fn remove(&mut self, work_id: [u8; 16]) -> Result<QueuedWork, QueueError> {
        self.pending.remove(&work_id).ok_or(QueueError::UnknownWork)
    }

    pub fn len(&self) -> usize {
        self.pending.len()
    }
    pub fn is_empty(&self) -> bool {
        self.pending.is_empty()
    }
    pub fn max_pending(&self) -> usize {
        self.max_pending
    }
    pub fn contains(&self, work_id: [u8; 16]) -> bool {
        self.pending.contains_key(&work_id)
    }

    pub(crate) fn durable_parts(&self) -> (usize, Vec<QueuedWork>) {
        (self.max_pending, self.pending.values().copied().collect())
    }

    pub(crate) fn from_durable_parts(
        max_pending: usize,
        entries: Vec<QueuedWork>,
    ) -> Result<Self, QueueError> {
        let mut queue = Self::new(max_pending)?;
        for entry in entries {
            queue.enqueue(entry)?;
        }
        Ok(queue)
    }
}

fn compare_rank(a: &QueuedWork, b: &QueuedWork, now: u64, aging: u64) -> std::cmp::Ordering {
    let effective = |work: &QueuedWork| {
        let waited = now.saturating_sub(work.request.submitted_at_tick);
        let boost = (waited / aging).min(u64::from(u8::MAX)) as u8;
        work.request.priority.saturating_add(boost)
    };
    effective(a)
        .cmp(&effective(b))
        .then_with(|| {
            b.deadline_tick
                .unwrap_or(u64::MAX)
                .cmp(&a.deadline_tick.unwrap_or(u64::MAX))
        })
        .then_with(|| {
            b.request
                .submitted_at_tick
                .cmp(&a.request.submitted_at_tick)
        })
        .then_with(|| b.request.work_id.cmp(&a.request.work_id))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::resource_supervisor::{Capacity, PermissionSet};

    fn work(id: u8, priority: u8, submitted: u64, deadline: Option<u64>) -> QueuedWork {
        QueuedWork {
            request: WorkRequest {
                work_id: [id; 16],
                worker_id: [9; 16],
                requested: Capacity {
                    cpu_millis: 1,
                    memory_bytes: 1,
                    storage_bytes: 1,
                    energy_units: 1,
                },
                permissions: PermissionSet::NONE,
                priority,
                submitted_at_tick: submitted,
                lease_ticks: 1,
            },
            deadline_tick: deadline,
        }
    }

    #[test]
    fn higher_priority_runs_first() {
        let mut q = ReadyQueue::new(4).unwrap();
        q.enqueue(work(1, 2, 0, None)).unwrap();
        q.enqueue(work(2, 8, 0, None)).unwrap();
        assert_eq!(q.take_next(0, 5).unwrap().unwrap().request.work_id, [2; 16]);
    }

    #[test]
    fn waiting_time_raises_low_priority_work() {
        let mut q = ReadyQueue::new(4).unwrap();
        q.enqueue(work(1, 1, 0, None)).unwrap();
        q.enqueue(work(2, 8, 40, None)).unwrap();
        assert_eq!(
            q.take_next(40, 5).unwrap().unwrap().request.work_id,
            [1; 16]
        );
    }

    #[test]
    fn earliest_deadline_breaks_priority_ties() {
        let mut q = ReadyQueue::new(4).unwrap();
        q.enqueue(work(1, 5, 0, Some(50))).unwrap();
        q.enqueue(work(2, 5, 0, Some(30))).unwrap();
        assert_eq!(q.take_next(0, 5).unwrap().unwrap().request.work_id, [2; 16]);
    }

    #[test]
    fn expired_jobs_are_reported_not_silently_dropped() {
        let mut q = ReadyQueue::new(4).unwrap();
        q.enqueue(work(1, 255, 0, Some(10))).unwrap();
        assert_eq!(q.take_next(10, 5).unwrap(), None);
        assert!(q.contains([1; 16]));
        assert_eq!(q.expire(10).len(), 1);
        assert!(q.is_empty());
    }

    #[test]
    fn queue_enforces_hard_pending_cap() {
        let mut q = ReadyQueue::new(1).unwrap();
        q.enqueue(work(1, 1, 0, None)).unwrap();
        assert_eq!(q.enqueue(work(2, 2, 0, None)), Err(QueueError::QueueFull));
        assert_eq!(q.max_pending(), 1);
    }

    #[test]
    fn duplicate_ids_zero_limit_and_zero_aging_are_rejected() {
        assert_eq!(ReadyQueue::new(0), Err(QueueError::InvalidLimit));
        let mut q = ReadyQueue::new(2).unwrap();
        q.enqueue(work(1, 1, 0, None)).unwrap();
        assert_eq!(
            q.enqueue(work(1, 2, 0, None)),
            Err(QueueError::DuplicateWork)
        );
        assert_eq!(q.take_next(0, 0), Err(QueueError::InvalidAgingInterval));
    }
}
