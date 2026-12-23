//! Fail-closed visibility classification for Oscar reference routing.
//!
//! This module does not perform encryption, decryption, lookup, or transport.
//! A successful classification is not permission to access data.

use crate::reference_loop::{DataReference, ReferenceVisibility};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PointClass {
    Public,
    Encrypted,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PayloadForm {
    Plaintext,
    Ciphertext { key_id: [u8; 16] },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum VisibilityError {
    InvalidReference,
    WrongPointClass,
    PlaintextOnEncryptedPoint,
    CiphertextOnPublicPoint,
    WrongEncryptionKey,
}

pub fn classify_reference(
    reference: &DataReference,
    payload: PayloadForm,
) -> Result<PointClass, VisibilityError> {
    if reference.object_id == [0; 32] {
        return Err(VisibilityError::InvalidReference);
    }

    match (reference.visibility, payload) {
        (ReferenceVisibility::Public { content_digest }, PayloadForm::Plaintext) => {
            if content_digest == [0; 32] {
                return Err(VisibilityError::InvalidReference);
            }
            Ok(PointClass::Public)
        }
        (ReferenceVisibility::Public { .. }, PayloadForm::Ciphertext { .. }) => {
            Err(VisibilityError::CiphertextOnPublicPoint)
        }
        (
            ReferenceVisibility::Encrypted {
                key_id,
                ciphertext_digest,
            },
            PayloadForm::Ciphertext { key_id: supplied },
        ) => {
            if key_id == [0; 16] || ciphertext_digest == [0; 32] {
                return Err(VisibilityError::InvalidReference);
            }
            if supplied != key_id {
                return Err(VisibilityError::WrongEncryptionKey);
            }
            Ok(PointClass::Encrypted)
        }
        (ReferenceVisibility::Encrypted { .. }, PayloadForm::Plaintext) => {
            Err(VisibilityError::PlaintextOnEncryptedPoint)
        }
    }
}

pub fn authorize_point_class(
    required: PointClass,
    selected: PointClass,
) -> Result<(), VisibilityError> {
    if required == selected {
        Ok(())
    } else {
        Err(VisibilityError::WrongPointClass)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn public_ref() -> DataReference {
        DataReference {
            object_id: [1; 32],
            visibility: ReferenceVisibility::Public {
                content_digest: [2; 32],
            },
        }
    }

    fn encrypted_ref() -> DataReference {
        DataReference {
            object_id: [3; 32],
            visibility: ReferenceVisibility::Encrypted {
                key_id: [4; 16],
                ciphertext_digest: [5; 32],
            },
        }
    }

    #[test]
    fn public_and_encrypted_payloads_require_matching_points() {
        assert_eq!(
            classify_reference(&public_ref(), PayloadForm::Plaintext),
            Ok(PointClass::Public)
        );
        assert_eq!(
            classify_reference(
                &encrypted_ref(),
                PayloadForm::Ciphertext { key_id: [4; 16] }
            ),
            Ok(PointClass::Encrypted)
        );
        assert_eq!(
            authorize_point_class(PointClass::Encrypted, PointClass::Public),
            Err(VisibilityError::WrongPointClass)
        );
    }

    #[test]
    fn rejects_downgrade_wrong_key_and_invalid_metadata() {
        assert_eq!(
            classify_reference(&encrypted_ref(), PayloadForm::Plaintext),
            Err(VisibilityError::PlaintextOnEncryptedPoint)
        );
        assert_eq!(
            classify_reference(
                &encrypted_ref(),
                PayloadForm::Ciphertext { key_id: [9; 16] }
            ),
            Err(VisibilityError::WrongEncryptionKey)
        );
        assert_eq!(
            classify_reference(&public_ref(), PayloadForm::Ciphertext { key_id: [4; 16] }),
            Err(VisibilityError::CiphertextOnPublicPoint)
        );
        let mut invalid = public_ref();
        invalid.object_id = [0; 32];
        assert_eq!(
            classify_reference(&invalid, PayloadForm::Plaintext),
            Err(VisibilityError::InvalidReference)
        );
    }
}
