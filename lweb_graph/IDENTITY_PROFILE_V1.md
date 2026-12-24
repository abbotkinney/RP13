# RP13 L-Web Identity Profile v1.0

**Profile ID:** lweb-ed25519-v1  
**Cryptography:** Ed25519 signatures (RFC 8032), SHA-256 credential references.  
**Encoding:** fixed-order, length-prefixed binary transcripts; no JSON canonicalization or algorithm negotiation.

## Purpose

Bind an opaque L-Web participant PID to an Ed25519 subject public key through a credential signed by an explicitly trusted issuer. The participant proves possession of the matching private key by signing a fresh, single-use Graph challenge.

The Network Owner root issuer is configured out of band. Delegated issuer keys are trusted only when explicitly provisioned in the configured root hierarchy, with bounded namespaces and allowed profiles. A credential cannot declare its own issuer authority. Phonecian node identity, transport peer ID, resource publisher, human operator, session principal and L-Web PID remain distinct unless a separately verified binding exists.

## Cryptographic suite and encoding

- Ed25519 public key: 32 bytes; invalid curve points rejected.
- Ed25519 signature: 64 bytes.
- SHA-256 for content references.
- Text fields: non-empty UTF-8, maximum 1,024 bytes.
- Text encoding: 2-byte unsigned big-endian byte length followed by UTF-8 bytes.
- Times: whole Unix seconds encoded as unsigned 64-bit big-endian integers; API representation is RFC 3339 with timezone and no fractional seconds.
- Signatures: canonical unpadded base64url.
- Domain separation and version byte are mandatory.

## Credential

Required fields: proofProfile, issuerPid, namespace, participantPid, credentialId, subjectPublicKey, notBefore, expiresAt, issuerSignature, credentialRef. The authoritative registry supplies status; it must be ACTIVE. Status is not trusted as a self-asserted signed claim.

Credential signing transcript, in exact order:
1. ASCII bytes RP13-LWEB-IDENTITY-CREDENTIAL-V1 followed by NUL.
2. Version byte 0x01.
3. issuerPid, namespace, participantPid, credentialId, each length-prefixed as specified above.
4. 32-byte subjectPublicKey.
5. notBefore and expiresAt as unsigned 64-bit big-endian Unix seconds.
6. proofProfile as a length-prefixed UTF-8 value.

The issuer signs this transcript. credentialRef is lweb-cred-v1: plus lowercase hexadecimal SHA-256 of transcript concatenated with the 64-byte signature. Credential validity is at most 366 days. Renewal creates a new credential ID and reference.

### Owner registry JSON representation

When credentials are stored in the host's JSON identity snapshot,
`subjectPublicKey` is represented as exactly 64 lowercase hexadecimal
characters (32 bytes). `issuerSignature` remains canonical unpadded base64url,
and the registry's `status` field must be `ACTIVE`. The in-memory verifier
decodes `subjectPublicKey` to the 32-byte value used by the signing transcript.
The JSON registry key must exactly equal the credential's `credentialRef`.
Proof snapshot values use the exact string fields listed in the proof contract;
participant signatures remain canonical unpadded base64url.

## Proof of possession

The Graph issues a random challenge ID and nonce, bound to participant PID, Graph audience, purpose (lweb.graph.publish for publishing), issuedAt and expiresAt. Default challenge lifetime is 120 seconds. The participant signs a transcript containing, in order:
1. ASCII bytes RP13-LWEB-IDENTITY-POP-V1 followed by NUL.
2. Version byte 0x01.
3. challengeId, participantPid, credentialRef, audience, purpose and nonce, each length-prefixed.
4. issuedAt and expiresAt as unsigned 64-bit big-endian Unix seconds.
5. proofProfile as a length-prefixed UTF-8 value.

Proof lifetime is at most 300 seconds and must fit inside the server challenge lifetime. The verifier checks the signature against the subject key in the verified credential and atomically consumes the challenge. Unknown, expired, mismatched or replayed challenges are rejected.

## Trust, delegation and revocation

Deployment configuration supplies exactly one Network Owner root issuer PID and public key, issuer namespaces and allowed profile IDs, any explicitly provisioned delegated issuers and their parent links, credential/proof resolvers, an authoritative revocation checker, and a unique Graph audience. Delegation must be acyclic and terminate at the root. Unknown, orphaned, inactive, or out-of-namespace issuers are rejected.

The registry must return a definitive non-revoked result for each credential. Revoked, suspended, unknown, or unavailable status is a denial. Offline trust extension is not defined in v1.0. Expiry and revocation are checked on each admission.

## Implementation and operational provisioning

Implementation: lweb_graph/identity_profile_v1.py. Enforcement integration: lweb_graph/identity.py. Signing operations: issue_credential and create_proof. Tests use actual Ed25519 keypairs and signatures.

The issuer private key must be generated and held in an approved secret manager or hardware-backed key store. Only its public key belongs in protected verifier configuration. No production root key, participant credential, or private seed is generated or committed by this change. This profile defines authentication, not topic-write authorization; capability grants and policy decisions remain separate.
