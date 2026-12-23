//! Bounded registry for authenticated Phonecian Oscar self-references.
//!
//! The registry tracks stable identities and short-lived signed route offers.
//! It never dials routes: a host adapter must independently authorize each
//! opaque route handle and resolve it through an installed transport.
//!
//! Replay high-water marks are retained after descriptor expiry or local
//! removal. A host that needs restart-safe replay protection must persist the
//! exported snapshot atomically with its own durable state.

use std::collections::BTreeMap;

use crate::discovery::NodeKey;
use crate::self_reference::{RouteKind, RouteOffer, SignedSelfReference};

/// A verified self-reference plus a receiver-local lease deadline.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CachedSelfReference {
    pub signed: SignedSelfReference,
    pub received_at_tick: u64,
    pub expires_at_tick: u64,
}

/// Durable-state handoff. The host owns serialization, encryption, atomic
/// replacement, backup, and restoration policy.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ReferenceRegistrySnapshot {
    pub local_node: NodeKey,
    pub entries: BTreeMap<NodeKey, CachedSelfReference>,
    pub highest_sequence: BTreeMap<NodeKey, u64>,
}

/// Outcomes of ingesting a signed self-reference.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ReferenceIngestResult {
    Accepted,
    Duplicate,
    Stale,
    Expired,
    CapacityFull,
    InvalidSignature,
    InvalidIdentity,
}

/// Host-selected route kinds. This is a local policy filter, not proof that a
/// route is reachable or permission to use an endpoint.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RoutePolicy {
    pub lan: bool,
    pub direct_peer: bool,
    pub webrtc: bool,
    pub authorized_relay: bool,
    pub store_forward: bool,
}

impl RoutePolicy {
    pub const fn local_only() -> Self {
        Self {
            lan: true,
            direct_peer: true,
            webrtc: false,
            authorized_relay: false,
            store_forward: true,
        }
    }

    pub const fn all_authorized_kinds() -> Self {
        Self {
            lan: true,
            direct_peer: true,
            webrtc: true,
            authorized_relay: true,
            store_forward: true,
        }
    }

    fn permits(self, kind: RouteKind) -> bool {
        match kind {
            RouteKind::Lan => self.lan,
            RouteKind::DirectPeer => self.direct_peer,
            RouteKind::WebRtc => self.webrtc,
            RouteKind::AuthorizedRelay => self.authorized_relay,
            RouteKind::StoreForward => self.store_forward,
        }
    }
}

/// Bounded receiver-side self-reference registry.
#[derive(Debug, Clone)]
pub struct ReferenceRegistry {
    local_node: NodeKey,
    max_entries: usize,
    entries: BTreeMap<NodeKey, CachedSelfReference>,
    highest_sequence: BTreeMap<NodeKey, u64>,
}

impl ReferenceRegistry {
    pub fn new(local_node: NodeKey, max_entries: usize) -> Self {
        Self {
            local_node,
            max_entries,
            entries: BTreeMap::new(),
            highest_sequence: BTreeMap::new(),
        }
    }

    /// Restore a host-persisted snapshot. Every descriptor is re-verified and
    /// cross-checked against its map key before state is accepted.
    pub fn restore(
        snapshot: ReferenceRegistrySnapshot,
        max_entries: usize,
    ) -> Result<Self, ReferenceIngestResult> {
        if snapshot.entries.len() > max_entries || snapshot.highest_sequence.len() > max_entries {
            return Err(ReferenceIngestResult::CapacityFull);
        }
        for (identity, cached) in &snapshot.entries {
            cached
                .signed
                .verify()
                .map_err(|_| ReferenceIngestResult::InvalidSignature)?;
            if *identity != cached.signed.descriptor.subject
                || *identity == snapshot.local_node
                || cached.signed.descriptor.sequence
                    > *snapshot.highest_sequence.get(identity).unwrap_or(&0)
                || cached.expires_at_tick <= cached.received_at_tick
            {
                return Err(ReferenceIngestResult::InvalidIdentity);
            }
        }
        Ok(Self {
            local_node: snapshot.local_node,
            max_entries,
            entries: snapshot.entries,
            highest_sequence: snapshot.highest_sequence,
        })
    }

