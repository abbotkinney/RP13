//! Local route selection over authenticated Oscar self-references.
//!
//! The resolver matches signed opaque route IDs to host-installed route handles.
//! It never parses URLs, opens sockets, invokes transports, or grants authority.
//! A host must install only routes it owns and has independently authorized.

use crate::discovery::NodeKey;
use crate::reference_registry::ReferenceRegistry;
use crate::self_reference::{RouteKind, RouteOffer};

/// A route handle installed by the local host after its own authorization step.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct InstalledRoute {
    pub route_id: [u8; 16],
    pub kind: RouteKind,
    pub authorized: bool,
    pub available: bool,
    pub max_payload_bytes: u32,
}

/// A selected opaque handle. It is not a socket address or dial instruction.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RouteChoice {
    pub route_id: [u8; 16],
    pub kind: RouteKind,
    pub expires_at_tick: u64,
    pub max_payload_bytes: u32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RouteResolutionError {
    UnknownPeer,
    ExpiredPeerReference,
    NoAuthorizedRoute,
    PayloadTooLarge,
    InvalidPreference,
}

/// Select the first usable signed route in host preference order.
///
/// installed_routes is host-owned state. An offer from a peer cannot create
/// an installed route, authorize it, or make it available. The returned byte
/// budget is the minimum of the signed offer and local adapter limits.
pub fn resolve_route(
    registry: &ReferenceRegistry,
    peer: NodeKey,
    now_tick: u64,
    payload_bytes: u32,
    preference: &[RouteKind],
    installed_routes: &[InstalledRoute],
) -> Result<RouteChoice, RouteResolutionError> {
    if preference.is_empty()
        || preference
            .iter()
            .enumerate()
            .any(|(index, kind)| preference[..index].contains(kind))
    {
        return Err(RouteResolutionError::InvalidPreference);
    }

    let cached = registry.get(peer, now_tick).ok_or_else(|| {
        if registry.snapshot().entries.contains_key(&peer) {
            RouteResolutionError::ExpiredPeerReference
        } else {
            RouteResolutionError::UnknownPeer
        }
    })?;
    cached
        .signed
        .verify()
        .map_err(|_| RouteResolutionError::UnknownPeer)?;

    let mut saw_payload_limit = false;

    for kind in preference {
        for offer in &cached.signed.descriptor.routes {
            if offer.kind != *kind || now_tick >= route_expiry(cached.received_at_tick, offer) {
                continue;
            }
            for installed in installed_routes {
                if installed.route_id != offer.route_id || installed.kind != offer.kind {
                    continue;
                }
                if !installed.authorized || !installed.available {
                    continue;
                }
                let max_payload_bytes = offer.max_payload_bytes.min(installed.max_payload_bytes);
                if payload_bytes > max_payload_bytes {
                    saw_payload_limit = true;
                    continue;
                }
                return Ok(RouteChoice {
                    route_id: offer.route_id,
                    kind: offer.kind,
                    expires_at_tick: route_expiry(cached.received_at_tick, offer)
                        .min(cached.expires_at_tick),
                    max_payload_bytes,
                });
            }
        }
    }

    if saw_payload_limit {
        Err(RouteResolutionError::PayloadTooLarge)
    } else {
        Err(RouteResolutionError::NoAuthorizedRoute)
    }
}

