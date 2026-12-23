//! Read-only spectrum/channel intelligence fed by gateway-reported hardware observations.
//! This is telemetry aggregation, not energy detection or channel-clear certification.
use std::collections::BTreeMap;
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ChannelObservation {
    pub interface_id: u32,
    pub transport: String,
    pub channel_id: String,
    pub channel_label: String,
    pub preset: String,
    pub observed_at_ms: u64,
    pub received_messages: u32,
    pub transmitted_messages: u32,
    pub airtime_us: u64,
    pub rssi_dbm: Option<i16>,
    pub snr_cdb: Option<i16>,
    pub source: String,
    pub confidence_permille: u16,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ChannelActivity {
    pub transport: String,
    pub channel_id: String,
    pub channel_label: String,
    pub preset: String,
    pub window_start_ms: u64,
    pub messages: u64,
    pub bytes: u64,
    pub airtime_us: u64,
    pub last_observed_at_ms: u64,
    pub observations: u64,
    pub rssi_dbm: Option<i16>,
    pub snr_cdb: Option<i16>,
    pub source: String,
    pub confidence_permille: u16,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ObservationError {
    MissingSource,
    MissingChannel,
    InvalidConfidence,
    StaleObservation,
}
#[derive(Debug, Default)]
pub struct SpectrumIntelligence {
    activity: BTreeMap<(String, String, String), ChannelActivity>,
    pub stale_after_ms: u64,
}
impl SpectrumIntelligence {
    pub fn new(stale_after_ms: u64) -> Self {
        Self {
            activity: BTreeMap::new(),
            stale_after_ms,
        }
    }
    pub fn observe(
        &mut self,
        o: ChannelObservation,
        now_ms: u64,
        payload_bytes: u64,
    ) -> Result<&ChannelActivity, ObservationError> {
        if o.source.trim().is_empty() {
            return Err(ObservationError::MissingSource);
        }
        if o.channel_id.trim().is_empty() {
            return Err(ObservationError::MissingChannel);
        }
        if o.confidence_permille > 1000 {
            return Err(ObservationError::InvalidConfidence);
        }
        if now_ms.saturating_sub(o.observed_at_ms) > self.stale_after_ms {
            return Err(ObservationError::StaleObservation);
        }
        let key = (o.transport.clone(), o.channel_id.clone(), o.preset.clone());
        let window = o.observed_at_ms / 60000 * 60000;
        let a = self.activity.entry(key).or_insert_with(|| ChannelActivity {
            transport: o.transport.clone(),
            channel_id: o.channel_id.clone(),
            channel_label: o.channel_label.clone(),
            preset: o.preset.clone(),
            window_start_ms: window,
            messages: 0,
            bytes: 0,
            airtime_us: 0,
            last_observed_at_ms: o.observed_at_ms,
            observations: 0,
            rssi_dbm: o.rssi_dbm,
            snr_cdb: o.snr_cdb,
            source: o.source.clone(),
            confidence_permille: o.confidence_permille,
        });
        if a.window_start_ms != window {
            a.window_start_ms = window;
            a.messages = 0;
            a.bytes = 0;
            a.airtime_us = 0;
            a.observations = 0;
        }
        a.messages = a
            .messages
            .saturating_add(o.received_messages as u64 + o.transmitted_messages as u64);
        a.bytes = a.bytes.saturating_add(payload_bytes);
        a.airtime_us = a.airtime_us.saturating_add(o.airtime_us);
        a.last_observed_at_ms = a.last_observed_at_ms.max(o.observed_at_ms);
        a.observations = a.observations.saturating_add(1);
        a.rssi_dbm = o.rssi_dbm.or(a.rssi_dbm);
        a.snr_cdb = o.snr_cdb.or(a.snr_cdb);
        a.source = o.source.clone();
        a.confidence_permille = o.confidence_permille;
        Ok(a)
    }
    pub fn busiest(&self, now: u64) -> Vec<&ChannelActivity> {
        let w = now / 60000 * 60000;
        let mut v: Vec<_> = self
            .activity
            .values()
            .filter(|a| a.window_start_ms == w)
            .collect();
        v.sort_by(|a, b| {
            b.messages
                .cmp(&a.messages)
                .then_with(|| b.bytes.cmp(&a.bytes))
                .then_with(|| a.channel_id.cmp(&b.channel_id))
        });
        v
    }
    /// RSSI/SNR and observed packet counts never prove a channel is idle or legally usable.
    pub fn can_certify_idle(&self, _channel: &str) -> bool {
        false
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn obs(t: u64, ch: &str, n: u32) -> ChannelObservation {
        ChannelObservation {
            interface_id: 1,
            transport: "meshtastic".into(),
            channel_id: ch.into(),
            channel_label: ch.into(),
            preset: "LONG_FAST".into(),
            observed_at_ms: t,
            received_messages: n,
            transmitted_messages: 0,
            airtime_us: 100,
            rssi_dbm: Some(-90),
            snr_cdb: Some(700),
            source: "gateway-metrics".into(),
            confidence_permille: 900,
        }
    }
    #[test]
    fn ranks_by_observed_activity() {
        let mut s = SpectrumIntelligence::new(30000);
        s.observe(obs(61000, "quiet", 1), 61000, 10).unwrap();
        s.observe(obs(62000, "busy", 5), 62000, 50).unwrap();
        assert_eq!(s.busiest(62001)[0].channel_id, "busy");
        assert!(!s.can_certify_idle("quiet"));
    }
    #[test]
    fn stale_data_is_rejected() {
        let mut s = SpectrumIntelligence::new(1000);
        assert_eq!(
            s.observe(obs(1, "x", 1), 5000, 10),
            Err(ObservationError::StaleObservation)
        );
    }
}
