> Archive status: Experimental RP13E supplement only; 24-bit tag and unimplemented encryption mode are not suitable for production security.
> This file is retained for project history and design continuity only. It is not
> a normative protocol specification or evidence of production readiness.

# RP-13E v2 — Authenticated Envelope Draft

Status: experimental supplement. This document does not modify RFC0001-DRAFT.md or the RP-13 v1 wire contract.

## 1. Fixed envelope

RP-13E v2 is exactly 19 octets:

| Offset | Size | Field |
|---:|---:|---|
| 0 | 1 | outer_hdr |
| 1 | 2 | ctr_u16, unsigned big-endian |
| 3 | 13 | inner_13B |
| 16 | 3 | tag_24 |

The inner frame remains exactly 13 octets. Its first byte MUST be version 00 with a recognized v1 opcode. The outer envelope version is 01. A receiver MUST NOT reinterpret a 13-byte v1 frame as RP-13E, accept a 19-byte RP-13E frame as v1, strip an invalid envelope, or retry failed authentication as v1.

## 2. Outer header and context

Byte 0:
- bits 7..6: envelope version, MUST be 01.
- bits 5..1: ctx_sel, a 5-bit local context selector (0..31).
- bit 0: mode: 0 = encrypted-and-authenticated; 1 = authenticated-only.

Formula: outer_hdr = 0x40 | (ctx_sel << 1) | mode.

The 32 context values select locally provisioned table/template profiles. ctx_sel is included in key derivation and the authenticated outer header. A receiver MUST reject an unprovisioned context.

## 3. Key derivation and table binding

Each peer has a pre-shared key (PSK) and a locally provisioned unsigned 8-bit key_epoch. The epoch is configuration state, not a transmitted field. Both peers MUST provision matching epoch and table artifacts before sending.

All integers are unsigned big-endian. CRCs are IEEE CRC-32/ISO-HDLC over exact raw file bytes.

salt = ASCII("RP13E-v2") || 0x00 || anchors_crc32_u32 || atoms_crc32_u32 || key_epoch_u8 || ctx_sel_u8

prk = HKDF-Extract-SHA256(salt, PSK)
mac_key = HKDF-Expand-SHA256(prk, ASCII("RP13E-v2 MAC"), 32)
enc_key = HKDF-Expand-SHA256(prk, ASCII("RP13E-v2 ENC"), 32)

HKDF is RFC 5869 with SHA-256. PSK MUST be at least 16 octets. The exact CRC values and ctx_sel are part of the derived-key context, so peers with mismatched tables derive different keys. CRC-32 is not collision-resistant; deployments facing active table-substitution threats SHOULD also provision SHA-256 table digests and bind them into the KDF salt in a separately versioned profile.

Changing key_epoch requires coordinated out-of-band rekey and replay-state reset. Static PSK-derived keys do not provide forward secrecy.

## 4. Authentication tag

The authenticated prefix is exactly outer_hdr || ctr_u16 || inner_13B (16 octets).

tag_24 = first 3 octets of HMAC-SHA256(mac_key, ASCII("RP13E-v2 TAG") || 0x00 || authenticated_prefix).

Comparison MUST be constant-time. Receivers MUST verify the tag before decrypting or parsing inner fields. The 24-bit tag is retained only to meet the fixed 19-octet experimental envelope. It provides only 24 bits of forgery resistance per independent attempt and is NOT a production security margin on hostile networks. Implementations MUST rate-limit failures. A stronger tag requires a separately negotiated profile and new envelope/vectors; implementations MUST NOT silently change this format.

## 5. Encryption mode

When mode=0, encrypt the 13-octet inner frame using AES-256-CTR with enc_key. Construct the 16-octet IV as the first 16 octets of:

HMAC-SHA256(enc_key, ASCII("RP13E-v2 IV") || 0x00 || key_epoch_u8 || ctx_sel_u8 || ctr_u16)

Authenticate the resulting ciphertext using Section 4; the authenticated prefix contains ciphertext, not plaintext. This is encrypt-then-MAC. The receiver MUST authenticate before decrypting.

ctr_u16 MUST be unique for every frame under a given derived enc_key. Because it is 16 bits, the sender MUST stop before wrap and rekey to a new key_epoch. It MUST NOT wrap to zero under the same key. The epoch transition is provisioned out-of-band.

## 6. Replay state

Replay state is maintained per authenticated peer, ctx_sel, and key_epoch. The initial profile uses a strictly increasing ctr_u16:
- The first valid counter MAY be any value in 0..65535.
- A counter less than or equal to the last accepted counter MUST be dropped as DROP_REPLAY.
- Rejected frames MUST NOT advance replay state.
- Counter wrap is forbidden; rekey before exhaustion.
- Replay state MUST be updated atomically only after tag verification, inner validation, and successful application admission.

A sliding replay window is not specified in this draft.

## 7. RP-13E-only WEB_PATCH_EX payload

The v1 opcode 0x23 layout is immutable: bytes 1..2 host_node_id, byte 3 page_id, byte 4 slot_id, bytes 5..12 value[8]. Existing v1 atom-sentinel-v1 and atom-bundle-64x-v1 offsets remain v1-only.

In the RP-13E authenticated profile only, the redundant host_node_id MAY be omitted because authenticated peer context supplies sender identity. The 13-byte inner frame layout is:
- byte 0: v1 opcode byte 0x23 (version bits 00);
- byte 1: page_id;
- byte 2: slot_id;
- bytes 3..12: value[10].

The receiver MUST derive host identity from the authenticated peer record and MUST NOT accept a host ID from the inner payload. Page/slot authorization checks remain mandatory.

The 10-byte value MAY carry a 56-bit compact form: variant_256 (8 bits) followed by three unsigned 16-bit atom IDs (48 bits), big-endian/MSB-first. This is exactly seven octets: 8 + 48 = 56 bits. It is not four 16-bit atoms. Atom ID zero is reserved. The remaining three bytes of value[10] MUST be zero in this draft.

This 56-bit form is NOT atom-bundle-64x-v1. The v1 sentinel, v1 14-bit atom fields, and v1 byte offsets MUST NOT be reused or auto-detected. A receiver selects the decoder only from its locally provisioned ctx_sel profile; a sentinel byte never selects a profile.

## 8. Context provisioning

Each ctx_sel record MUST specify the peer PSK reference, key_epoch, anchors.bin and atoms.bin fingerprints, permitted opcodes/templates, slot encoding profile, allowed slots, and permitted mode(s). Unknown contexts, mismatched tables, disallowed modes, unknown opcodes, invalid inner lengths, and slot/profile mismatches MUST be rejected without mutating application or replay state.

## 9. Conformance and implementation status

Golden vectors are in rp13e_vectors.json. rp13e.py implements standard-library HKDF-SHA256, authenticated-only framing, constant-time tag verification, exact length/version/context checks, and strict replay handling. AES-CTR mode=0 is specified but deliberately not implemented by this small reference module; a vetted AES implementation and independent encryption vectors are required before claiming mode-0 support.

Run: python3 test_rp13e.py

Passing these tests verifies only covered software behavior. It does not establish production security, cross-runtime interoperability, or radio compliance.