    pub fn snapshot(&self) -> ReferenceRegistrySnapshot {
        ReferenceRegistrySnapshot {
            local_node: self.local_node,
            entries: self.entries.clone(),
            highest_sequence: self.highest_sequence.clone(),
        }
    }

    /// Admit a signed descriptor using only receiver-local monotonic time.
    pub fn ingest(
        &mut self,
        signed: SignedSelfReference,
        received_at_tick: u64,
    ) -> ReferenceIngestResult {
        if signed.verify().is_err() {
            return ReferenceIngestResult::InvalidSignature;
        }
        let identity = signed.descriptor.subject;
        if identity == self.local_node {
            return ReferenceIngestResult::InvalidIdentity;
        }
        let sequence = signed.descriptor.sequence;
        if let Some(highest) = self.highest_sequence.get(&identity) {
            if sequence < *highest {
                return ReferenceIngestResult::Stale;
            }
            if sequence == *highest {
                return ReferenceIngestResult::Duplicate;
            }
        } else if self.highest_sequence.len() >= self.max_entries {
            return ReferenceIngestResult::CapacityFull;
        }

        if let Some(current) = self.entries.get(&identity) {
            if received_at_tick < current.expires_at_tick
                && sequence <= current.signed.descriptor.sequence
            {
                return if sequence == current.signed.descriptor.sequence {
                    ReferenceIngestResult::Duplicate
                } else {
                    ReferenceIngestResult::Stale
                };
            }
        }

        if !self.entries.contains_key(&identity) && self.entries.len() >= self.max_entries {
            return ReferenceIngestResult::CapacityFull;
        }

        let expires_at_tick =
            received_at_tick.saturating_add(u64::from(signed.descriptor.lease_ticks));
        if expires_at_tick <= received_at_tick {
            return ReferenceIngestResult::Expired;
        }

        self.highest_sequence.insert(identity, sequence);
        self.entries.insert(
            identity,
            CachedSelfReference {
                signed,
                received_at_tick,
                expires_at_tick,
            },
        );
        ReferenceIngestResult::Accepted
    }

    /// Return currently leased route offers allowed by host policy.
    /// The caller must still resolve and authorize each opaque route ID.
    pub fn routes_for(
        &self,
        identity: NodeKey,
        now_tick: u64,
        policy: RoutePolicy,
    ) -> Vec<RouteOffer> {
        self.entries
            .get(&identity)
            .filter(|entry| now_tick < entry.expires_at_tick)
            .map(|entry| {
                entry
                    .signed
                    .descriptor
                    .routes
                    .iter()
                    .copied()
                    .filter(|route| {
                        policy.permits(route.kind)
                            && now_tick
                                < entry
                                    .received_at_tick
                                    .saturating_add(u64::from(route.lease_ticks))
                    })
                    .collect()
            })
            .unwrap_or_default()
    }

    /// Expire descriptors but retain replay high-water marks.
    pub fn expire(&mut self, now_tick: u64) -> usize {
        let before = self.entries.len();
        self.entries
            .retain(|_, entry| now_tick < entry.expires_at_tick);
        before - self.entries.len()
    }

    /// Remove a cached descriptor without permitting old sequences to return.
    pub fn remove_cached(&mut self, identity: NodeKey) -> bool {
        self.entries.remove(&identity).is_some()
    }

