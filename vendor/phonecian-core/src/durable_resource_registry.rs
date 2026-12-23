//! Durable single-writer storage for Oscar's signed resource registry.
//!
//! Snapshots use a versioned binary format, bounded counts, strict decoding,
//! and a SHA-256 corruption checksum. Writes use temp-file + fsync + atomic
//! rename + parent-directory fsync. The checksum detects accidental corruption;
//! it is not an authentication mechanism against an attacker who can rewrite
//! this file. Hosts should place it on trusted storage and encrypt backups when
//! their local policy requires it.

use std::collections::BTreeMap;
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

use sha2::{Digest, Sha256};

use crate::discovery::NodeKey;
use crate::reference_loop::ReferenceVisibility;
use crate::reference_policy::PointClass;
use crate::resource_manifest::{
    ResourceLocator, ResourceManifest, SignedResourceManifest, StorageProvider,
};
use crate::resource_registry::{ResourceIngestResult, ResourceRegistry, ResourceRegistrySnapshot};

const MAGIC: &[u8; 8] = b"PHNRGM01";
const HEADER_LEN: usize = 32;
const CHECKSUM_LEN: usize = 32;
const MAX_LOCATORS: usize = 8;
const MAX_ENTRY_BYTES: usize = 1024;
const HIGH_WATER_ENTRY_LEN: usize = 56;

#[derive(Debug)]
pub enum DurableResourceRegistryError {
    Io(std::io::Error),
    Corrupt,
    Registry(ResourceIngestResult),
}

impl From<std::io::Error> for DurableResourceRegistryError {
    fn from(value: std::io::Error) -> Self {
        Self::Io(value)
    }
}

impl std::fmt::Display for DurableResourceRegistryError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Io(error) => write!(f, "resource registry I/O error: {error}"),
            Self::Corrupt => write!(f, "resource registry is corrupt or unsupported"),
            Self::Registry(error) => write!(f, "resource registry rejected state: {error:?}"),
        }
    }
}

impl std::error::Error for DurableResourceRegistryError {}

/// Single-process owner of one resource-registry snapshot path.
pub struct DurableResourceRegistry {
    path: PathBuf,
    registry: ResourceRegistry,
}

impl DurableResourceRegistry {
    /// Open and strictly validate existing state, or create an empty durable store.
    pub fn open(
        path: impl AsRef<Path>,
        local_node: NodeKey,
        max_entries: usize,
    ) -> Result<Self, DurableResourceRegistryError> {
        let path = path.as_ref().to_path_buf();
        let registry = if path.exists() {
            let snapshot = read_snapshot(&path, max_entries)?;
            ResourceRegistry::restore(snapshot, max_entries)
                .map_err(DurableResourceRegistryError::Registry)?
        } else {
            ResourceRegistry::new(local_node, max_entries)
        };
        let store = Self { path, registry };
        if !store.path.exists() {
            store.write_current()?;
        }
        Ok(store)
    }

    /// Persist accepted state before making it visible in memory.
    pub fn ingest(
        &mut self,
        signed: SignedResourceManifest,
        received_at_tick: u64,
    ) -> Result<ResourceIngestResult, DurableResourceRegistryError> {
        let mut staged = self.registry.clone();
        let result = staged.ingest(signed, received_at_tick);
        if result == ResourceIngestResult::Accepted {
            write_snapshot(&self.path, &staged.snapshot())?;
            self.registry = staged;
        }
        Ok(result)
    }

    /// Expire cached manifests without deleting their replay watermarks.
    pub fn expire(&mut self, now_tick: u64) -> Result<usize, DurableResourceRegistryError> {
        let mut staged = self.registry.clone();
        let removed = staged.expire(now_tick);
        if removed > 0 {
            write_snapshot(&self.path, &staged.snapshot())?;
            self.registry = staged;
        }
        Ok(removed)
    }

