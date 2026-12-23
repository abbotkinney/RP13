//! Evidence and delivery states must not be collapsed into one boolean.

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EvidenceKind {
    Observed,
    Reported,
    Inferred,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DeliveryState {
    Queued,
    Transmitted,
    LinkAcknowledged,
    ApplicationAcknowledged,
    EffectReported,
    EffectVerified,
}
