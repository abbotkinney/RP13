//! Durable, single-writer replay high-water store.
//!
//! The store persists a complete bounded snapshot through write+fsync+atomic
//! rename. It is intended for one process owning one path. It is not a
//! multi-process database or protection against an attacker who can rewrite
//! the local state file.

use std::collections::BTreeMap;
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

use sha2::{Digest, Sha256};

use crate::discovery::NodeKey;

const MAGIC: &[u8; 8] = b"PHNRPL01";
const HEADER_LEN: usize = 12;
const ENTRY_LEN: usize = 24;
const CHECKSUM_LEN: usize = 32;

#[derive(Debug)]
pub enum ReplayStoreError {
    Io(std::io::Error),
    Corrupt,
    CapacityFull,
    Replay,
}

impl From<std::io::Error> for ReplayStoreError {
    fn from(value: std::io::Error) -> Self {
        Self::Io(value)
    }
}

impl std::fmt::Display for ReplayStoreError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Io(error) => write!(f, "replay store I/O error: {error}"),
            Self::Corrupt => write!(f, "replay store is corrupt or has an unsupported format"),
            Self::CapacityFull => write!(f, "replay store capacity is full"),
            Self::Replay => write!(f, "sequence is not newer than persisted high-water mark"),
        }
    }
}

impl std::error::Error for ReplayStoreError {}

/// Bounded persistent sequence high-water marks. One process must own this path.
pub struct ReplayStore {
    path: PathBuf,
    max_entries: usize,
    highest: BTreeMap<NodeKey, u64>,
}

impl ReplayStore {
    /// Open an existing store or create an empty one. Existing state is strictly
    /// validated; corruption fails closed instead of silently resetting replay
    /// protection.
    pub fn open(path: impl AsRef<Path>, max_entries: usize) -> Result<Self, ReplayStoreError> {
        let path = path.as_ref().to_path_buf();
        let highest = if path.exists() {
            Self::read_snapshot(&path, max_entries)?
        } else {
            BTreeMap::new()
        };
        Ok(Self {
            path,
            max_entries,
            highest,
        })
    }

    pub fn highest(&self, origin: &NodeKey) -> Option<u64> {
        self.highest.get(origin).copied()
    }

    pub fn len(&self) -> usize {
        self.highest.len()
    }

    pub fn capacity(&self) -> usize {
        self.max_entries
    }

    pub fn is_empty(&self) -> bool {
        self.highest.is_empty()
    }

    /// Persist a strictly newer sequence before updating in-memory state.
    pub fn advance(&mut self, origin: NodeKey, sequence: u64) -> Result<(), ReplayStoreError> {
        if self
            .highest
            .get(&origin)
            .is_some_and(|current| sequence <= *current)
        {
            return Err(ReplayStoreError::Replay);
        }
        if !self.highest.contains_key(&origin) && self.highest.len() >= self.max_entries {
            return Err(ReplayStoreError::CapacityFull);
        }

        let mut next = self.highest.clone();
        next.insert(origin, sequence);
        self.write_snapshot(&next)?;
        self.highest = next;
        Ok(())
    }

    fn encode_snapshot(entries: &BTreeMap<NodeKey, u64>) -> Vec<u8> {
        let mut bytes = Vec::with_capacity(HEADER_LEN + entries.len() * ENTRY_LEN + CHECKSUM_LEN);
        bytes.extend_from_slice(MAGIC);
        bytes.extend_from_slice(&(entries.len() as u32).to_le_bytes());
        for (node, sequence) in entries {
            bytes.extend_from_slice(&node.0);
            bytes.extend_from_slice(&sequence.to_le_bytes());
        }
        let checksum = Sha256::digest(&bytes);
        bytes.extend_from_slice(&checksum);
        bytes
    }