    /// Remove one cached locator map while preserving its replay watermark.
    pub fn remove_cached(
        &mut self,
        owner: NodeKey,
        object_id: [u8; 32],
    ) -> Result<bool, DurableResourceRegistryError> {
        let mut staged = self.registry.clone();
        let removed = staged.remove_cached(owner, object_id);
        if removed {
            write_snapshot(&self.path, &staged.snapshot())?;
            self.registry = staged;
        }
        Ok(removed)
    }

    pub fn get(
        &self,
        owner: NodeKey,
        object_id: [u8; 32],
        now_tick: u64,
    ) -> Option<&crate::resource_registry::CachedResourceManifest> {
        self.registry.get(owner, object_id, now_tick)
    }

    pub fn len(&self) -> usize {
        self.registry.len()
    }

    pub fn is_empty(&self) -> bool {
        self.registry.is_empty()
    }

    fn write_current(&self) -> Result<(), DurableResourceRegistryError> {
        write_snapshot(&self.path, &self.registry.snapshot())
    }
}

fn encode_snapshot(snapshot: &ResourceRegistrySnapshot) -> Vec<u8> {
    let mut bytes = Vec::new();
    bytes.extend_from_slice(MAGIC);
    bytes.extend_from_slice(&(snapshot.entries.len() as u32).to_le_bytes());
    bytes.extend_from_slice(&(snapshot.highest_sequence.len() as u32).to_le_bytes());
    bytes.extend_from_slice(&snapshot.local_node.0);

    for ((owner, object_id), cached) in &snapshot.entries {
        bytes.extend_from_slice(&owner.0);
        bytes.extend_from_slice(object_id);
        bytes.extend_from_slice(&cached.received_at_tick.to_le_bytes());
        bytes.extend_from_slice(&cached.expires_at_tick.to_le_bytes());

        let manifest = &cached.signed.manifest;
        bytes.extend_from_slice(&manifest.object_id);
        encode_visibility(&mut bytes, manifest.visibility);
        bytes.extend_from_slice(&manifest.size_bytes.to_le_bytes());
        bytes.extend_from_slice(&manifest.sequence.to_le_bytes());
        bytes.extend_from_slice(&manifest.lease_ticks.to_le_bytes());
        bytes.push(manifest.locators.len() as u8);
        for locator in &manifest.locators {
            bytes.extend_from_slice(&locator.locator_id);
            bytes.push(locator.provider as u8);
            bytes.push(point_class_byte(locator.point_class));
            bytes.extend_from_slice(&locator.lease_ticks.to_le_bytes());
            bytes.push(locator.preference);
        }
        bytes.extend_from_slice(&cached.signed.public_key);
        bytes.extend_from_slice(&cached.signed.signature);
    }

    for ((owner, object_id), sequence) in &snapshot.highest_sequence {
        bytes.extend_from_slice(&owner.0);
        bytes.extend_from_slice(object_id);
        bytes.extend_from_slice(&sequence.to_le_bytes());
    }

    let checksum = Sha256::digest(&bytes);
    bytes.extend_from_slice(&checksum);
    bytes
}

