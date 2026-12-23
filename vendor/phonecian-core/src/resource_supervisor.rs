//! Oscar's bounded resource supervisor.
//!
//! Oscar is the sole allocator in this policy layer: workers submit bounded
//! requests; Oscar checks identity, permissions, worker caps, live capacity,
//! energy reserve and lease duration before issuing a grant. A grant is a
//! time-bounded capability, not a credential for arbitrary host resources.
//! Hosts must enforce the returned limits at the process/container boundary.
//!
//! This module is deterministic policy logic. It does not discover hardware,
//! meter real energy, spawn processes, or persist state; those are host adapters.

use std::collections::BTreeMap;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub struct Capacity {
    pub cpu_millis: u32,
    pub memory_bytes: u64,
    pub storage_bytes: u64,
    pub energy_units: u32,
}

impl Capacity {
    fn fits(self, need: Self) -> bool {
        need.cpu_millis <= self.cpu_millis
            && need.memory_bytes <= self.memory_bytes
            && need.storage_bytes <= self.storage_bytes
            && need.energy_units <= self.energy_units
    }

    fn checked_add(self, other: Self) -> Option<Self> {
        Some(Self {
            cpu_millis: self.cpu_millis.checked_add(other.cpu_millis)?,
            memory_bytes: self.memory_bytes.checked_add(other.memory_bytes)?,
            storage_bytes: self.storage_bytes.checked_add(other.storage_bytes)?,
            energy_units: self.energy_units.checked_add(other.energy_units)?,
        })
    }

    fn checked_sub(self, other: Self) -> Option<Self> {
        Some(Self {
            cpu_millis: self.cpu_millis.checked_sub(other.cpu_millis)?,
            memory_bytes: self.memory_bytes.checked_sub(other.memory_bytes)?,
            storage_bytes: self.storage_bytes.checked_sub(other.storage_bytes)?,
            energy_units: self.energy_units.checked_sub(other.energy_units)?,
        })
    }
}

/// Permission bits are application-defined. Unknown bits are denied.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct PermissionSet(pub u64);

