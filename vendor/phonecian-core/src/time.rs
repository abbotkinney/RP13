//! Time metadata keeps causal order separate from estimated wall time.

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct LogicalTime(pub u64);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct MonotonicTick {
    pub boot_epoch: u64,
    pub ticks: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TimeSource {
    NetworkEstimate,
    Gps,
    RadioReference,
    Other,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct EstimatedTime {
    pub unix_millis: i64,
    pub uncertainty_millis: u32,
    pub source: TimeSource,
}
