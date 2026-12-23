//! RP13E atom/RPEX dictionary compatibility and deterministic wire-profile choice.
//! The existing table demo is not a normative binary dictionary.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct DictionaryIdentity {
    pub dictionary_id: u32,
    pub version: u16,
    pub atom_fingerprint: u64,
    pub expansion_fingerprint: u64,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct PeerDictionary {
    pub identity: DictionaryIdentity,
    pub profile_id: u16,
    pub available: bool,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CompressionChoice {
    pub profile_id: u16,
    pub dictionary_id: Option<u32>,
    pub use_raw: bool,
}
pub fn choose_profile(
    local: DictionaryIdentity,
    peer: Option<PeerDictionary>,
    mtu: u32,
    raw_len: u32,
    atom_len: u32,
    delta_len: u32,
) -> CompressionChoice {
    let Some(p) = peer else {
        return CompressionChoice {
            profile_id: 0,
            dictionary_id: None,
            use_raw: true,
        };
    };
    let same = p.available && p.identity == local;
    if same && atom_len <= mtu && atom_len < raw_len {
        return CompressionChoice {
            profile_id: 1,
            dictionary_id: Some(local.dictionary_id),
            use_raw: false,
        };
    }
    if same && p.profile_id == 2 && delta_len <= mtu && delta_len < raw_len {
        return CompressionChoice {
            profile_id: 2,
            dictionary_id: Some(local.dictionary_id),
            use_raw: false,
        };
    }
    CompressionChoice {
        profile_id: 0,
        dictionary_id: None,
        use_raw: true,
    }
}
pub const RP13_DEMO_ATOMS: &[(u16, &str)] = &[
    (1, "CLEAR_SKY"),
    (2, "MARINE_FOG"),
    (3, "SURF_4_6_FT"),
    (4, "GATEWAY_ONLINE"),
    (5, "TRAFFIC_HEAVY"),
];
pub const RP13_DEMO_EXPANSIONS: &[(u8, &str)] = &[(0, "COASTAL REPORT")];
pub fn demo_atom(id: u16) -> Option<&'static str> {
    RP13_DEMO_ATOMS
        .iter()
        .find(|(n, _)| *n == id)
        .map(|(_, v)| *v)
}
pub fn demo_expansion(id: u8) -> Option<&'static str> {
    RP13_DEMO_EXPANSIONS
        .iter()
        .find(|(n, _)| *n == id)
        .map(|(_, v)| *v)
}
#[cfg(test)]
mod tests {
    use super::*;
    fn local() -> DictionaryIdentity {
        DictionaryIdentity {
            dictionary_id: 1,
            version: 1,
            atom_fingerprint: 0x52504154,
            expansion_fingerprint: 0x52504558,
        }
    }
    #[test]
    fn mismatch_falls_back_to_raw() {
        let mut p = PeerDictionary {
            identity: local(),
            profile_id: 1,
            available: true,
        };
        p.identity.version = 2;
        assert!(choose_profile(local(), Some(p), 80, 30, 12, 10).use_raw);
    }
    #[test]
    fn compatible_atoms_selected() {
        let p = PeerDictionary {
            identity: local(),
            profile_id: 1,
            available: true,
        };
        assert_eq!(
            choose_profile(local(), Some(p), 80, 30, 12, 10).profile_id,
            1
        );
    }
    #[test]
    fn demo_table_lookup() {
        assert_eq!(demo_atom(4), Some("GATEWAY_ONLINE"));
        assert_eq!(demo_expansion(0), Some("COASTAL REPORT"));
    }
}
