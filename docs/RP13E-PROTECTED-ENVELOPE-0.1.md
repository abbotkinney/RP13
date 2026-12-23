# RP13E protected envelope v0.1 — experimental implementation

Status: implementation branch / security review required. Not ratified and not
approved for safety-critical deployment.

## Design

The original RP13 semantic frame remains exactly 13 bytes. The protected
profile wraps it in an outer authenticated envelope:

| Field | Bytes |
|---|---:|
| Profile marker (0xE1) | 1 |
| Key epoch (unsigned, big-endian) | 4 |
| Monotonic counter (unsigned, big-endian) | 8 |
| Encrypted RP13 frame | 13 |
| Optional encrypted MNP bridge byte | 0 or 1 |
| Poly1305 authentication tag | 16 |

Total wire length is 42 bytes without MNP and 43 bytes with MNP.

Cipher: IETF ChaCha20-Poly1305, using the 16-byte tag supplied by the AEAD.
Nonce: key_epoch_u32 || counter_u64. Associated data includes a domain
separator, profile marker, epoch, counter, sender ID, and receiver ID.

The key must be unique to a sender-to-receiver direction and pair. Both
endpoints must provision matching directional keys and reverse the endpoint
IDs consistently. Counter values begin at 1 and must never wrap. Rekey before
counter exhaustion. The epoch is bound into the nonce and associated data.

The optional MNP byte is encrypted with the RP13 frame, not appended outside
the authentication boundary.

## Replay handling

The adapter authenticates and decrypts before reserving a counter. The SQLite
replay store uses BEGIN IMMEDIATE and a single receiver/peer row to serialize
concurrent admissions. The unsigned 64-bit counter is stored as an 8-byte
big-endian BLOB because SQLite INTEGER is signed 64-bit. A strictly increasing
counter is required. A higher configured epoch resets the counter; lower
epochs are rejected.

Replay reservation happens before semantic admission. A cryptographically
valid but semantically invalid frame consumes its counter. This is intentional:
it prevents replay of the same authenticated envelope.

## Unified engine integration

Crypto-independent ProtectedSession and AuthenticatedFrame types live in
rp13_protected_types.py. The base engine imports only those types; it does not
load the cryptography package for ordinary RP13 v1 use. The concrete
ChaCha20-Poly1305 adapter lives in rp13_protected_profile.py.

RP13E admission returns a typed AuthenticatedFrame. UnifiedRP13Engine checks
that the authenticated peer and epoch match the trusted ProtectedSession,
and that identity-bearing RP13 operations and page ownership match the
authenticated peer. It then passes the unchanged inner RP13 frame into the
existing StateEngine. It does not create a second semantic state machine.

A protected peer's ProtectedSession requires RP13E, so selecting RP13 v1 is
rejected. Missing adapter, inactive session, invalid envelope, authentication
failure, and replay failure all fail closed.

## Important limitations

This is a working implementation prototype, not a production security claim.
It does not yet provide:
- a production credential enrollment, key derivation, rotation, revocation,
  or active-session invalidation service;
- a hardware-backed key store or secure provisioning workflow;
- a durable authoritative peer-policy/session resolver integrated with MNP;
- a cross-runtime implementation or independent cryptographic review;
- a formally ratified wire specification or interoperability vectors;
- production concurrency, crash-consistency, and physical-carrier qualification.

The application must supply a trusted ProtectedSession from its identity and
key-management layer. Do not construct it from untrusted frame metadata.
Do not expose a shared key in public configuration or logs.

The unprotected 13-byte RP13 v1 profile remains unauthenticated by design.
It must not be used for sensitive or safety-critical traffic.
