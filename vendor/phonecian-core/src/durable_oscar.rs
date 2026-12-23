//! Durable single-writer state for Oscar's supervisor and ready queue.
//!
//! Snapshots use a bounded, versioned binary format and SHA-256 corruption
//! checksum. Writes are staged and atomically replaced before in-memory state
//! changes. The checksum is not authentication: protect this file with trusted
//! filesystem permissions and encrypted backups where appropriate.
//!
//! On restart, persisted grants are restored as accounting leases. A host MUST
//! reconcile them against actual worker processes before dispatching new work;
//! this module does not launch, stop, or sandbox processes.

use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

use sha2::{Digest, Sha256};

use crate::resource_supervisor::{
    Capacity, ResourceSupervisor, SupervisorError, SupervisorPolicy, WorkGrant,
};
use crate::work_scheduler::{QueueError, QueuedWork, ReadyQueue};

const MAGIC: &[u8; 8] = b"PHNOSC01";
const CHECKSUM_LEN: usize = 32;
const MAX_QUEUE_ENTRIES: usize = 100_000;
const MAX_SNAPSHOT_BYTES: usize = 32 * 1024 * 1024;
const CAPACITY_LEN: usize = 24;
const GRANT_LEN: usize = 16 + 16 + CAPACITY_LEN + 8 + 8;
const QUEUED_WORK_BASE_LEN: usize = 16 + 16 + CAPACITY_LEN + 8 + 1 + 8 + 8 + 1;

#[derive(Debug)]
pub enum DurableOscarError {
    Io(std::io::Error),
    Corrupt,
    Supervisor(SupervisorError),
    Queue(QueueError),
}

impl From<std::io::Error> for DurableOscarError {
    fn from(value: std::io::Error) -> Self {
        Self::Io(value)
    }
}
impl From<SupervisorError> for DurableOscarError {
    fn from(value: SupervisorError) -> Self {
        Self::Supervisor(value)
    }
}
impl From<QueueError> for DurableOscarError {
    fn from(value: QueueError) -> Self {
        Self::Queue(value)
    }
}

impl std::fmt::Display for DurableOscarError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Io(error) => write!(f, "Oscar state I/O error: {error}"),
            Self::Corrupt => write!(f, "Oscar state is corrupt or unsupported"),
            Self::Supervisor(error) => write!(f, "Oscar supervisor rejected state: {error:?}"),
            Self::Queue(error) => write!(f, "Oscar queue rejected state: {error:?}"),
        }
    }
}
impl std::error::Error for DurableOscarError {}

/// Single-process, single-writer durable owner for Oscar's scheduler state.
pub struct DurableOscarState {
    path: PathBuf,
    supervisor: ResourceSupervisor,
    queue: ReadyQueue,
}

impl DurableOscarState {
    /// Open existing state, or persist the supplied initial supervisor and queue.
    /// Existing snapshots are strictly decoded and validated; corruption fails closed.
    pub fn open(
        path: impl AsRef<Path>,
        initial_supervisor: ResourceSupervisor,
        initial_queue: ReadyQueue,
    ) -> Result<Self, DurableOscarError> {
        let path = path.as_ref().to_path_buf();
        let (supervisor, queue) = if path.exists() {
            read_snapshot(&path)?
        } else {
            if initial_queue.max_pending() > MAX_QUEUE_ENTRIES {
                return Err(DurableOscarError::Corrupt);
            }
            (initial_supervisor, initial_queue)
        };
        let state = Self {
            path,
            supervisor,
            queue,
        };
        if !state.path.exists() {
            state.persist()?;
        }
        Ok(state)
    }

    pub fn enqueue(&mut self, work: QueuedWork) -> Result<(), DurableOscarError> {
        let mut staged = self.queue.clone();
        staged.enqueue(work)?;
        write_snapshot(&self.path, &self.supervisor, &staged)?;
        self.queue = staged;
        Ok(())
    }

    /// Expired queue entries are returned so the caller can issue explicit
    /// expiry receipts or retry decisions. They are never silently discarded.
    pub fn expire_queued(&mut self, now_tick: u64) -> Result<Vec<QueuedWork>, DurableOscarError> {
        let mut staged = self.queue.clone();
        let expired = staged.expire(now_tick);
        if !expired.is_empty() {
            write_snapshot(&self.path, &self.supervisor, &staged)?;
            self.queue = staged;
        }
        Ok(expired)
    }

