//! Host-authorized selection of resource-manifest replicas.
//!
//! This resolver never opens storage, interprets a URL, or grants access. It
//! matches signed opaque locator handles against provider adapters installed
//! and authorized by the local host. Every operation resolves again so stale
//! availability or revoked authorization cannot be reused as a capability.

use crate::reference_policy::PointClass;
use crate::resource_manifest::{ResourceLocator, SignedResourceManifest, StorageProvider};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ResourceOperation {
    Read,
    Write,
}

/// Host-owned adapter state. A remote manifest cannot create this record.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct InstalledProvider {
    pub locator_id: [u8; 32],
    pub provider: StorageProvider,
    pub point_class: PointClass,
    pub authorized: bool,
    pub available: bool,
    pub readable: bool,
    pub writable: bool,
    pub max_object_bytes: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ResourceChoice {
    pub locator_id: [u8; 32],
    pub provider: StorageProvider,
    pub point_class: PointClass,
    pub expires_at_tick: u64,
    pub max_object_bytes: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ResourceResolutionError {
    InvalidManifest,
    ExpiredManifest,
    NoAuthorizedProvider,
    ObjectTooLarge,
    NoProviderForOperation,
}

/// Resolve the first usable replica in signed manifest preference order.
/// Local provider state must be refreshed by the host before this call.
pub fn resolve_resource(
    signed: &SignedResourceManifest,
    received_at_tick: u64,
    now_tick: u64,
    operation: ResourceOperation,
    installed: &[InstalledProvider],
) -> Result<ResourceChoice, ResourceResolutionError> {
    signed
        .verify()
        .map_err(|_| ResourceResolutionError::InvalidManifest)?;

    let manifest_expiry = received_at_tick.saturating_add(u64::from(signed.manifest.lease_ticks));
    if now_tick >= manifest_expiry {
        return Err(ResourceResolutionError::ExpiredManifest);
    }

    let mut saw_matching_adapter = false;
    let mut saw_authorized_available = false;
    let mut saw_size_limit = false;

    for locator in &signed.manifest.locators {
        let locator_expiry = received_at_tick.saturating_add(u64::from(locator.lease_ticks));
        if now_tick >= locator_expiry {
            continue;
        }

        for provider in installed {
            if !matches_locator(locator, provider) {
                continue;
            }
            saw_matching_adapter = true;
            if !provider.authorized || !provider.available {
                continue;
            }
            saw_authorized_available = true;
            let operation_allowed = match operation {
                ResourceOperation::Read => provider.readable,
                ResourceOperation::Write => provider.writable,
            };
            if !operation_allowed {
                continue;
            }
            let max_object_bytes = provider.max_object_bytes;
            if signed.manifest.size_bytes > max_object_bytes {
                saw_size_limit = true;
                continue;
            }

            return Ok(ResourceChoice {
                locator_id: locator.locator_id,
                provider: locator.provider,
                point_class: locator.point_class,
                expires_at_tick: manifest_expiry.min(locator_expiry),
                max_object_bytes,
            });
        }
    }

    if saw_size_limit {
        Err(ResourceResolutionError::ObjectTooLarge)
    } else if saw_matching_adapter && !saw_authorized_available {
        Err(ResourceResolutionError::NoAuthorizedProvider)
    } else {
        Err(ResourceResolutionError::NoProviderForOperation)
    }
}

fn matches_locator(locator: &ResourceLocator, provider: &InstalledProvider) -> bool {
    locator.locator_id == provider.locator_id
        && locator.provider == provider.provider
        && locator.point_class == provider.point_class
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::reference_loop::ReferenceVisibility;
    use crate::resource_manifest::{ResourceLocator, ResourceManifest};
    use ed25519_dalek::SigningKey;

    fn signed_manifest() -> SignedResourceManifest {
        let manifest = ResourceManifest {
            object_id: [1; 32],
            visibility: ReferenceVisibility::Public {
                content_digest: [2; 32],
            },
            size_bytes: 4096,
            sequence: 1,
            lease_ticks: 600,
            locators: vec![
                ResourceLocator {
                    locator_id: [3; 32],
                    provider: StorageProvider::LocalObjectStore,
                    point_class: PointClass::Public,
                    lease_ticks: 300,
                    preference: 0,
                },
                ResourceLocator {
                    locator_id: [4; 32],
                    provider: StorageProvider::Ipfs,
                    point_class: PointClass::Public,
                    lease_ticks: 500,
                    preference: 1,
                },
            ],
        };
        SignedResourceManifest::sign(manifest, &SigningKey::from_bytes(&[31; 32])).unwrap()
    }

    fn installed(locator_id: [u8; 32], provider: StorageProvider) -> InstalledProvider {
        InstalledProvider {
            locator_id,
            provider,
            point_class: PointClass::Public,
            authorized: true,
            available: true,
            readable: true,
            writable: true,
            max_object_bytes: 8192,
        }
    }

    #[test]
    fn chooses_first_authorized_available_replica() {
        let signed = signed_manifest();
        let providers = [
            InstalledProvider {
                available: false,
                ..installed([3; 32], StorageProvider::LocalObjectStore)
            },
            installed([4; 32], StorageProvider::Ipfs),
        ];
        let choice =
            resolve_resource(&signed, 100, 120, ResourceOperation::Read, &providers).unwrap();
        assert_eq!(choice.locator_id, [4; 32]);
        assert_eq!(choice.provider, StorageProvider::Ipfs);
        assert_eq!(choice.expires_at_tick, 600);
    }

    #[test]
    fn unauthorized_or_uninstalled_locator_is_not_a_capability() {
        let signed = signed_manifest();
        let providers = [InstalledProvider {
            authorized: false,
            ..installed([3; 32], StorageProvider::LocalObjectStore)
        }];
        assert_eq!(
            resolve_resource(&signed, 100, 120, ResourceOperation::Read, &providers),
            Err(ResourceResolutionError::NoAuthorizedProvider)
        );
    }

    #[test]
    fn enforces_read_write_permissions_and_size_limits() {
        let signed = signed_manifest();
        let providers = [InstalledProvider {
            readable: false,
            writable: true,
            ..installed([3; 32], StorageProvider::LocalObjectStore)
        }];
        assert_eq!(
            resolve_resource(&signed, 100, 120, ResourceOperation::Read, &providers),
            Err(ResourceResolutionError::NoProviderForOperation)
        );
        let small = [InstalledProvider {
            max_object_bytes: 100,
            ..installed([3; 32], StorageProvider::LocalObjectStore)
        }];
        assert_eq!(
            resolve_resource(&signed, 100, 120, ResourceOperation::Read, &small),
            Err(ResourceResolutionError::ObjectTooLarge)
        );
    }

    #[test]
    fn rejects_expired_manifest_and_tampered_signature() {
        let signed = signed_manifest();
        assert_eq!(
            resolve_resource(&signed, 100, 700, ResourceOperation::Read, &[]),
            Err(ResourceResolutionError::ExpiredManifest)
        );
        let mut tampered = signed;
        tampered.manifest.size_bytes += 1;
        assert_eq!(
            resolve_resource(&tampered, 100, 120, ResourceOperation::Read, &[]),
            Err(ResourceResolutionError::InvalidManifest)
        );
    }

    #[test]
    fn never_matches_provider_with_different_visibility_class() {
        let signed = signed_manifest();
        let providers = [InstalledProvider {
            point_class: PointClass::Encrypted,
            ..installed([3; 32], StorageProvider::LocalObjectStore)
        }];
        assert_eq!(
            resolve_resource(&signed, 100, 120, ResourceOperation::Read, &providers),
            Err(ResourceResolutionError::NoProviderForOperation)
        );
    }
}
