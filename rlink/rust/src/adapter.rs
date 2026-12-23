//! Runtime adapter contract. The adapter wraps a transport; it does not
//! automatically own the radio's channel-access policy.

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AdapterCapabilities {
    pub transport_id: u16,
    pub interface_id: u32,
    pub channel_access_authority: String,
    pub adapter_is_channel_access_owner: bool,
    pub max_payload_bytes: u32,
    pub provides_link_ack: bool,
    pub provides_link_retry: bool,
    pub provides_duplicate_filter: bool,
    pub provides_fragmentation: bool,
    pub provides_route_selection: bool,
    pub provides_rssi_snr: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum AdapterError {
    MissingChannelAccessAuthority { interface_id: u32 },
    CompetingAuthorities { interface_id: u32 },
    MultipleOwnerAdapters { interface_id: u32 },
}

pub trait TransportAdapter {
    fn capabilities(&self) -> AdapterCapabilities;
    fn send_packet(&mut self, packet: &[u8]) -> Result<(), AdapterError>;
    fn receive_packet(&mut self, buffer: &mut [u8]) -> Result<usize, AdapterError>;
}

/// Verifies the adapter declarations before an interface is enabled.
/// A platform/firmware stack may be the authority even when no R-LINK adapter
/// claims ownership. At most one adapter may claim to be the authority.
pub fn validate_adapters(adapters: &[AdapterCapabilities]) -> Result<(), AdapterError> {
    let mut seen: Vec<(u32, String, usize)> = Vec::new();
    for caps in adapters.iter().filter(|c| c.max_payload_bytes > 0) {
        if caps.channel_access_authority.trim().is_empty() {
            return Err(AdapterError::MissingChannelAccessAuthority {
                interface_id: caps.interface_id,
            });
        }
        if let Some((_, authority, owners)) =
            seen.iter_mut().find(|(id, _, _)| *id == caps.interface_id)
        {
            if authority != &caps.channel_access_authority {
                return Err(AdapterError::CompetingAuthorities {
                    interface_id: caps.interface_id,
                });
            }
            if caps.adapter_is_channel_access_owner {
                *owners += 1;
            }
        } else {
            seen.push((
                caps.interface_id,
                caps.channel_access_authority.clone(),
                usize::from(caps.adapter_is_channel_access_owner),
            ));
        }
    }
    if let Some((interface_id, _, _)) = seen.iter().find(|(_, _, owners)| *owners > 1) {
        return Err(AdapterError::MultipleOwnerAdapters {
            interface_id: *interface_id,
        });
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn caps(owner: &str, claims_owner: bool) -> AdapterCapabilities {
        AdapterCapabilities {
            transport_id: 1,
            interface_id: 9,
            channel_access_authority: owner.into(),
            adapter_is_channel_access_owner: claims_owner,
            max_payload_bytes: 200,
            provides_link_ack: false,
            provides_link_retry: false,
            provides_duplicate_filter: true,
            provides_fragmentation: false,
            provides_route_selection: true,
            provides_rssi_snr: true,
        }
    }

    #[test]
    fn multiple_adapters_can_delegate_to_meshtastic() {
        assert!(validate_adapters(&[
            caps("meshtastic-firmware", false),
            caps("meshtastic-firmware", false)
        ])
        .is_ok());
    }

    #[test]
    fn competing_macs_are_rejected() {
        assert_eq!(
            validate_adapters(&[
                caps("meshtastic-firmware", false),
                caps("rlink-direct-mac", true)
            ]),
            Err(AdapterError::CompetingAuthorities { interface_id: 9 })
        );
    }

    #[test]
    fn duplicate_owner_claims_are_rejected() {
        assert_eq!(
            validate_adapters(&[
                caps("rlink-direct-mac", true),
                caps("rlink-direct-mac", true)
            ]),
            Err(AdapterError::MultipleOwnerAdapters { interface_id: 9 })
        );
    }
}