impl PermissionSet {
    pub const NONE: Self = Self(0);
    pub fn contains(self, required: Self) -> bool {
        self.0 & required.0 == required.0
    }
    pub fn is_subset_of(self, allowed: Self) -> bool {
        self.0 & !allowed.0 == 0
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct SupervisorPolicy {
    pub max_workers: u16,
    pub max_lease_ticks: u64,
    pub allowed_permissions: PermissionSet,
    /// Energy kept unavailable for ordinary work.
    pub energy_reserve: u32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct WorkRequest {
    pub work_id: [u8; 16],
    pub worker_id: [u8; 16],
    pub requested: Capacity,
    pub permissions: PermissionSet,
    pub priority: u8,
    pub submitted_at_tick: u64,
    pub lease_ticks: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct WorkGrant {
    pub work_id: [u8; 16],
    pub worker_id: [u8; 16],
    pub allocation: Capacity,
    pub permissions: PermissionSet,
    pub expires_at_tick: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SupervisorError {
    InvalidPolicy,
    InvalidRequest,
    DuplicateWork,
    WorkerLimitReached,
    PermissionDenied,
    LeaseTooLong,
    InsufficientCapacity,
    UnknownWork,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ResourceSupervisor {
    policy: SupervisorPolicy,
    total: Capacity,
    allocated: Capacity,
    grants: BTreeMap<[u8; 16], WorkGrant>,
}

impl ResourceSupervisor {
    pub fn new(total: Capacity, policy: SupervisorPolicy) -> Result<Self, SupervisorError> {
        if policy.max_workers == 0
            || policy.max_lease_ticks == 0
            || policy.energy_reserve > total.energy_units
        {
            return Err(SupervisorError::InvalidPolicy);
        }
        Ok(Self {
            policy,
            total,
            allocated: Capacity::default(),
            grants: BTreeMap::new(),
        })
    }

    /// Accept additional measured/authorized energy supply. The caller is
    /// responsible for sourcing this value from a trusted power/energy adapter.
    pub fn add_energy(&mut self, units: u32) -> Result<(), SupervisorError> {
        self.total.energy_units = self
            .total
            .energy_units
            .checked_add(units)
            .ok_or(SupervisorError::InvalidRequest)?;
        Ok(())
    }

    /// Issue one bounded lease. No worker is started by this function.
    pub fn request(
        &mut self,
        request: WorkRequest,
        now_tick: u64,
    ) -> Result<WorkGrant, SupervisorError> {
        if request.work_id == [0; 16]
            || request.worker_id == [0; 16]
            || request.requested == Capacity::default()
            || request.submitted_at_tick > now_tick
            || request.lease_ticks == 0
        {
            return Err(SupervisorError::InvalidRequest);
        }
        if self.grants.contains_key(&request.work_id) {
            return Err(SupervisorError::DuplicateWork);
        }
        if self.grants.len() >= usize::from(self.policy.max_workers) {
            return Err(SupervisorError::WorkerLimitReached);
        }
        if !request
            .permissions
            .is_subset_of(self.policy.allowed_permissions)
        {
            return Err(SupervisorError::PermissionDenied);
        }
        if request.lease_ticks > self.policy.max_lease_ticks {
            return Err(SupervisorError::LeaseTooLong);
        }

        let available = self
            .total
            .checked_sub(self.allocated)
            .ok_or(SupervisorError::InsufficientCapacity)?;
        let energy_available = available
            .energy_units
            .saturating_sub(self.policy.energy_reserve);
        let mut need = request.requested;
        need.energy_units = need.energy_units.max(1);
        if need.energy_units > energy_available || !available.fits(need) {
            return Err(SupervisorError::InsufficientCapacity);
        }
        self.allocated = self
            .allocated
            .checked_add(need)
            .ok_or(SupervisorError::InsufficientCapacity)?;

        let grant = WorkGrant {
            work_id: request.work_id,
            worker_id: request.worker_id,
            allocation: need,
            permissions: request.permissions,
            expires_at_tick: now_tick.saturating_add(request.lease_ticks),
        };
        self.grants.insert(grant.work_id, grant);
        Ok(grant)
    }

    /// Reclaim a completed or expired lease. Expiry must be driven by a
    /// trusted monotonic clock supplied by the host.
    pub fn release(&mut self, work_id: [u8; 16]) -> Result<WorkGrant, SupervisorError> {
        let grant = self
            .grants
            .remove(&work_id)
            .ok_or(SupervisorError::UnknownWork)?;
        self.allocated = self
            .allocated
            .checked_sub(grant.allocation)
            .ok_or(SupervisorError::InsufficientCapacity)?;
        Ok(grant)
    }

    pub fn expire(&mut self, now_tick: u64) -> Vec<WorkGrant> {
        let expired: Vec<[u8; 16]> = self
            .grants
            .values()
            .filter(|grant| now_tick >= grant.expires_at_tick)
            .map(|grant| grant.work_id)
            .collect();
        expired
            .into_iter()
            .filter_map(|id| self.release(id).ok())
            .collect()
    }

    pub fn available(&self) -> Capacity {
        self.total.checked_sub(self.allocated).unwrap_or_default()
    }

    pub fn allocated(&self) -> Capacity {
        self.allocated
    }
    pub fn active_workers(&self) -> usize {
        self.grants.len()
    }
    pub fn grant(&self, work_id: [u8; 16]) -> Option<WorkGrant> {
        self.grants.get(&work_id).copied()
    }

    /// Export a deterministic state tuple for the durable host adapter.
    pub(crate) fn durable_parts(&self) -> (Capacity, SupervisorPolicy, Vec<WorkGrant>) {
        (
            self.total,
            self.policy,
            self.grants.values().copied().collect(),
        )
    }

    /// Restore persisted state only after validating every grant and recomputing
    /// the allocation total. Persisted grants remain leases; the host must
    /// reconcile them against actual worker processes before resuming dispatch.
    pub(crate) fn from_durable_parts(
        total: Capacity,
        policy: SupervisorPolicy,
        grants: Vec<WorkGrant>,
    ) -> Result<Self, SupervisorError> {
        if policy.max_workers == 0
            || policy.max_lease_ticks == 0
            || policy.energy_reserve > total.energy_units
            || grants.len() > usize::from(policy.max_workers)
        {
            return Err(SupervisorError::InvalidPolicy);
        }
        let mut indexed = BTreeMap::new();
        let mut allocated = Capacity::default();
        for grant in grants {
            if grant.work_id == [0; 16]
                || grant.worker_id == [0; 16]
                || grant.allocation == Capacity::default()
                || !grant.permissions.is_subset_of(policy.allowed_permissions)
                || indexed.contains_key(&grant.work_id)
            {
                return Err(SupervisorError::InvalidRequest);
            }
            allocated = allocated
                .checked_add(grant.allocation)
                .ok_or(SupervisorError::InsufficientCapacity)?;
            indexed.insert(grant.work_id, grant);
        }
        if !total.fits(allocated)
            || allocated.energy_units > total.energy_units.saturating_sub(policy.energy_reserve)
        {
            return Err(SupervisorError::InsufficientCapacity);
        }
        Ok(Self {
            policy,
            total,
            allocated,
            grants: indexed,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn supervisor() -> ResourceSupervisor {
        ResourceSupervisor::new(
            Capacity {
                cpu_millis: 2000,
                memory_bytes: 1024,
                storage_bytes: 2048,
                energy_units: 100,
            },
            SupervisorPolicy {
                max_workers: 2,
                max_lease_ticks: 50,
                allowed_permissions: PermissionSet(0b0011),
                energy_reserve: 20,
            },
        )
        .unwrap()
    }

    fn request(id: u8) -> WorkRequest {
        WorkRequest {
            work_id: [id; 16],
            worker_id: [9; 16],
            requested: Capacity {
                cpu_millis: 500,
                memory_bytes: 128,
                storage_bytes: 256,
                energy_units: 10,
            },
            permissions: PermissionSet(0b0001),
            priority: 1,
            submitted_at_tick: 1,
            lease_ticks: 10,
        }
    }

    #[test]
    fn allocates_within_capacity_and_reclaims_on_release() {
        let mut s = supervisor();
        let grant = s.request(request(1), 2).unwrap();
        assert_eq!(grant.expires_at_tick, 12);
        assert_eq!(s.active_workers(), 1);
        s.release([1; 16]).unwrap();
        assert_eq!(s.allocated(), Capacity::default());
    }

    #[test]
    fn enforces_hard_worker_cap() {
        let mut s = supervisor();
        s.request(request(1), 2).unwrap();
        s.request(request(2), 2).unwrap();
        assert_eq!(
            s.request(request(3), 2),
            Err(SupervisorError::WorkerLimitReached)
        );
    }

    #[test]
    fn denies_ungranted_permissions_and_long_leases() {
        let mut s = supervisor();
        let mut r = request(1);
        r.permissions = PermissionSet(0b0100);
        assert_eq!(s.request(r, 2), Err(SupervisorError::PermissionDenied));
        let mut r = request(2);
        r.lease_ticks = 51;
        assert_eq!(s.request(r, 2), Err(SupervisorError::LeaseTooLong));
    }

    #[test]
    fn protects_energy_reserve() {
        let mut s = supervisor();
        let mut r = request(1);
        r.requested.energy_units = 81;
        assert_eq!(s.request(r, 2), Err(SupervisorError::InsufficientCapacity));
    }

    #[test]
    fn expired_work_is_reclaimed() {
        let mut s = supervisor();
        s.request(request(1), 2).unwrap();
        let expired = s.expire(12);
        assert_eq!(expired.len(), 1);
        assert_eq!(s.active_workers(), 0);
        assert_eq!(s.allocated(), Capacity::default());
    }

    #[test]
    fn energy_supply_can_be_added_without_exceeding_integer_bounds() {
        let mut s = supervisor();
        s.add_energy(25).unwrap();
        assert_eq!(s.available().energy_units, 125);
    }
}
