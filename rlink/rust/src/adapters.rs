//! Normalized adapter boundary. Existing firmware/stacks own BLE, radio MAC, ACK/retry and channel access.
use crate::adapter::{AdapterCapabilities, AdapterError};
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct InboundEvent {
    pub transport_id: u16,
    pub interface_id: u32,
    pub source_id: String,
    pub destination_id: Option<String>,
    pub channel_id: String,
    pub channel_label: String,
    pub preset: String,
    pub received_at_ms: u64,
    pub payload: Vec<u8>,
    pub rssi_dbm: Option<i16>,
    pub snr_cdb: Option<i16>,
    pub delivery_receipt: bool,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OutboundRequest {
    pub destination_id: String,
    pub channel_id: String,
    pub payload: Vec<u8>,
    pub authorization_id: String,
    pub expires_at_ms: u64,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum BoundaryError {
    NotReady,
    Unauthorized,
    TooLarge,
    Unsupported,
    UnderlyingStack(String),
}
pub trait GatewayBoundary {
    fn capabilities(&self) -> AdapterCapabilities;
    fn receive_events(&mut self) -> Result<Vec<InboundEvent>, BoundaryError>;
    fn send_authorized(&mut self, request: OutboundRequest) -> Result<String, BoundaryError>;
}
pub const MESHTASTIC_BOUNDARY_SOURCE: &str = "venice-bridge:lora_link::node_link::NodeLink";
pub const MESHCORE_BOUNDARY_SOURCE: &str = "venice-bridge:lora_link::meshcore";
pub const RETICULUM_RNODE_BOUNDARY_SOURCE: &str = "Reticulum shared-instance/RNode interface";
pub const HAM_KISS_BOUNDARY_SOURCE: &str = "Venice Bridge KISS/AX.25 boundary";
pub trait PacketBoundary: Send {
    fn transport_id(&self) -> u16;
    fn interface_id(&self) -> u32;
    fn max_payload(&self) -> usize;
    fn channel_access_authority(&self) -> &'static str;
    fn send(
        &mut self,
        destination: &str,
        channel: &str,
        payload: &[u8],
    ) -> Result<String, BoundaryError>;
}
pub fn assert_single_mac_authority(a: &[AdapterCapabilities]) -> Result<(), AdapterError> {
    crate::adapter::validate_adapters(a)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn external_meshtastic_owner_is_accepted() {
        let c = AdapterCapabilities {
            transport_id: 1,
            interface_id: 4,
            channel_access_authority: "meshtastic-firmware".into(),
            adapter_is_channel_access_owner: false,
            max_payload_bytes: 200,
            provides_link_ack: true,
            provides_link_retry: true,
            provides_duplicate_filter: true,
            provides_fragmentation: false,
            provides_route_selection: false,
            provides_rssi_snr: true,
        };
        assert!(assert_single_mac_authority(&[c]).is_ok());
    }
}