    pub fn get(&self, identity: NodeKey, now_tick: u64) -> Option<&CachedSelfReference> {
        self.entries
            .get(&identity)
            .filter(|entry| now_tick < entry.expires_at_tick)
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
    use crate::self_reference::{RouteKind, SelfReferenceDescriptor};
    use ed25519_dalek::SigningKey;

    fn signed(seed: u8, sequence: u64, route_kind: RouteKind) -> SignedSelfReference {
        let key = SigningKey::from_bytes(&[seed; 32]);
        let subject = node_key_from_public_key(&key.verifying_key().to_bytes());
        SignedSelfReference::sign(
            SelfReferenceDescriptor {
                subject,
                sequence,
                lease_ticks: 100,
                capabilities: vec![1, 2],
                routes: vec![RouteOffer {
                    route_id: [seed; 16],
                    kind: route_kind,
                    lease_ticks: 50,
                    max_payload_bytes: 2048,
                }],
            },
            &key,
        )
        .unwrap()
    }

    #[test]
    fn stable_identity_updates_routes_and_sequences() {
        let mut registry = ReferenceRegistry::new(NodeKey([1; 16]), 4);
        let first = signed(7, 1, RouteKind::Lan);
        let identity = first.descriptor.subject;
        assert_eq!(registry.ingest(first, 10), ReferenceIngestResult::Accepted);
        assert_eq!(
            registry
                .routes_for(identity, 20, RoutePolicy::local_only())
                .len(),
            1
        );
        assert_eq!(
            registry.ingest(signed(7, 2, RouteKind::WebRtc), 30),
            ReferenceIngestResult::Accepted
        );
        assert_eq!(
            registry
                .routes_for(identity, 40, RoutePolicy::local_only())
                .len(),
            0
        );
        assert_eq!(
            registry
                .routes_for(identity, 40, RoutePolicy::all_authorized_kinds())
                .len(),
            1
        );
    }

    #[test]
    fn expiry_and_removal_do_not_erase_replay_protection() {
        let mut registry = ReferenceRegistry::new(NodeKey([1; 16]), 4);
        let first = signed(8, 4, RouteKind::Lan);
        let identity = first.descriptor.subject;
        assert_eq!(registry.ingest(first, 10), ReferenceIngestResult::Accepted);
        assert_eq!(registry.expire(110), 1);
        assert_eq!(
            registry.ingest(signed(8, 4, RouteKind::Lan), 111),
            ReferenceIngestResult::Duplicate
        );
        assert_eq!(
            registry.ingest(signed(8, 3, RouteKind::Lan), 111),
            ReferenceIngestResult::Stale
        );
        assert_eq!(
            registry.ingest(signed(8, 5, RouteKind::Lan), 111),
            ReferenceIngestResult::Accepted
        );
        assert!(registry.remove_cached(identity));
        assert_eq!(
            registry.ingest(signed(8, 5, RouteKind::Lan), 112),
            ReferenceIngestResult::Duplicate
        );
    }

    #[test]
    fn snapshot_round_trip_reverifies_signed_records() {
        let mut registry = ReferenceRegistry::new(NodeKey([1; 16]), 4);
        assert_eq!(
            registry.ingest(signed(9, 1, RouteKind::StoreForward), 5),
            ReferenceIngestResult::Accepted
        );
        let snapshot = registry.snapshot();
        let restored = ReferenceRegistry::restore(snapshot, 4).unwrap();
        assert_eq!(restored.len(), 1);
        assert_eq!(
            restored
                .routes_for(
                    signed(9, 1, RouteKind::StoreForward).descriptor.subject,
                    6,
                    RoutePolicy::local_only()
                )
                .len(),
            1
        );
    }

    #[test]
    fn rejects_local_identity_and_route_policy_filters_transport() {
        let descriptor = signed(10, 1, RouteKind::AuthorizedRelay);
        let identity = descriptor.descriptor.subject;
        let mut registry = ReferenceRegistry::new(identity, 4);
        assert_eq!(
            registry.ingest(descriptor, 1),
            ReferenceIngestResult::InvalidIdentity
        );

        let mut registry = ReferenceRegistry::new(NodeKey([1; 16]), 4);
        assert_eq!(
            registry.ingest(signed(11, 1, RouteKind::AuthorizedRelay), 1),
            ReferenceIngestResult::Accepted
        );
        assert!(registry
            .routes_for(identity, 2, RoutePolicy::local_only())
            .is_empty());
    }
}
