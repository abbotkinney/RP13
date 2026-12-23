//! R-LINK deterministic policy core.
//!
//! This crate is transport-independent. It does not implement a radio driver,
//! MAC, encryption, or the RP13 frame codec. UnifiedRP13Engine owns frame
//! interpretation and state admission; R-LINK owns bounded link policy and
//! adapter selection. One channel-access authority per physical interface is
//! enforced at adapter-registration time.

pub mod adapter;
pub mod adapters;
pub mod chirp_gateway;
pub mod compression;
pub mod learning;
pub mod reticulum;
pub mod spectrum;
pub mod spectrum_intelligence;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RouteMetrics {
    pub airtime_us: u64,
    pub latency_ms: u64,
    pub loss_ppm: u32,
    pub hops: u32,
    pub energy_mj: u64,
    pub congestion_ppm: u32,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RouteCandidate {
    pub destination_id: String,
    pub next_hop_id: String,
    pub transport_id: u16,
    pub interface_id: u32,
    pub observed_at_ms: u64,
    pub expires_at_ms: u64,
    pub mtu_bytes: u32,
    pub dictionary_id: Option<u32>,
    pub trusted: bool,
    pub revoked: bool,
    pub metrics: RouteMetrics,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RouteWeights {
    pub airtime: u64,
    pub latency: u64,
    pub loss: u64,
    pub hops: u64,
    pub energy: u64,
    pub congestion: u64,
}

impl Default for RouteWeights {
    fn default() -> Self {
        Self {
            airtime: 300,
            latency: 150,
            loss: 250,
            hops: 100,
            energy: 100,
            congestion: 100,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RoutePolicy {
    pub max_age_ms: u64,
    pub max_hops: u32,
    pub weights: RouteWeights,
}

impl Default for RoutePolicy {
    fn default() -> Self {
        Self {
            max_age_ms: 120_000,
            max_hops: 16,
            weights: RouteWeights::default(),
        }
    }
}

fn normalized(value: u64, scale: u64) -> u64 {
    if scale == 0 {
        return 1_000;
    }
    value.min(scale).saturating_mul(1_000) / scale
}

/// Lower scores are preferred. All arithmetic is integer/fixed-point so
/// different runtimes can reproduce the same route choice.
pub fn route_score(metrics: RouteMetrics, weights: RouteWeights) -> u64 {
    let parts = [
        (normalized(metrics.airtime_us, 1_000_000), weights.airtime),
        (normalized(metrics.latency_ms, 10_000), weights.latency),
        (normalized(metrics.loss_ppm as u64, 1_000_000), weights.loss),
        (normalized(metrics.hops as u64, 16), weights.hops),
        (normalized(metrics.energy_mj, 100_000), weights.energy),
        (
            normalized(metrics.congestion_ppm as u64, 1_000_000),
            weights.congestion,
        ),
    ];
    parts.iter().fold(0u64, |sum, (value, weight)| {
        sum.saturating_add(value.saturating_mul(*weight) / 1_000)
    })
}

/// Selects the best eligible route. A route is never eligible merely because a
/// reverse pointer exists: it must be fresh, trusted, unrevoked, large enough
/// for this packet, and dictionary-compatible when compression requires it.
pub fn select_route(
    candidates: &[RouteCandidate],
    now_ms: u64,
    required_payload_bytes: u32,
    required_dictionary_id: Option<u32>,
    policy: RoutePolicy,
) -> Option<&RouteCandidate> {
    candidates
        .iter()
        .filter(|r| !r.destination_id.is_empty())
        .filter(|r| r.trusted && !r.revoked)
        .filter(|r| r.expires_at_ms > now_ms)
        .filter(|r| now_ms.saturating_sub(r.observed_at_ms) <= policy.max_age_ms)
        .filter(|r| r.metrics.hops <= policy.max_hops)
        .filter(|r| r.mtu_bytes >= required_payload_bytes)
        .filter(|r| match required_dictionary_id {
            Some(id) => r.dictionary_id == Some(id),
            None => true,
        })
        .min_by(|a, b| {
            route_score(a.metrics, policy.weights)
                .cmp(&route_score(b.metrics, policy.weights))
                .then_with(|| b.observed_at_ms.cmp(&a.observed_at_ms))
                .then_with(|| a.next_hop_id.cmp(&b.next_hop_id))
                .then_with(|| a.transport_id.cmp(&b.transport_id))
        })
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct EncodingCandidate {
    pub profile_id: u16,
    pub encoded_len: u32,
    pub dictionary_id: Option<u32>,
    pub wire_eligible: bool,
}

/// Choose the smallest wire-eligible encoding that fits the transport MTU.
/// GPU analysis profiles are deliberately marked non-wire-eligible.
pub fn choose_encoding(
    candidates: &[EncodingCandidate],
    mtu_bytes: u32,
    required_dictionary_id: Option<u32>,
) -> Option<&EncodingCandidate> {
    candidates
        .iter()
        .filter(|c| c.wire_eligible && c.encoded_len <= mtu_bytes)
        .filter(|c| match required_dictionary_id {
            Some(id) => c.dictionary_id == Some(id),
            None => true,
        })
        .min_by_key(|c| (c.encoded_len, c.profile_id))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn route(next: &str, transport: u16, airtime: u64, mtu: u32) -> RouteCandidate {
        RouteCandidate {
            destination_id: "dest-A".into(),
            next_hop_id: next.into(),
            transport_id: transport,
            interface_id: transport as u32,
            observed_at_ms: 9_900,
            expires_at_ms: 20_000,
            mtu_bytes: mtu,
            dictionary_id: Some(7),
            trusted: true,
            revoked: false,
            metrics: RouteMetrics {
                airtime_us: airtime,
                latency_ms: 100,
                loss_ppm: 10_000,
                hops: 2,
                energy_mj: 10,
                congestion_ppm: 20_000,
            },
        }
    }

    #[test]
    fn selects_lowest_cost_eligible_route() {
        let routes = vec![
            route("node-b", 2, 500_000, 200),
            route("node-a", 1, 100_000, 200),
        ];
        let chosen = select_route(&routes, 10_000, 100, Some(7), RoutePolicy::default()).unwrap();
        assert_eq!(chosen.next_hop_id, "node-a");
    }

    #[test]
    fn stale_untrusted_revoked_mtu_and_dictionary_mismatch_are_excluded() {
        let mut stale = route("stale", 1, 1, 200);
        stale.observed_at_ms = 1;
        let mut untrusted = route("untrusted", 2, 1, 200);
        untrusted.trusted = false;
        let mut revoked = route("revoked", 3, 1, 200);
        revoked.revoked = true;
        let too_small = route("small-mtu", 4, 1, 32);
        let wrong_dict = route("wrong-dict", 5, 1, 200);
        let routes = vec![stale, untrusted, revoked, too_small, wrong_dict];
        assert!(select_route(&routes, 10_000, 64, Some(8), RoutePolicy::default()).is_none());
    }

    #[test]
    fn gpu_advisory_candidate_is_never_selected_for_wire() {
        let candidates = [
            EncodingCandidate {
                profile_id: 4,
                encoded_len: 8,
                dictionary_id: None,
                wire_eligible: false,
            },
            EncodingCandidate {
                profile_id: 1,
                encoded_len: 14,
                dictionary_id: Some(7),
                wire_eligible: true,
            },
            EncodingCandidate {
                profile_id: 0,
                encoded_len: 20,
                dictionary_id: None,
                wire_eligible: true,
            },
        ];
        assert_eq!(
            choose_encoding(&candidates, 16, Some(7))
                .unwrap()
                .profile_id,
            1
        );
    }
}