fn read_snapshot(
    path: &Path,
    max_entries: usize,
) -> Result<ResourceRegistrySnapshot, DurableResourceRegistryError> {
    let metadata = fs::metadata(path)?;
    let maximum = HEADER_LEN
        .saturating_add(max_entries.saturating_mul(MAX_ENTRY_BYTES + HIGH_WATER_ENTRY_LEN))
        .saturating_add(CHECKSUM_LEN);
    if metadata.len() as usize > maximum {
        return Err(DurableResourceRegistryError::Corrupt);
    }

    let mut bytes = Vec::new();
    File::open(path)?.read_to_end(&mut bytes)?;
    if bytes.len() < HEADER_LEN + CHECKSUM_LEN || &bytes[..8] != MAGIC {
        return Err(DurableResourceRegistryError::Corrupt);
    }

    let entry_count = read_u32(&bytes, 8)? as usize;
    let high_count = read_u32(&bytes, 12)? as usize;
    if entry_count > max_entries || high_count > max_entries {
        return Err(DurableResourceRegistryError::Corrupt);
    }

    let payload_end = bytes.len() - CHECKSUM_LEN;
    let expected = Sha256::digest(&bytes[..payload_end]);
    if expected.as_slice() != &bytes[payload_end..] {
        return Err(DurableResourceRegistryError::Corrupt);
    }

    let mut offset = 16;
    let local_node = NodeKey(read_array::<16>(&bytes, &mut offset)?);
    let mut entries = BTreeMap::new();
    let mut previous_entry = None;
    for _ in 0..entry_count {
        let owner = NodeKey(read_array::<16>(&bytes, &mut offset)?);
        let object_id = read_array::<32>(&bytes, &mut offset)?;
        let received_at_tick = read_u64_at(&bytes, &mut offset)?;
        let expires_at_tick = read_u64_at(&bytes, &mut offset)?;

        let manifest_object_id = read_array::<32>(&bytes, &mut offset)?;
        let visibility = decode_visibility(&bytes, &mut offset)?;
        let size_bytes = read_u64_at(&bytes, &mut offset)?;
        let sequence = read_u64_at(&bytes, &mut offset)?;
        let lease_ticks = read_u32_at(&bytes, &mut offset)?;
        let locator_count = read_byte(&bytes, &mut offset)? as usize;
        if locator_count == 0 || locator_count > MAX_LOCATORS {
            return Err(DurableResourceRegistryError::Corrupt);
        }

        let mut locators = Vec::with_capacity(locator_count);
        for _ in 0..locator_count {
            let locator_id = read_array::<32>(&bytes, &mut offset)?;
            let provider = decode_provider(read_byte(&bytes, &mut offset)?)?;
            let point_class = decode_point_class(read_byte(&bytes, &mut offset)?)?;
            let locator_lease = read_u32_at(&bytes, &mut offset)?;
            let preference = read_byte(&bytes, &mut offset)?;
            locators.push(ResourceLocator {
                locator_id,
                provider,
                point_class,
                lease_ticks: locator_lease,
                preference,
            });
        }

        let public_key = read_array::<32>(&bytes, &mut offset)?;
        let signature = read_array::<64>(&bytes, &mut offset)?;
        let signed = SignedResourceManifest {
            manifest: ResourceManifest {
                object_id: manifest_object_id,
                visibility,
                size_bytes,
                sequence,
                lease_ticks,
                locators,
            },
            public_key,
            signature,
        };
        let key = (owner, object_id);
        if previous_entry.is_some_and(|previous| previous >= key)
            || entries
                .insert(
                    key,
                    crate::resource_registry::CachedResourceManifest {
                        signed,
                        received_at_tick,
                        expires_at_tick,
                    },
                )
                .is_some()
        {
            return Err(DurableResourceRegistryError::Corrupt);
        }
        previous_entry = Some(key);
    }

    let mut highest_sequence = BTreeMap::new();
    let mut previous_high = None;
    for _ in 0..high_count {
        let owner = NodeKey(read_array::<16>(&bytes, &mut offset)?);
        let object_id = read_array::<32>(&bytes, &mut offset)?;
        let sequence = read_u64_at(&bytes, &mut offset)?;
        let key = (owner, object_id);
        if previous_high.is_some_and(|previous| previous >= key)
            || highest_sequence.insert(key, sequence).is_some()
        {
            return Err(DurableResourceRegistryError::Corrupt);
        }
        previous_high = Some(key);
    }

    if offset != payload_end {
        return Err(DurableResourceRegistryError::Corrupt);
    }

    Ok(ResourceRegistrySnapshot {
        local_node,
        entries,
        highest_sequence,
    })
}

