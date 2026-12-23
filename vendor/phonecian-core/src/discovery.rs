//! Bounded, local cache for discovery advertisements.
//!
//! This is a state-management primitive, not a wire protocol. Advertisements
//! received from peers remain unverified hints until a future authenticated
//! discovery format and verifier are specified. Direct-link observations are
//! stored separately and are never inferred from a relayed advertisement.

use std::collections::BTreeMap;

/// Stable opaque identifier for a Phonecian node.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct NodeKey(pub [u8; 16]);

/// A service hint. The numeric identifier is intentionally schema-neutral.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ServiceHint {
    pub service_id: u16,
    pub capacity_class: u8,
}

/// A peer-originated discovery statement. Sequence numbers are scoped to
/// `origin`; leases are measured from local receipt, not remote wall time.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DiscoveryAdvertisement {
    pub origin: NodeKey,
    pub sequence: u64,
    pub lease_ticks: u32,
    pub services: Vec<ServiceHint>,
}

/// A directly observed link. This record is local measurement, not gossip.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DirectNeighbor {
    pub peer: NodeKey,
    pub observed_at_tick: u64,
    pub link_quality_class: u8,
}

/// Cached remote statement. Its trust is explicitly not authenticated.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CachedAdvertisement {
    pub advertisement: DiscoveryAdvertisement,
    pub learned_from: NodeKey,
    pub received_at_tick: u64,
    pub expires_at_tick: u64,
}

/// Result of attempting to update an origin's cached statement.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum IngestResult {
    Accepted,
    Duplicate,
    Stale,
    Expired,
    CapacityFull,
}

/// Bounded per-node discovery state. Direct neighbors and remote advertisements
/// occupy separate collections so a relay cannot fabricate physical adjacency.
#[derive(Debug, Clone)]
pub struct DiscoveryTable {
    local_node: NodeKey,
    max_remote_entries: usize,
    direct_neighbors: BTreeMap<NodeKey, DirectNeighbor>,
    remote: BTreeMap<NodeKey, CachedAdvertisement>,
}

impl DiscoveryTable {
    pub fn new(local_node: NodeKey, max_remote_entries: usize) -> Self {
        Self {
            local_node,
            max_remote_entries,
            direct_neighbors: BTreeMap::new(),
            remote: BTreeMap::new(),
        }
    }

    pub fn observe_neighbor(&mut self, neighbor: DirectNeighbor) {
        if neighbor.peer == self.local_node {
            return;
        }
        self.direct_neighbors.insert(neighbor.peer, neighbor);
    }

    pub fn remove_neighbor(&mut self, peer: NodeKey) -> bool {
        self.direct_neighbors.remove(&peer).is_some()
    }

    pub fn direct_neighbors(&self) -> impl Iterator<Item = &DirectNeighbor> {
        self.direct_neighbors.values()
    }

    pub fn remote_advertisements(&self) -> impl Iterator<Item = &CachedAdvertisement> {
        self.remote.values()
    }

    pub fn ingest(
        &mut self,
        advertisement: DiscoveryAdvertisement,
        learned_from: NodeKey,
        received_at_tick: u64,
    ) -> IngestResult {
        if advertisement.origin == self.local_node || advertisement.lease_ticks == 0 {
            return IngestResult::Expired;
        }

        if let Some(current) = self.remote.get(&advertisement.origin) {
            if received_at_tick >= current.expires_at_tick {
                self.remote.remove(&advertisement.origin);
            } else if advertisement.sequence < current.advertisement.sequence {
                return IngestResult::Stale;
            } else if advertisement.sequence == current.advertisement.sequence {
                return IngestResult::Duplicate;
            }
        }

        if !self.remote.contains_key(&advertisement.origin)
            && self.remote.len() >= self.max_remote_entries
        {
            return IngestResult::CapacityFull;
        }

        let expires_at_tick = received_at_tick.saturating_add(u64::from(advertisement.lease_ticks));
        self.remote.insert(
            advertisement.origin,
            CachedAdvertisement {
                advertisement,
                learned_from,
                received_at_tick,
                expires_at_tick,
            },
        );
        IngestResult::Accepted
    }

