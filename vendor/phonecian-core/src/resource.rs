//! Resource budget model. The 16-bit wire encoding remains provisional.

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EnergyClass {
    Tiny,
    Low,
    Medium,
    High,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PriorityClass {
    Normal,
    Background,
    AntiStarvationRequest,
    Reserved,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ResourceBudget {
    pub max_bytes: u16,
    pub max_cpu_ms: u16,
    pub max_storage_seconds: u8,
    pub energy: EnergyClass,
    pub priority: PriorityClass,
    pub requires_relay: bool,
    pub store_forward: bool,
}

impl ResourceBudget {
    /// Local admission check; callers must also consult allocatable capacity and policy.
    pub fn fits_bytes(&self, requested_bytes: usize) -> bool {
        requested_bytes <= self.max_bytes as usize
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn byte_budget_is_enforced() {
        let b = ResourceBudget {
            max_bytes: 64,
            max_cpu_ms: 10,
            max_storage_seconds: 30,
            energy: EnergyClass::Low,
            priority: PriorityClass::Normal,
            requires_relay: false,
            store_forward: true,
        };
        assert!(b.fits_bytes(64));
        assert!(!b.fits_bytes(65));
    }
}
