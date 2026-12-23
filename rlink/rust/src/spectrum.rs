//! Radio airtime estimation and a pluggable airtime governor.
//!
//! This module is policy-neutral: it estimates airtime from supplied modem
//! parameters. A caller must provide a verified regional/device profile.
//! It does not scan spectrum or decide whether a frequency is lawful.

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct LoRaAirtimeConfig {
    pub spreading_factor: u8,
    pub bandwidth_hz: u32,
    /// Coding-rate denominator: 5 means 4/5, 8 means 4/8.
    pub coding_rate_denominator: u8,
    pub preamble_symbols: u16,
    pub explicit_header: bool,
    pub crc_enabled: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AirtimeError {
    InvalidSpreadingFactor,
    InvalidBandwidth,
    InvalidCodingRate,
}

impl LoRaAirtimeConfig {
    /// Returns a conservative whole-packet airtime estimate in microseconds.
    pub fn estimate_airtime_us(self, payload_bytes: usize) -> Result<u64, AirtimeError> {
        if !(5..=12).contains(&self.spreading_factor) {
            return Err(AirtimeError::InvalidSpreadingFactor);
        }
        if self.bandwidth_hz == 0 {
            return Err(AirtimeError::InvalidBandwidth);
        }
        if !(5..=8).contains(&self.coding_rate_denominator) {
            return Err(AirtimeError::InvalidCodingRate);
        }

        let sf = self.spreading_factor as i64;
        let symbol_us = ((1u64 << self.spreading_factor) * 1_000_000u64) / self.bandwidth_hz as u64;
        let low_rate_optimization = symbol_us > 16_000;
        let de = if low_rate_optimization { 1i64 } else { 0i64 };
        let implicit_header = if self.explicit_header { 0i64 } else { 1i64 };
        let crc = if self.crc_enabled { 1i64 } else { 0i64 };
        let numerator = 8 * payload_bytes as i64 - 4 * sf + 28 + 16 * crc - 20 * implicit_header;
        let denominator = 4 * (sf - 2 * de);
        let blocks = if numerator <= 0 {
            0u64
        } else {
            (numerator as u64).div_ceil(denominator as u64)
        };
        let payload_symbols = 8u64 + blocks * self.coding_rate_denominator as u64;
        // Four quarter-symbols per full symbol plus the 4.25-symbol preamble tail.
        let total_quarter_symbols = self.preamble_symbols as u64 * 4 + 17 + payload_symbols * 4;
        let numerator_us = total_quarter_symbols
            .saturating_mul(1u64 << self.spreading_factor)
            .saturating_mul(1_000_000);
        let denominator_us = 4u64 * self.bandwidth_hz as u64;
        Ok(numerator_us.div_ceil(denominator_us))
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(usize)]
pub enum TrafficClass {
    Emergency = 0,
    Acknowledgement = 1,
    Status = 2,
    Chat = 3,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum GovernorError {
    InvalidDuty,
    InvalidShares,
    InvalidConfig,
}

/// Airtime governor for a direct-radio interface whose MAC is owned by R-LINK.
/// Do not instantiate this to compete with Meshtastic, LoRaWAN or Reticulum
/// scheduling. For those adapters, consume the underlying stack's own budget.
pub struct AirtimeGovernor {
    duty_ppm: u32,
    shares_permille: [u16; 4],
    tokens_us: [u64; 4],
    capacity_us: [u64; 4],
    last_ms: u64,
    max_single_airtime_us: Option<u64>,
}

impl AirtimeGovernor {
    pub fn new(
        duty_ppm: u32,
        shares_permille: [u16; 4],
        burst_window_ms: u64,
        now_ms: u64,
        max_single_airtime_us: Option<u64>,
    ) -> Result<Self, GovernorError> {
        if duty_ppm == 0 || duty_ppm > 1_000_000 {
            return Err(GovernorError::InvalidDuty);
        }
        if shares_permille.iter().map(|v| *v as u32).sum::<u32>() != 1_000 {
            return Err(GovernorError::InvalidShares);
        }
        let capacity_us = shares_permille.map(|share| {
            burst_window_ms
                .saturating_mul(1_000)
                .saturating_mul(duty_ppm as u64)
                .saturating_mul(share as u64)
                / 1_000_000
                / 1_000
        });
        Ok(Self {
            duty_ppm,
            shares_permille,
            tokens_us: capacity_us,
            capacity_us,
            last_ms: now_ms,
            max_single_airtime_us,
        })
    }

    fn refill(&mut self, now_ms: u64) {
        let elapsed_ms = now_ms.saturating_sub(self.last_ms);
        self.last_ms = self.last_ms.max(now_ms);
        for i in 0..4 {
            let earned = elapsed_ms
                .saturating_mul(1_000)
                .saturating_mul(self.duty_ppm as u64)
                .saturating_mul(self.shares_permille[i] as u64)
                / 1_000_000
                / 1_000;
            self.tokens_us[i] = self.tokens_us[i]
                .saturating_add(earned)
                .min(self.capacity_us[i]);
        }
    }

    /// Reserves airtime. False means defer/drop at the caller's discretion.
    /// Emergency may borrow unused reserves from lower-priority classes.
    pub fn reserve(&mut self, now_ms: u64, class: TrafficClass, airtime_us: u64) -> bool {
        self.refill(now_ms);
        if self
            .max_single_airtime_us
            .is_some_and(|limit| airtime_us > limit)
        {
            return false;
        }
        let index = class as usize;
        if self.tokens_us[index] >= airtime_us {
            self.tokens_us[index] -= airtime_us;
            return true;
        }
        if class != TrafficClass::Emergency {
            return false;
        }
        let shortage = airtime_us - self.tokens_us[index];
        let spare: u64 = self.tokens_us[1..].iter().sum();
        if spare < shortage {
            return false;
        }
        self.tokens_us[index] = 0;
        let mut remaining = shortage;
        for token in self.tokens_us[1..].iter_mut() {
            let take = (*token).min(remaining);
            *token -= take;
            remaining -= take;
        }
        true
    }

    pub fn remaining_us(&self, class: TrafficClass) -> u64 {
        self.tokens_us[class as usize]
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cfg(sf: u8, bw: u32) -> LoRaAirtimeConfig {
        LoRaAirtimeConfig {
            spreading_factor: sf,
            bandwidth_hz: bw,
            coding_rate_denominator: 5,
            preamble_symbols: 8,
            explicit_header: true,
            crc_enabled: true,
        }
    }

    #[test]
    fn airtime_estimates_match_venice_gate_reference_vectors() {
        assert!((cfg(9, 125_000).estimate_airtime_us(10).unwrap() as i64 - 144_400).abs() < 1_000);
        assert!((cfg(9, 125_000).estimate_airtime_us(21).unwrap() as i64 - 185_300).abs() < 1_000);
        assert!((cfg(7, 125_000).estimate_airtime_us(10).unwrap() as i64 - 41_000).abs() < 1_000);
    }

    #[test]
    fn half_bandwidth_roughly_doubles_airtime() {
        let a = cfg(9, 125_000).estimate_airtime_us(30).unwrap();
        let b = cfg(9, 62_500).estimate_airtime_us(30).unwrap();
        assert!(b > a * 19 / 10 && b < a * 21 / 10);
    }

    #[test]
    fn invalid_radio_parameters_are_rejected() {
        assert_eq!(
            cfg(4, 125_000).estimate_airtime_us(10),
            Err(AirtimeError::InvalidSpreadingFactor)
        );
        assert_eq!(
            cfg(9, 0).estimate_airtime_us(10),
            Err(AirtimeError::InvalidBandwidth)
        );
    }

    #[test]
    fn emergency_can_borrow_but_chat_cannot() {
        let mut g = AirtimeGovernor::new(10_000, [300, 100, 100, 500], 600_000, 0, None).unwrap();
        while g.reserve(0, TrafficClass::Chat, 1_000_000) {}
        assert!(!g.reserve(0, TrafficClass::Chat, 1_000_000));
        assert!(g.reserve(0, TrafficClass::Emergency, 2_000_000));
    }

    #[test]
    fn max_single_airtime_is_enforced() {
        let mut g =
            AirtimeGovernor::new(100_000, [300, 100, 100, 500], 600_000, 0, Some(400_000)).unwrap();
        assert!(!g.reserve(0, TrafficClass::Emergency, 400_001));
    }
}