    /// Remove leases that have expired according to this node's local tick.
    pub fn expire(&mut self, now_tick: u64) -> usize {
        let before = self.remote.len();
        self.remote
            .retain(|_, entry| now_tick < entry.expires_at_tick);
        before - self.remote.len()
    }

    pub fn remote_len(&self) -> usize {
        self.remote.len()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn key(value: u8) -> NodeKey {
        NodeKey([value; 16])
    }

    fn advertisement(origin: u8, sequence: u64, lease_ticks: u32) -> DiscoveryAdvertisement {
        DiscoveryAdvertisement {
            origin: key(origin),
            sequence,
            lease_ticks,
            services: vec![ServiceHint {
                service_id: 7,
                capacity_class: 2,
            }],
        }
    }

    #[test]
    fn remote_advertisement_never_creates_a_direct_neighbor() {
        let mut table = DiscoveryTable::new(key(1), 8);
        assert_eq!(
            table.ingest(advertisement(3, 1, 10), key(2), 5),
            IngestResult::Accepted
        );
        assert_eq!(table.remote_len(), 1);
        assert_eq!(table.direct_neighbors().count(), 0);
    }

    #[test]
    fn only_newer_sequences_replace_a_live_advertisement() {
        let mut table = DiscoveryTable::new(key(1), 8);
        assert_eq!(
            table.ingest(advertisement(3, 4, 10), key(2), 5),
            IngestResult::Accepted
        );
        assert_eq!(
            table.ingest(advertisement(3, 4, 10), key(2), 6),
            IngestResult::Duplicate
        );
        assert_eq!(
            table.ingest(advertisement(3, 3, 10), key(2), 6),
            IngestResult::Stale
        );
        assert_eq!(
            table.ingest(advertisement(3, 5, 10), key(2), 6),
            IngestResult::Accepted
        );
        assert_eq!(
            table
                .remote_advertisements()
                .next()
                .unwrap()
                .advertisement
                .sequence,
            5
        );
    }

    #[test]
    fn expired_entries_are_removed_and_may_be_relearned() {
        let mut table = DiscoveryTable::new(key(1), 1);
        assert_eq!(
            table.ingest(advertisement(3, 1, 2), key(2), 5),
            IngestResult::Accepted
        );
        assert_eq!(table.expire(7), 1);
        assert_eq!(table.remote_len(), 0);
        assert_eq!(
            table.ingest(advertisement(3, 1, 2), key(2), 7),
            IngestResult::Accepted
        );
    }

    #[test]
    fn remote_cache_is_bounded_and_self_or_zero_lease_is_rejected() {
        let mut table = DiscoveryTable::new(key(1), 1);
        assert_eq!(
            table.ingest(advertisement(1, 1, 10), key(2), 0),
            IngestResult::Expired
        );
        assert_eq!(
            table.ingest(advertisement(3, 1, 0), key(2), 0),
            IngestResult::Expired
        );
        assert_eq!(
            table.ingest(advertisement(3, 1, 10), key(2), 0),
            IngestResult::Accepted
        );
        assert_eq!(
            table.ingest(advertisement(4, 1, 10), key(2), 0),
            IngestResult::CapacityFull
        );
    }

    #[test]
    fn direct_neighbor_observations_are_local_and_removable() {
        let mut table = DiscoveryTable::new(key(1), 4);
        table.observe_neighbor(DirectNeighbor {
            peer: key(2),
            observed_at_tick: 9,
            link_quality_class: 3,
        });
        table.observe_neighbor(DirectNeighbor {
            peer: key(1),
            observed_at_tick: 10,
            link_quality_class: 3,
        });
        assert_eq!(table.direct_neighbors().count(), 1);
        assert!(table.remove_neighbor(key(2)));
        assert_eq!(table.direct_neighbors().count(), 0);
    }
}