fn encode_visibility(bytes: &mut Vec<u8>, visibility: ReferenceVisibility) {
    match visibility {
        ReferenceVisibility::Public { content_digest } => {
            bytes.push(1);
            bytes.extend_from_slice(&content_digest);
        }
        ReferenceVisibility::Encrypted {
            key_id,
            ciphertext_digest,
        } => {
            bytes.push(2);
            bytes.extend_from_slice(&key_id);
            bytes.extend_from_slice(&ciphertext_digest);
        }
    }
}

fn decode_visibility(
    bytes: &[u8],
    offset: &mut usize,
) -> Result<ReferenceVisibility, DurableResourceRegistryError> {
    match read_byte(bytes, offset)? {
        1 => Ok(ReferenceVisibility::Public {
            content_digest: read_array::<32>(bytes, offset)?,
        }),
        2 => Ok(ReferenceVisibility::Encrypted {
            key_id: read_array::<16>(bytes, offset)?,
            ciphertext_digest: read_array::<32>(bytes, offset)?,
        }),
        _ => Err(DurableResourceRegistryError::Corrupt),
    }
}

fn point_class_byte(value: PointClass) -> u8 {
    match value {
        PointClass::Public => 1,
        PointClass::Encrypted => 2,
    }
}

fn decode_point_class(value: u8) -> Result<PointClass, DurableResourceRegistryError> {
    match value {
        1 => Ok(PointClass::Public),
        2 => Ok(PointClass::Encrypted),
        _ => Err(DurableResourceRegistryError::Corrupt),
    }
}

fn decode_provider(value: u8) -> Result<StorageProvider, DurableResourceRegistryError> {
    match value {
        1 => Ok(StorageProvider::LocalObjectStore),
        2 => Ok(StorageProvider::PeerCache),
        3 => Ok(StorageProvider::Ipfs),
        4 => Ok(StorageProvider::PinningService),
        5 => Ok(StorageProvider::CloudObjectStore),
        6 => Ok(StorageProvider::RemovableMedia),
        _ => Err(DurableResourceRegistryError::Corrupt),
    }
}

fn read_slice<'a>(
    bytes: &'a [u8],
    offset: &mut usize,
    length: usize,
) -> Result<&'a [u8], DurableResourceRegistryError> {
    let end = offset
        .checked_add(length)
        .ok_or(DurableResourceRegistryError::Corrupt)?;
    let value = bytes
        .get(*offset..end)
        .ok_or(DurableResourceRegistryError::Corrupt)?;
    *offset = end;
    Ok(value)
}

fn read_array<const N: usize>(
    bytes: &[u8],
    offset: &mut usize,
) -> Result<[u8; N], DurableResourceRegistryError> {
    read_slice(bytes, offset, N)?
        .try_into()
        .map_err(|_| DurableResourceRegistryError::Corrupt)
}

fn read_byte(bytes: &[u8], offset: &mut usize) -> Result<u8, DurableResourceRegistryError> {
    Ok(read_slice(bytes, offset, 1)?[0])
}

fn read_u32(bytes: &[u8], offset: usize) -> Result<u32, DurableResourceRegistryError> {
    Ok(u32::from_le_bytes(
        bytes
            .get(offset..offset + 4)
            .ok_or(DurableResourceRegistryError::Corrupt)?
            .try_into()
            .map_err(|_| DurableResourceRegistryError::Corrupt)?,
    ))
}

fn read_u32_at(bytes: &[u8], offset: &mut usize) -> Result<u32, DurableResourceRegistryError> {
    Ok(u32::from_le_bytes(read_array::<4>(bytes, offset)?))
}

fn read_u64_at(bytes: &[u8], offset: &mut usize) -> Result<u64, DurableResourceRegistryError> {
    Ok(u64::from_le_bytes(read_array::<8>(bytes, offset)?))
}