    /// Select one ready job and atomically persist its grant before returning it
    /// to the host. If admission fails, the job is put back and no state changes.
    pub fn dispatch_next(
        &mut self,
        now_tick: u64,
        aging_interval: u64,
    ) -> Result<Option<WorkGrant>, DurableOscarError> {
        let mut staged_queue = self.queue.clone();
        let mut staged_supervisor = self.supervisor.clone();
        let Some(candidate) = staged_queue.take_next(now_tick, aging_interval)? else {
            return Ok(None);
        };
        let grant = match staged_supervisor.request(candidate.request, now_tick) {
            Ok(grant) => grant,
            Err(error) => {
                staged_queue.enqueue(candidate)?;
                return Err(DurableOscarError::Supervisor(error));
            }
        };
        write_snapshot(&self.path, &staged_supervisor, &staged_queue)?;
        self.supervisor = staged_supervisor;
        self.queue = staged_queue;
        Ok(Some(grant))
    }

    pub fn release(&mut self, work_id: [u8; 16]) -> Result<WorkGrant, DurableOscarError> {
        let mut staged = self.supervisor.clone();
        let grant = staged.release(work_id)?;
        write_snapshot(&self.path, &staged, &self.queue)?;
        self.supervisor = staged;
        Ok(grant)
    }

    pub fn expire_leases(&mut self, now_tick: u64) -> Result<Vec<WorkGrant>, DurableOscarError> {
        let mut staged = self.supervisor.clone();
        let expired = staged.expire(now_tick);
        if !expired.is_empty() {
            write_snapshot(&self.path, &staged, &self.queue)?;
            self.supervisor = staged;
        }
        Ok(expired)
    }

    pub fn supervisor(&self) -> &ResourceSupervisor {
        &self.supervisor
    }
    pub fn queue(&self) -> &ReadyQueue {
        &self.queue
    }

    fn persist(&self) -> Result<(), DurableOscarError> {
        write_snapshot(&self.path, &self.supervisor, &self.queue)
    }
}

fn encode_capacity(out: &mut Vec<u8>, value: Capacity) {
    out.extend_from_slice(&value.cpu_millis.to_le_bytes());
    out.extend_from_slice(&value.memory_bytes.to_le_bytes());
    out.extend_from_slice(&value.storage_bytes.to_le_bytes());
    out.extend_from_slice(&value.energy_units.to_le_bytes());
}

fn encode_snapshot(supervisor: &ResourceSupervisor, queue: &ReadyQueue) -> Vec<u8> {
    let (total, policy, grants) = supervisor.durable_parts();
    let (max_pending, entries) = queue.durable_parts();
    let mut out = Vec::new();
    out.extend_from_slice(MAGIC);
    encode_capacity(&mut out, total);
    out.extend_from_slice(&policy.max_workers.to_le_bytes());
    out.extend_from_slice(&policy.max_lease_ticks.to_le_bytes());
    out.extend_from_slice(&policy.allowed_permissions.0.to_le_bytes());
    out.extend_from_slice(&policy.energy_reserve.to_le_bytes());
    out.extend_from_slice(&(grants.len() as u32).to_le_bytes());
    for grant in grants {
        out.extend_from_slice(&grant.work_id);
        out.extend_from_slice(&grant.worker_id);
        encode_capacity(&mut out, grant.allocation);
        out.extend_from_slice(&grant.permissions.0.to_le_bytes());
        out.extend_from_slice(&grant.expires_at_tick.to_le_bytes());
    }
    out.extend_from_slice(&(max_pending as u32).to_le_bytes());
    out.extend_from_slice(&(entries.len() as u32).to_le_bytes());
    for entry in entries {
        let request = entry.request;
        out.extend_from_slice(&request.work_id);
        out.extend_from_slice(&request.worker_id);
        encode_capacity(&mut out, request.requested);
        out.extend_from_slice(&request.permissions.0.to_le_bytes());
        out.push(request.priority);
        out.extend_from_slice(&request.submitted_at_tick.to_le_bytes());
        out.extend_from_slice(&request.lease_ticks.to_le_bytes());
        match entry.deadline_tick {
            Some(deadline) => {
                out.push(1);
                out.extend_from_slice(&deadline.to_le_bytes());
            }
            None => out.push(0),
        }
    }
    let checksum = Sha256::digest(&out);
    out.extend_from_slice(&checksum);
    out
}