fn route_expiry(received_at_tick: u64, offer: &RouteOffer) -> u64 {
    received_at_tick.saturating_add(u64::from(offer.lease_ticks))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::authenticated_discovery::node_key_from_public_key;
    use crate::reference_registry::{ReferenceIngestResult, ReferenceRegistry};
    use crate::self_reference::{RouteOffer, SelfReferenceDescriptor, SignedSelfReference};
    use ed25519_dalek::SigningKey;

    fn setup() -> (ReferenceRegistry, NodeKey) {
        let key = SigningKey::from_bytes(&[41; 32]);
        let peer = node_key_from_public_key(&key.verifying_key().to_bytes());
        let signed = SignedSelfReference::sign(
            SelfReferenceDescriptor {
                subject: peer,
                sequence: 1,
                lease_ticks: 100,
                capabilities: vec![1],
                routes: vec![
                    RouteOffer {
                        route_id: [1; 16],
                        kind: RouteKind::WebRtc,
                        lease_ticks: 50,
                        max_payload_bytes: 4096,
                    },
                    RouteOffer {
                        route_id: [2; 16],
                        kind: RouteKind::Lan,
                        lease_ticks: 80,
                        max_payload_bytes: 2048,
                    },
                ],
            },
            &key,
        )
        .unwrap();
        let mut registry = ReferenceRegistry::new(NodeKey([99; 16]), 4);
        assert_eq!(registry.ingest(signed, 10), ReferenceIngestResult::Accepted);
        (registry, peer)
    }

    #[test]
    fn selects_first_authorized_route_by_local_preference() {
        let (registry, peer) = setup();
        let installed = [
            InstalledRoute {
                route_id: [1; 16],
                kind: RouteKind::WebRtc,
                authorized: true,
                available: true,
                max_payload_bytes: 3000,
            },
            InstalledRoute {
                route_id: [2; 16],
                kind: RouteKind::Lan,
                authorized: true,
                available: true,
                max_payload_bytes: 1024,
            },
        ];
        let choice = resolve_route(
            &registry,
            peer,
            20,
            1500,
            &[RouteKind::Lan, RouteKind::WebRtc],
            &installed,
        )
        .unwrap();
        assert_eq!(choice.route_id, [1; 16]);
        assert_eq!(choice.kind, RouteKind::WebRtc);
        assert_eq!(choice.max_payload_bytes, 3000);
        assert_eq!(choice.expires_at_tick, 60);
    }

    #[test]
    fn peer_offer_cannot_install_or_authorize_a_route() {
        let (registry, peer) = setup();
        let installed = [InstalledRoute {
            route_id: [2; 16],
            kind: RouteKind::Lan,
            authorized: false,
            available: true,
            max_payload_bytes: 4096,
        }];
        assert_eq!(
            resolve_route(&registry, peer, 20, 100, &[RouteKind::Lan], &installed),
            Err(RouteResolutionError::NoAuthorizedRoute)
        );
    }

    #[test]
    fn route_selection_respects_availability_and_payload_limits() {
        let (registry, peer) = setup();
        let installed = [InstalledRoute {
            route_id: [2; 16],
            kind: RouteKind::Lan,
            authorized: true,
            available: true,
            max_payload_bytes: 512,
        }];
        assert_eq!(
            resolve_route(&registry, peer, 20, 600, &[RouteKind::Lan], &installed),
            Err(RouteResolutionError::PayloadTooLarge)
        );
        assert_eq!(
            resolve_route(
                &registry,
                peer,
                20,
                100,
                &[RouteKind::Lan, RouteKind::WebRtc],
                &[InstalledRoute {
                    available: false,
                    ..installed[0]
                }]
            ),
            Err(RouteResolutionError::NoAuthorizedRoute)
        );
    }

    #[test]
    fn expired_route_offer_is_not_selected() {
        let (registry, peer) = setup();
        let installed = [InstalledRoute {
            route_id: [1; 16],
            kind: RouteKind::WebRtc,
            authorized: true,
            available: true,
            max_payload_bytes: 4096,
        }];
        assert_eq!(
            resolve_route(&registry, peer, 61, 100, &[RouteKind::WebRtc], &installed),
            Err(RouteResolutionError::NoAuthorizedRoute)
        );
    }

    #[test]
    fn duplicate_preference_is_rejected() {
        let (registry, peer) = setup();
        assert_eq!(
            resolve_route(
                &registry,
                peer,
                20,
                100,
                &[RouteKind::Lan, RouteKind::Lan],
                &[]
            ),
            Err(RouteResolutionError::InvalidPreference)
        );
    }
}