    fn read_snapshot(
        path: &Path,
        max_entries: usize,
    ) -> Result<BTreeMap<NodeKey, u64>, ReplayStoreError> {
        let mut bytes = Vec::new();
        File::open(path)?.read_to_end(&mut bytes)?;
        if bytes.len() < HEADER_LEN + CHECKSUM_LEN || &bytes[..8] != MAGIC {
            return Err(ReplayStoreError::Corrupt);
        }
        let count = u32::from_le_bytes(
            bytes[8..12]
                .try_into()
                .map_err(|_| ReplayStoreError::Corrupt)?,
        ) as usize;
        if count > max_entries || bytes.len() != HEADER_LEN + count * ENTRY_LEN + CHECKSUM_LEN {
            return Err(ReplayStoreError::Corrupt);
        }
        let payload_end = bytes.len() - CHECKSUM_LEN;
        let expected = Sha256::digest(&bytes[..payload_end]);
        if expected.as_slice() != &bytes[payload_end..] {
            return Err(ReplayStoreError::Corrupt);
        }

        let mut entries = BTreeMap::new();
        let mut offset = HEADER_LEN;
        let mut previous: Option<NodeKey> = None;
        for _ in 0..count {
            let mut id = [0u8; 16];
            id.copy_from_slice(&bytes[offset..offset + 16]);
            offset += 16;
            let sequence = u64::from_le_bytes(
                bytes[offset..offset + 8]
                    .try_into()
                    .map_err(|_| ReplayStoreError::Corrupt)?,
            );
            offset += 8;
            let node = NodeKey(id);
            if previous.is_some_and(|last| last >= node) || entries.insert(node, sequence).is_some()
            {
                return Err(ReplayStoreError::Corrupt);
            }
            previous = Some(node);
        }
        Ok(entries)
    }

    fn write_snapshot(&self, entries: &BTreeMap<NodeKey, u64>) -> Result<(), ReplayStoreError> {
        let bytes = Self::encode_snapshot(entries);
        let parent = self
            .path
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new("."));
        fs::create_dir_all(parent)?;

        let mut temp_name = self.path.as_os_str().to_os_string();
        temp_name.push(".tmp");
        let temp_path = PathBuf::from(temp_name);
        let mut file = OpenOptions::new()
            .create(true)
            .truncate(true)
            .write(true)
            .open(&temp_path)?;
        file.write_all(&bytes)?;
        file.sync_all()?;
        drop(file);

        fs::rename(&temp_path, &self.path)?;
        File::open(parent)?.sync_all()?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn temp_path() -> PathBuf {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        std::env::temp_dir().join(format!("phonecian-replay-{nonce}.bin"))
    }

    #[test]
    fn high_water_survives_reopen_and_rejects_replay() {
        let path = temp_path();
        let node = NodeKey([3; 16]);
        {
            let mut store = ReplayStore::open(&path, 4).unwrap();
            store.advance(node, 12).unwrap();
        }
        let mut reopened = ReplayStore::open(&path, 4).unwrap();
        assert_eq!(reopened.highest(&node), Some(12));
        assert!(matches!(
            reopened.advance(node, 12),
            Err(ReplayStoreError::Replay)
        ));
        assert!(matches!(
            reopened.advance(node, 11),
            Err(ReplayStoreError::Replay)
        ));
        reopened.advance(node, 13).unwrap();
        let _ = fs::remove_file(path);
    }

    #[test]
    fn bounded_store_fails_closed_for_new_origins() {
        let path = temp_path();
        let mut store = ReplayStore::open(&path, 1).unwrap();
        store.advance(NodeKey([1; 16]), 1).unwrap();
        assert!(matches!(
            store.advance(NodeKey([2; 16]), 1),
            Err(ReplayStoreError::CapacityFull)
        ));
        let _ = fs::remove_file(path);
    }

    #[test]
    fn corrupted_snapshot_is_not_silently_reset() {
        let path = temp_path();
        fs::write(&path, b"not a valid replay database").unwrap();
        assert!(matches!(
            ReplayStore::open(&path, 4),
            Err(ReplayStoreError::Corrupt)
        ));
        let _ = fs::remove_file(path);
    }
}