fn read_snapshot(path: &Path) -> Result<(ResourceSupervisor, ReadyQueue), DurableOscarError> {
    let metadata = fs::metadata(path)?;
    if metadata.len() as usize > MAX_SNAPSHOT_BYTES {
        return Err(DurableOscarError::Corrupt);
    }
    let mut bytes = Vec::new();
    File::open(path)?.read_to_end(&mut bytes)?;
    if bytes.len() < 8 + CAPACITY_LEN + 2 + 8 + 8 + 4 + 4 + 4 + 4 + CHECKSUM_LEN
        || &bytes[..8] != MAGIC
    {
        return Err(DurableOscarError::Corrupt);
    }
    let payload_end = bytes.len() - CHECKSUM_LEN;
    let digest = Sha256::digest(&bytes[..payload_end]);
    if digest.as_slice() != &bytes[payload_end..] {
        return Err(DurableOscarError::Corrupt);
    }
    let mut cursor = Cursor {
        bytes: &bytes[..payload_end],
        offset: 8,
    };
    let total = cursor.capacity()?;
    let policy = SupervisorPolicy {
        max_workers: cursor.u16()?,
        max_lease_ticks: cursor.u64()?,
        allowed_permissions: crate::resource_supervisor::PermissionSet(cursor.u64()?),
        energy_reserve: cursor.u32()?,
    };
    let grant_count = cursor.u32()? as usize;
    if grant_count > usize::from(policy.max_workers) {
        return Err(DurableOscarError::Corrupt);
    }
    if grant_count.saturating_mul(GRANT_LEN) > payload_end {
        return Err(DurableOscarError::Corrupt);
    }
    let mut grants = Vec::with_capacity(grant_count);
    for _ in 0..grant_count {
        grants.push(WorkGrant {
            work_id: cursor.array::<16>()?,
            worker_id: cursor.array::<16>()?,
            allocation: cursor.capacity()?,
            permissions: crate::resource_supervisor::PermissionSet(cursor.u64()?),
            expires_at_tick: cursor.u64()?,
        });
    }
    let max_pending = cursor.u32()? as usize;
    let entry_count = cursor.u32()? as usize;
    if max_pending == 0
        || max_pending > MAX_QUEUE_ENTRIES
        || entry_count > max_pending
        || entry_count > MAX_QUEUE_ENTRIES
        || entry_count.saturating_mul(QUEUED_WORK_BASE_LEN) > payload_end
    {
        return Err(DurableOscarError::Corrupt);
    }
    let mut entries = Vec::with_capacity(entry_count);
    for _ in 0..entry_count {
        let work_id = cursor.array::<16>()?;
        let worker_id = cursor.array::<16>()?;
        let requested = cursor.capacity()?;
        let permissions = crate::resource_supervisor::PermissionSet(cursor.u64()?);
        let priority = cursor.byte()?;
        let submitted_at_tick = cursor.u64()?;
        let lease_ticks = cursor.u64()?;
        let deadline_tick = match cursor.byte()? {
            0 => None,
            1 => Some(cursor.u64()?),
            _ => return Err(DurableOscarError::Corrupt),
        };
        entries.push(QueuedWork {
            request: crate::resource_supervisor::WorkRequest {
                work_id,
                worker_id,
                requested,
                permissions,
                priority,
                submitted_at_tick,
                lease_ticks,
            },
            deadline_tick,
        });
    }
    if cursor.offset != payload_end {
        return Err(DurableOscarError::Corrupt);
    }
    let supervisor = ResourceSupervisor::from_durable_parts(total, policy, grants)?;
    let queue = ReadyQueue::from_durable_parts(max_pending, entries)?;
    Ok((supervisor, queue))
}

struct Cursor<'a> {
    bytes: &'a [u8],
    offset: usize,
}

impl<'a> Cursor<'a> {
    fn take(&mut self, len: usize) -> Result<&'a [u8], DurableOscarError> {
        let end = self
            .offset
            .checked_add(len)
            .ok_or(DurableOscarError::Corrupt)?;
        let value = self
            .bytes
            .get(self.offset..end)
            .ok_or(DurableOscarError::Corrupt)?;
        self.offset = end;
        Ok(value)
    }
    fn array<const N: usize>(&mut self) -> Result<[u8; N], DurableOscarError> {
        self.take(N)?
            .try_into()
            .map_err(|_| DurableOscarError::Corrupt)
    }
    fn byte(&mut self) -> Result<u8, DurableOscarError> {
        Ok(self.take(1)?[0])
    }
    fn u16(&mut self) -> Result<u16, DurableOscarError> {
        Ok(u16::from_le_bytes(self.array()?))
    }
    fn u32(&mut self) -> Result<u32, DurableOscarError> {
        Ok(u32::from_le_bytes(self.array()?))
    }
    fn u64(&mut self) -> Result<u64, DurableOscarError> {
        Ok(u64::from_le_bytes(self.array()?))
    }
    fn capacity(&mut self) -> Result<Capacity, DurableOscarError> {
        Ok(Capacity {
            cpu_millis: self.u32()?,
            memory_bytes: self.u64()?,
            storage_bytes: self.u64()?,
            energy_units: self.u32()?,
        })
    }
}

