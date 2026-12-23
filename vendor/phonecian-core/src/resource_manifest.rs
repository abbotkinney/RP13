//! Signed, portable resource manifests for Phonecian Oscar.
//!
//! A manifest describes an immutable object and bounded opaque storage handles.
//! It never contains URLs, credentials, encryption keys, or transport commands.
//! The host resolves each handle through an installed provider and separately
//! authorizes every read/write. Public objects may use public points; encrypted
//! objects may use encrypted points only. No visibility downgrade is possible.

use ed25519_dalek::{Signature, Signer, SigningKey, VerifyingKey};
use sha2::{Digest, Sha256};

use crate::authenticated_discovery::node_key_from_public_key;
use crate::discovery::NodeKey;
use crate::reference_loop::ReferenceVisibility;
use crate::reference_policy::PointClass;

const DOMAIN: &[u8] = b"PHONECIAN-OSCAR-RESOURCE-MANIFEST-V1";
const MAX_LOCATORS: usize = 8;
const MAX_LEASE_TICKS: u32 = 86_400;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
#[repr(u8)]
pub enum StorageProvider {
    LocalObjectStore = 1,
    PeerCache = 2,
    Ipfs = 3,
    PinningService = 4,
    CloudObjectStore = 5,
    RemovableMedia = 6,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ResourceLocator {
    /// Opaque provider-local handle. It is not a URL or access token.
    pub locator_id: [u8; 32],
    pub provider: StorageProvider,
    pub point_class: PointClass,
    /// Receiver-local lease duration after the manifest is accepted.
    pub lease_ticks: u32,
    /// Lower values are preferred, subject to host policy and availability.
    pub preference: u8,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ResourceManifest {
    pub object_id: [u8; 32],
    pub visibility: ReferenceVisibility,
    pub size_bytes: u64,
    pub sequence: u64,
    pub lease_ticks: u32,
    pub locators: Vec<ResourceLocator>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SignedResourceManifest {
    pub manifest: ResourceManifest,
    pub public_key: [u8; 32],
    pub signature: [u8; 64],
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ManifestError {
    InvalidObject,
    InvalidLeaseOrSequence,
    InvalidLocators,
    VisibilityMismatch,
    IdentityMismatch,
    InvalidPublicKey,
    InvalidSignature,
}

impl ResourceManifest {
    pub fn validate(&self) -> Result<(), ManifestError> {
        if self.object_id == [0; 32] || self.size_bytes == 0 {
            return Err(ManifestError::InvalidObject);
        }
        if self.sequence == 0 || self.lease_ticks == 0 || self.lease_ticks > MAX_LEASE_TICKS {
            return Err(ManifestError::InvalidLeaseOrSequence);
        }
        match self.visibility {
            ReferenceVisibility::Public { content_digest } if content_digest == [0; 32] => {
                return Err(ManifestError::InvalidObject);
            }
            ReferenceVisibility::Encrypted {
                key_id,
                ciphertext_digest,
            } if key_id == [0; 16] || ciphertext_digest == [0; 32] => {
                return Err(ManifestError::InvalidObject);
            }
            _ => {}
        }
        if self.locators.is_empty()
            || self.locators.len() > MAX_LOCATORS
            || self.locators.iter().any(|locator| {
                locator.locator_id == [0; 32]
                    || locator.lease_ticks == 0
                    || locator.lease_ticks > self.lease_ticks
            })
            || self.locators.windows(2).any(|pair| {
                (pair[0].preference, pair[0].provider, pair[0].locator_id)
                    >= (pair[1].preference, pair[1].provider, pair[1].locator_id)
            })
        {
            return Err(ManifestError::InvalidLocators);
        }
        let required = match self.visibility {
            ReferenceVisibility::Public { .. } => PointClass::Public,
            ReferenceVisibility::Encrypted { .. } => PointClass::Encrypted,
        };
        if self
            .locators
            .iter()
            .any(|locator| locator.point_class != required)
        {
            return Err(ManifestError::VisibilityMismatch);
        }
        Ok(())
    }
}

impl SignedResourceManifest {
    pub fn sign(
        manifest: ResourceManifest,
        signing_key: &SigningKey,
    ) -> Result<Self, ManifestError> {
        manifest.validate()?;
        let public_key = signing_key.verifying_key().to_bytes();
        let subject = node_key_from_public_key(&public_key);
        let signature = signing_key
            .sign(&canonical_bytes(subject, &manifest))
            .to_bytes();
        Ok(Self {
            manifest,
            public_key,
            signature,
        })
    }

    pub fn subject(&self) -> NodeKey {
        node_key_from_public_key(&self.public_key)
    }

    pub fn verify(&self) -> Result<(), ManifestError> {
        self.manifest.validate()?;
        let key = VerifyingKey::from_bytes(&self.public_key)
            .map_err(|_| ManifestError::InvalidPublicKey)?;
        if key.is_weak() {
            return Err(ManifestError::InvalidPublicKey);
        }
        let signature = Signature::from_bytes(&self.signature);
        key.verify_strict(&canonical_bytes(self.subject(), &self.manifest), &signature)
            .map_err(|_| ManifestError::InvalidSignature)
    }

    pub fn digest(&self) -> Result<[u8; 32], ManifestError> {
        self.verify()?;
        let mut bytes = canonical_bytes(self.subject(), &self.manifest);
        bytes.extend_from_slice(&self.public_key);
        bytes.extend_from_slice(&self.signature);
        let digest = Sha256::digest(bytes);
        let mut output = [0; 32];
        output.copy_from_slice(&digest);
        Ok(output)
    }
}

fn canonical_bytes(subject: NodeKey, manifest: &ResourceManifest) -> Vec<u8> {
    let mut bytes = Vec::with_capacity(160 + manifest.locators.len() * 47);
    bytes.extend_from_slice(DOMAIN);
    bytes.extend_from_slice(&subject.0);
    bytes.extend_from_slice(&manifest.object_id);
    match manifest.visibility {
        ReferenceVisibility::Public { content_digest } => {
            bytes.push(1);
            bytes.extend_from_slice(&content_digest);
        }
        ReferenceVisibility::Encrypted {
            key_id,
            ciphertext_digest,
        } => {
            bytes.push(2);
            bytes.extend_from_slice(&key_id);
            bytes.extend_from_slice(&ciphertext_digest);
        }
    }
    bytes.extend_from_slice(&manifest.size_bytes.to_le_bytes());
    bytes.extend_from_slice(&manifest.sequence.to_le_bytes());
    bytes.extend_from_slice(&manifest.lease_ticks.to_le_bytes());
    bytes.push(manifest.locators.len() as u8);
    for locator in &manifest.locators {
        bytes.extend_from_slice(&locator.locator_id);
        bytes.push(locator.provider as u8);
        bytes.push(locator.point_class as u8);
        bytes.extend_from_slice(&locator.lease_ticks.to_le_bytes());
        bytes.push(locator.preference);
    }
    bytes
}

#[cfg(test)]
mod tests {
    use super::*;

    fn public_manifest() -> ResourceManifest {
        ResourceManifest {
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
                    lease_ticks: 300,
                    preference: 1,
                },
            ],
        }
    }

    #[test]
    fn signs_verifies_and_digests_portable_public_manifest() {
        let key = SigningKey::from_bytes(&[31; 32]);
        let signed = SignedResourceManifest::sign(public_manifest(), &key).unwrap();
        assert!(signed.verify().is_ok());
        assert_ne!(signed.digest().unwrap(), [0; 32]);
    }

    #[test]
    fn rejects_public_manifest_pointing_to_encrypted_locator() {
        let mut manifest = public_manifest();
        manifest.locators[0].point_class = PointClass::Encrypted;
        assert_eq!(manifest.validate(), Err(ManifestError::VisibilityMismatch));
    }

    #[test]
    fn rejects_encrypted_manifest_with_public_locator() {
        let mut manifest = public_manifest();
        manifest.visibility = ReferenceVisibility::Encrypted {
            key_id: [8; 16],
            ciphertext_digest: [9; 32],
        };
        assert_eq!(manifest.validate(), Err(ManifestError::VisibilityMismatch));
    }

    #[test]
    fn signature_covers_every_locator_and_visibility_field() {
        let key = SigningKey::from_bytes(&[32; 32]);
        let mut signed = SignedResourceManifest::sign(public_manifest(), &key).unwrap();
        signed.manifest.locators[1].locator_id = [7; 32];
        assert_eq!(signed.verify(), Err(ManifestError::InvalidSignature));
    }

    #[test]
    fn rejects_duplicate_or_unordered_locator_preferences() {
        let mut manifest = public_manifest();
        manifest.locators.swap(0, 1);
        assert_eq!(manifest.validate(), Err(ManifestError::InvalidLocators));
    }

    #[test]
    fn rejects_all_zero_public_key_and_signature() {
        let key = SigningKey::from_bytes(&[33; 32]);
        let mut signed = SignedResourceManifest::sign(public_manifest(), &key).unwrap();
        signed.public_key = [0; 32];
        signed.signature = [0; 64];
        assert_eq!(signed.verify(), Err(ManifestError::InvalidPublicKey));
    }

    #[test]
    fn rejects_all_zero_signature_with_valid_public_key() {
        let key = SigningKey::from_bytes(&[34; 32]);
        let mut signed = SignedResourceManifest::sign(public_manifest(), &key).unwrap();
        signed.signature = [0; 64];
        assert_eq!(signed.verify(), Err(ManifestError::InvalidSignature));
    }

    #[test]
    fn rejects_low_order_identity_public_key() {
        let key = SigningKey::from_bytes(&[35; 32]);
        let mut signed = SignedResourceManifest::sign(public_manifest(), &key).unwrap();
        signed.public_key = {
            let mut weak = [0; 32];
            weak[0] = 1;
            weak
        };
        signed.signature = [0; 64];
        assert_eq!(signed.verify(), Err(ManifestError::InvalidPublicKey));
    }
}
