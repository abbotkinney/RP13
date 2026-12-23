//! Gateway mapping for Chirp Bridge message kinds and authenticated local blob services.
//! Chirp Bridge's 13-byte outer header remains distinct from RP13E's 13-byte inner frame.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u8)]
pub enum ChirpKind {
    Text = 1,
    Pointer = 2,
    Want = 3,
    Blob = 4,
    Gps = 5,
    BlobChunk = 6,
    Sync = 7,
    Print = 8,
    Sos = 9,
    Wiki = 10,
    MbTiles = 11,
    Crypto = 12,
    Telemetry = 13,
    Bulletin = 14,
    Tts = 15,
    Auth = 16,
    Game = 17,
}
impl ChirpKind {
    pub fn from_u8(v: u8) -> Option<Self> {
        Some(match v {
            1 => Self::Text,
            2 => Self::Pointer,
            3 => Self::Want,
            4 => Self::Blob,
            5 => Self::Gps,
            6 => Self::BlobChunk,
            7 => Self::Sync,
            8 => Self::Print,
            9 => Self::Sos,
            10 => Self::Wiki,
            11 => Self::MbTiles,
            12 => Self::Crypto,
            13 => Self::Telemetry,
            14 => Self::Bulletin,
            15 => Self::Tts,
            16 => Self::Auth,
            17 => Self::Game,
            _ => return None,
        })
    }
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ChirpEnvelope {
    pub kind: ChirpKind,
    pub source: u8,
    pub destination: u8,
    pub body: Vec<u8>,
    pub authenticated: bool,
    pub expires_at_ms: u64,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum GatewayAction {
    PublishText(Vec<u8>),
    ResolvePointer(Vec<u8>),
    FetchBlob(Vec<u8>),
    StoreBlob(Vec<u8>),
    PublishTelemetry(Vec<u8>),
    PublishBulletin(Vec<u8>),
    Presence(Vec<u8>),
    Reject(&'static str),
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ChirpError {
    HeaderTooShort,
    UnknownKind,
    Expired,
    Unauthenticated,
    PayloadTooLarge,
}
pub const CHIRP_OUTER_HEADER_BYTES: usize = 13;
pub const MAX_INLINE_GATEWAY_PAYLOAD: usize = 256;
pub fn classify(e: &ChirpEnvelope, now_ms: u64) -> Result<GatewayAction, ChirpError> {
    if e.expires_at_ms <= now_ms {
        return Err(ChirpError::Expired);
    }
    if e.body.len() > MAX_INLINE_GATEWAY_PAYLOAD {
        return Err(ChirpError::PayloadTooLarge);
    }
    let protected = matches!(
        e.kind,
        ChirpKind::Pointer
            | ChirpKind::Want
            | ChirpKind::Blob
            | ChirpKind::BlobChunk
            | ChirpKind::Sync
            | ChirpKind::MbTiles
            | ChirpKind::Crypto
            | ChirpKind::Auth
    );
    if protected && !e.authenticated {
        return Err(ChirpError::Unauthenticated);
    }
    Ok(match e.kind {
        ChirpKind::Text => GatewayAction::PublishText(e.body.clone()),
        ChirpKind::Pointer | ChirpKind::Want => GatewayAction::ResolvePointer(e.body.clone()),
        ChirpKind::Blob | ChirpKind::BlobChunk | ChirpKind::MbTiles => {
            GatewayAction::FetchBlob(e.body.clone())
        }
        ChirpKind::Sync => GatewayAction::StoreBlob(e.body.clone()),
        ChirpKind::Telemetry => GatewayAction::PublishTelemetry(e.body.clone()),
        ChirpKind::Bulletin | ChirpKind::Wiki | ChirpKind::Sos => {
            GatewayAction::PublishBulletin(e.body.clone())
        }
        ChirpKind::Gps => GatewayAction::Presence(e.body.clone()),
        ChirpKind::Print | ChirpKind::Tts | ChirpKind::Game => {
            GatewayAction::Reject("service handler not registered")
        }
        ChirpKind::Crypto | ChirpKind::Auth => {
            GatewayAction::Reject("identity service must handle protected control message")
        }
    })
}
pub trait ChirpDaemonClient {
    fn put_blob(&mut self, content_hash: &str, bytes: &[u8]) -> Result<(), String>;
    fn get_blob(&mut self, content_hash: &str) -> Result<Vec<u8>, String>;
    fn publish_event(&mut self, event_kind: &str, payload: &[u8]) -> Result<String, String>;
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ChirpResult {
    Event(String),
    Blob(Vec<u8>),
    Stored,
}
pub struct ChirpGateway<C: ChirpDaemonClient> {
    client: C,
}
impl<C: ChirpDaemonClient> ChirpGateway<C> {
    pub fn new(client: C) -> Self {
        Self { client }
    }
    pub fn execute(
        &mut self,
        action: GatewayAction,
        content_hash: Option<&str>,
    ) -> Result<ChirpResult, String> {
        match action {
            GatewayAction::PublishText(b) => self
                .client
                .publish_event("text", &b)
                .map(ChirpResult::Event),
            GatewayAction::PublishBulletin(b) => self
                .client
                .publish_event("bulletin", &b)
                .map(ChirpResult::Event),
            GatewayAction::PublishTelemetry(b) => self
                .client
                .publish_event("telemetry", &b)
                .map(ChirpResult::Event),
            GatewayAction::Presence(b) => self
                .client
                .publish_event("presence", &b)
                .map(ChirpResult::Event),
            GatewayAction::StoreBlob(b) => {
                let h = content_hash.ok_or("content hash required")?;
                self.client.put_blob(h, &b)?;
                Ok(ChirpResult::Stored)
            }
            GatewayAction::FetchBlob(_) => {
                let h = content_hash.ok_or("content hash required")?;
                self.client.get_blob(h).map(ChirpResult::Blob)
            }
            GatewayAction::ResolvePointer(b) => self
                .client
                .publish_event("pointer-resolve", &b)
                .map(ChirpResult::Event),
            GatewayAction::Reject(r) => Err(r.to_string()),
        }
    }
    pub fn into_inner(self) -> C {
        self.client
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn env(k: ChirpKind, a: bool) -> ChirpEnvelope {
        ChirpEnvelope {
            kind: k,
            source: 1,
            destination: 2,
            body: b"hi".to_vec(),
            authenticated: a,
            expires_at_ms: 5000,
        }
    }
    #[test]
    fn protected_blob_ops_require_auth() {
        assert_eq!(
            classify(&env(ChirpKind::Blob, false), 1000),
            Err(ChirpError::Unauthenticated)
        );
        assert!(classify(&env(ChirpKind::Blob, true), 1000).is_ok());
    }
    #[test]
    fn public_text_maps_to_local_event() {
        assert_eq!(
            classify(&env(ChirpKind::Text, false), 1000),
            Ok(GatewayAction::PublishText(b"hi".to_vec()))
        );
    }
    #[test]
    fn expired_messages_are_rejected() {
        assert_eq!(
            classify(&env(ChirpKind::Text, false), 5000),
            Err(ChirpError::Expired)
        );
    }
}
