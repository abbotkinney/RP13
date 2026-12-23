//! Bounded receiver-side registry for signed Oscar resource manifests.
//!
//! The registry verifies signatures, leases, object identity, and per-owner
//! sequence high-water marks. Expiring/removing a cached manifest never lowers
//! the replay watermark. Snapshot/restore is the host handoff for durable state;
//! the host owns atomic persistence, backup, and encryption of that snapshot.

use std::collections::BTreeMap;

use crate::discovery::NodeKey;
use crate::resource_manifest::SignedResourceManifest;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CachedResourceManifest {
    pub signed: SignedResourceManifest,
    pub received_at_tick: u64,
    pub expires_at_tick: u64,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ResourceRegistrySnapshot {
    pub local_node: NodeKey,
    pub entries: BTreeMap<(NodeKey, [u8; 32]), CachedResourceManifest>,
    /// Replay high-water marks are keyed by (publisher identity, object ID).
    pub highest_sequence: BTreeMap<(NodeKey, [u8; 32]), u64>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ResourceIngestResult {
    Accepted,
    Duplicate,
    Stale,
    Expired,
    CapacityFull,
    InvalidSignature,
    InvalidIdentity,
}

#[derive(Debug, Clone)]
pub struct ResourceRegistry {
    local_node: NodeKey,
    max_entries: usize,
    entries: BTreeMap<(NodeKey, [u8; 32]), CachedResourceManifest>,
    highest_sequence: BTreeMap<(NodeKey, [u8; 32]), u64>,
}

impl ResourceRegistry {
    pub fn new(local_node: NodeKey, max_entries: usize) -> Self {
        Self {
            local_node,
            max_entries,
            entries: BTreeMap::new(),
            highest_sequence: BTreeMap::new(),
        }
    }

    pub fn restore(
        snapshot: ResourceRegistrySnapshot,
        max_entries: usize,
    ) -> Result<Self, ResourceIngestResult> {
        if snapshot.entries.len() > max_entries || snapshot.highest_sequence.len() > max_entries {
            return Err(ResourceIngestResult::CapacityFull);
        }

        for ((owner, object_id), cached) in &snapshot.entries {
            cached
                .signed
                .verify()
                .map_err(|_| ResourceIngestResult::InvalidSignature)?;
            if *owner != cached.signed.subject()
                || *object_id != cached.signed.manifest.object_id
                || *object_id == [0; 32]
                || *owner == snapshot.local_node
                || cached.signed.manifest.sequence
                    > *snapshot
                        .highest_sequence
                        .get(&(*owner, *object_id))
                        .unwrap_or(&0)
                || cached.expires_at_tick <= cached.received_at_tick
            {
                return Err(ResourceIngestResult::InvalidIdentity);
            }
        }

        for ((owner, object_id), sequence) in &snapshot.highest_sequence {
            if *owner == NodeKey([0; 16]) || *object_id == [0; 32] || *sequence == 0 {
                return Err(ResourceIngestResult::InvalidIdentity);
            }
        }

        Ok(Self {
            local_node: snapshot.local_node,
            max_entries,
            entries: snapshot.entries,
            highest_sequence: snapshot.highest_sequence,
        })
    }

    pub fn snapshot(&self) -> ResourceRegistrySnapshot {
        ResourceRegistrySnapshot {
            local_node: self.local_node,
            entries: self.entries.clone(),
            highest_sequence: self.highest_sequence.clone(),
        }
    }

    pub fn ingest(
        &mut self,
        signed: SignedResourceManifest,
        received_at_tick: u64,
    ) -> ResourceIngestResult {
        if signed.verify().is_err() {
            return ResourceIngestResult::InvalidSignature;
        }
        let owner = signed.subject();
        let object_id = signed.manifest.object_id;
        let sequence = signed.manifest.sequence;

        if owner == self.local_node || object_id == [0; 32] {
            return ResourceIngestResult::InvalidIdentity;
        }

        let key = (owner, object_id);
        if let Some(highest) = self.highest_sequence.get(&key) {
            if sequence < *highest {
                return ResourceIngestResult::Stale;
            }
            if sequence == *highest {
                return ResourceIngestResult::Duplicate;
            }
        } else if self.highest_sequence.len() >= self.max_entries {
            return ResourceIngestResult::CapacityFull;
        }

        if !self.entries.contains_key(&key) && self.entries.len() >= self.max_entries {
            return ResourceIngestResult::CapacityFull;
        }

        let expires_at_tick =
            received_at_tick.saturating_add(u64::from(signed.manifest.lease_ticks));
        if expires_at_tick <= received_at_tick {
            return ResourceIngestResult::Expired;
        }

        self.highest_sequence.insert(key, sequence);
        self.entries.insert(
            key,
            CachedResourceManifest {
                signed,
                received_at_tick,
                expires_at_tick,
            },
        );
        ResourceIngestResult::Accepted
    }

    pub fn get(
        &self,
        owner: NodeKey,
        object_id: [u8; 32],
        now_tick: u64,
    ) -> Option<&CachedResourceManifest> {
        self.entries
            .get(&(owner, object_id))
            .filter(|entry| now_tick < entry.expires_at_tick)
    }

    /// Expire cached manifests while retaining replay high-water marks.
    pub fn expire(&mut self, now_tick: u64) -> usize {
        let before = self.entries.len();
        self.entries
            .retain(|_, entry| now_tick < entry.expires_at_tick);
        before - self.entries.len()
    }

    /// Remove a cached copy without permitting an older sequence to return.
    pub fn remove_cached(&mut self, owner: NodeKey, object_id: [u8; 32]) -> bool {
        self.entries.remove(&(owner, object_id)).is_some()
    }

    pub fn len(&self) -> usize {
        self.entries.len()
    }

    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::authenticated_discovery::node_key_from_public_key;
    use crate::reference_loop::ReferenceVisibility;
    use crate::reference_policy::PointClass;
    use crate::resource_manifest::{
        ResourceLocator, ResourceManifest, SignedResourceManifest, StorageProvider,
    };
    use ed25519_dalek::SigningKey;

    fn signed(seed: u8, sequence: u64, lease: u32) -> SignedResourceManifest {
        let key = SigningKey::from_bytes(&[seed; 32]);
        SignedResourceManifest::sign(
            ResourceManifest {
                object_id: [7; 32],
                visibility: ReferenceVisibility::Public {
                    content_digest: [8; 32],
                },
                size_bytes: 128,
                sequence,
                lease_ticks: lease,
                locators: vec![ResourceLocator {
                    locator_id: [9; 32],
                    provider: StorageProvider::LocalObjectStore,
                    point_class: PointClass::Public,
                    lease_ticks: lease,
                    preference: 0,
                }],
            },
            &key,
        )
        .unwrap()
    }

    #[test]
    fn rejects_stale_and_duplicate_sequences_per_owner_and_object() {
        let owner =
            node_key_from_public_key(&SigningKey::from_bytes(&[11; 32]).verifying_key().to_bytes());
        let mut registry = ResourceRegistry::new(NodeKey([1; 16]), 4);
        assert_eq!(
            registry.ingest(signed(11, 2, 100), 10),
            ResourceIngestResult::Accepted
        );
        assert_eq!(
            registry.ingest(signed(11, 2, 100), 11),
            ResourceIngestResult::Duplicate
        );
        assert_eq!(
            registry.ingest(signed(11, 1, 100), 12),
            ResourceIngestResult::Stale
        );
        assert_eq!(
            registry.snapshot().highest_sequence.get(&(owner, [7; 32])),
            Some(&2)
        );
    }

    #[test]
    fn same_object_id_from_distinct_publishers_does_not_collide() {
        let owner_a =
            node_key_from_public_key(&SigningKey::from_bytes(&[21; 32]).verifying_key().to_bytes());
        let owner_b =
            node_key_from_public_key(&SigningKey::from_bytes(&[22; 32]).verifying_key().to_bytes());
        let mut registry = ResourceRegistry::new(NodeKey([1; 16]), 4);
        assert_eq!(
            registry.ingest(signed(21, 1, 100), 10),
            ResourceIngestResult::Accepted
        );
        assert_eq!(
            registry.ingest(signed(22, 1, 100), 10),
            ResourceIngestResult::Accepted
        );
        assert_eq!(registry.len(), 2);
        assert!(registry.get(owner_a, [7; 32], 20).is_some());
        assert!(registry.get(owner_b, [7; 32], 20).is_some());
    }

    #[test]
    fn replay_watermark_survives_expiry_and_restore() {
        let mut registry = ResourceRegistry::new(NodeKey([1; 16]), 4);
        assert_eq!(
            registry.ingest(signed(12, 4, 5), 10),
            ResourceIngestResult::Accepted
        );
        assert_eq!(registry.expire(15), 1);

        let mut restored = ResourceRegistry::restore(registry.snapshot(), 4).unwrap();
        assert_eq!(
            restored.ingest(signed(12, 4, 100), 20),
            ResourceIngestResult::Duplicate
        );
        assert_eq!(
            restored.ingest(signed(12, 3, 100), 20),
            ResourceIngestResult::Stale
        );
        assert_eq!(
            restored.ingest(signed(12, 5, 100), 20),
            ResourceIngestResult::Accepted
        );
    }

    #[test]
    fn restore_reverifies_cached_manifest_and_map_identity() {
        let mut registry = ResourceRegistry::new(NodeKey([1; 16]), 4);
        registry.ingest(signed(13, 1, 100), 10);
        let mut snapshot = registry.snapshot();
        let owner =
            node_key_from_public_key(&SigningKey::from_bytes(&[13; 32]).verifying_key().to_bytes());
        snapshot
            .entries
            .get_mut(&(owner, [7; 32]))
            .unwrap()
            .signed
            .manifest
            .size_bytes += 1;
        assert_eq!(
            ResourceRegistry::restore(snapshot, 4).err(),
            Some(ResourceIngestResult::InvalidSignature)
        );
    }

    #[test]
    fn bounded_capacity_and_local_identity_are_enforced() {
        let mut registry = ResourceRegistry::new(NodeKey([1; 16]), 1);
        assert_eq!(
            registry.ingest(signed(14, 1, 100), 10),
            ResourceIngestResult::Accepted
        );
        assert_eq!(registry.len(), 1);
        let own_key = SigningKey::from_bytes(&[1; 32]);
        let own_id = node_key_from_public_key(&own_key.verifying_key().to_bytes());
        let own_manifest = SignedResourceManifest::sign(
            ResourceManifest {
                object_id: [3; 32],
                visibility: ReferenceVisibility::Public {
                    content_digest: [4; 32],
                },
                size_bytes: 1,
                sequence: 1,
                lease_ticks: 10,
                locators: vec![ResourceLocator {
                    locator_id: [5; 32],
                    provider: StorageProvider::LocalObjectStore,
                    point_class: PointClass::Public,
                    lease_ticks: 10,
                    preference: 0,
                }],
            },
            &own_key,
        )
        .unwrap();
        assert_eq!(own_manifest.subject(), own_id);
        let mut local_registry = ResourceRegistry::new(own_id, 1);
        assert_eq!(
            local_registry.ingest(own_manifest, 0),
            ResourceIngestResult::InvalidIdentity
        );
    }
}