fn write_snapshot(
    path: &Path,
    supervisor: &ResourceSupervisor,
    queue: &ReadyQueue,
) -> Result<(), DurableOscarError> {
    let bytes = encode_snapshot(supervisor, queue);
    if bytes.len() > MAX_SNAPSHOT_BYTES {
        return Err(DurableOscarError::Corrupt);
    }
    let parent = path
        .parent()
        .filter(|parent| !parent.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    fs::create_dir_all(parent)?;
    let mut temporary_name = path.as_os_str().to_os_string();
    temporary_name.push(".tmp");
    let temporary_path = PathBuf::from(temporary_name);
    let mut file = OpenOptions::new()
        .create(true)
        .truncate(true)
        .write(true)
        .open(&temporary_path)?;
    file.write_all(&bytes)?;
    file.sync_all()?;
    drop(file);
    fs::rename(&temporary_path, path)?;
    File::open(parent)?.sync_all()?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::resource_supervisor::{PermissionSet, WorkRequest};
    use std::time::{SystemTime, UNIX_EPOCH};

    fn path() -> PathBuf {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        std::env::temp_dir().join(format!("phonecian-oscar-state-{nonce}.bin"))
    }

    fn initial() -> (ResourceSupervisor, ReadyQueue) {
        let supervisor = ResourceSupervisor::new(
            Capacity {
                cpu_millis: 2000,
                memory_bytes: 4096,
                storage_bytes: 8192,
                energy_units: 100,
            },
            SupervisorPolicy {
                max_workers: 2,
                max_lease_ticks: 100,
                allowed_permissions: PermissionSet(0b11),
                energy_reserve: 10,
            },
        )
        .unwrap();
        (supervisor, ReadyQueue::new(8).unwrap())
    }

    fn queued(id: u8) -> QueuedWork {
        QueuedWork {
            request: WorkRequest {
                work_id: [id; 16],
                worker_id: [7; 16],
                requested: Capacity {
                    cpu_millis: 100,
                    memory_bytes: 128,
                    storage_bytes: 256,
                    energy_units: 5,
                },
                permissions: PermissionSet(1),
                priority: 4,
                submitted_at_tick: 1,
                lease_ticks: 20,
            },
            deadline_tick: Some(90),
        }
    }

    #[test]
    fn queue_and_active_grants_survive_reopen() {
        let file = path();
        {
            let (supervisor, queue) = initial();
            let mut state = DurableOscarState::open(&file, supervisor, queue).unwrap();
            state.enqueue(queued(1)).unwrap();
            state.enqueue(queued(2)).unwrap();
            let grant = state.dispatch_next(2, 5).unwrap().unwrap();
            assert_eq!(grant.work_id, [1; 16]);
        }
        {
            let (supervisor, queue) = initial();
            let mut state = DurableOscarState::open(&file, supervisor, queue).unwrap();
            assert_eq!(state.queue().len(), 1);
            assert_eq!(state.supervisor().active_workers(), 1);
            assert!(state.supervisor().grant([1; 16]).is_some());
            state.release([1; 16]).unwrap();
            assert_eq!(state.supervisor().active_workers(), 0);
        }
        let _ = fs::remove_file(file);
    }

    #[test]
    fn corrupt_or_truncated_snapshot_fails_closed() {
        let file = path();
        fs::write(&file, b"bad").unwrap();
        let (supervisor, queue) = initial();
        assert!(matches!(
            DurableOscarState::open(&file, supervisor, queue),
            Err(DurableOscarError::Corrupt)
        ));
        let _ = fs::remove_file(file);
    }

    #[test]
    fn queue_overflow_does_not_mutate_durable_state() {
        let file = path();
        let (supervisor, _) = initial();
        let mut state =
            DurableOscarState::open(&file, supervisor, ReadyQueue::new(1).unwrap()).unwrap();
        state.enqueue(queued(1)).unwrap();
        assert!(matches!(
            state.enqueue(queued(2)),
            Err(DurableOscarError::Queue(QueueError::QueueFull))
        ));
        assert_eq!(state.queue().len(), 1);
        let _ = fs::remove_file(file);
    }
}