fn write_snapshot(
    path: &Path,
    snapshot: &ResourceRegistrySnapshot,
) -> Result<(), DurableResourceRegistryError> {
    let bytes = encode_snapshot(snapshot);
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
    use crate::authenticated_discovery::node_key_from_public_key;
    use crate::resource_manifest::{ResourceManifest, StorageProvider};
    use ed25519_dalek::SigningKey;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn path() -> PathBuf {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        std::env::temp_dir().join(format!("phonecian-resource-registry-{nonce}.bin"))
    }

    fn signed(seed: u8, sequence: u64) -> SignedResourceManifest {
        let key = SigningKey::from_bytes(&[seed; 32]);
        SignedResourceManifest::sign(
            ResourceManifest {
                object_id: [7; 32],
                visibility: ReferenceVisibility::Public {
                    content_digest: [8; 32],
                },
                size_bytes: 128,
                sequence,
                lease_ticks: 100,
                locators: vec![ResourceLocator {
                    locator_id: [9; 32],
                    provider: StorageProvider::LocalObjectStore,
                    point_class: PointClass::Public,
                    lease_ticks: 100,
                    preference: 0,
                }],
            },
            &key,
        )
        .unwrap()
    }

    #[test]
    fn accepted_manifest_and_replay_watermark_survive_reopen() {
        let file = path();
        let local = NodeKey([1; 16]);
        let owner =
            node_key_from_public_key(&SigningKey::from_bytes(&[41; 32]).verifying_key().to_bytes());
        {
            let mut store = DurableResourceRegistry::open(&file, local, 4).unwrap();
            assert_eq!(
                store.ingest(signed(41, 4), 10).unwrap(),
                ResourceIngestResult::Accepted
            );
            assert!(store.get(owner, [7; 32], 20).is_some());
        }
        {
            let mut store = DurableResourceRegistry::open(&file, local, 4).unwrap();
            assert_eq!(store.len(), 1);
            assert_eq!(
                store.ingest(signed(41, 4), 20).unwrap(),
                ResourceIngestResult::Duplicate
            );
            assert_eq!(
                store.ingest(signed(41, 3), 20).unwrap(),
                ResourceIngestResult::Stale
            );
            assert_eq!(
                store.ingest(signed(41, 5), 20).unwrap(),
                ResourceIngestResult::Accepted
            );
        }
        let _ = fs::remove_file(file);
    }

    #[test]
    fn cache_removal_does_not_reset_durable_replay_watermark() {
        let file = path();
        let local = NodeKey([1; 16]);
        let owner =
            node_key_from_public_key(&SigningKey::from_bytes(&[42; 32]).verifying_key().to_bytes());
        {
            let mut store = DurableResourceRegistry::open(&file, local, 4).unwrap();
            store.ingest(signed(42, 9), 10).unwrap();
            assert!(store.remove_cached(owner, [7; 32]).unwrap());
        }
        let mut reopened = DurableResourceRegistry::open(&file, local, 4).unwrap();
        assert_eq!(
            reopened.ingest(signed(42, 9), 20).unwrap(),
            ResourceIngestResult::Duplicate
        );
        let _ = fs::remove_file(file);
    }

    #[test]
    fn corrupt_snapshot_fails_closed() {
        let file = path();
        fs::write(&file, b"not an Oscar resource registry").unwrap();
        assert!(matches!(
            DurableResourceRegistry::open(&file, NodeKey([1; 16]), 4),
            Err(DurableResourceRegistryError::Corrupt)
        ));
        let _ = fs::remove_file(file);
    }

    #[test]
    fn cannot_open_a_store_under_a_non_directory_parent() {
        let parent = path();
        fs::write(&parent, b"block parent path").unwrap();
        let file = parent.join("registry.bin");
        assert!(matches!(
            DurableResourceRegistry::open(&file, NodeKey([1; 16]), 4),
            Err(DurableResourceRegistryError::Io(_))
        ));
        let _ = fs::remove_file(parent);
    }
}
