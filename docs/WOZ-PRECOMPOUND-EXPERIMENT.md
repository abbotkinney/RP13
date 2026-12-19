# Woz-style pre-compound experiments

Status: experimental codec primitives only. These files do not change the canonical RP-13 v1 wire format or the production LWEB fax path.

## Included

- `PreCompoundRP13`: XOR state-delta encoder/decoder for exactly 13 bytes.
- `ReverseReversePointer`: one-edge reversible 16-bit XOR pointer.
- `Fax80SigilGrid`: 80x40 visual grid with row-differential parity interleaved into the pixel stream; each experimental row record is 13 bytes and protected by CRC-16/CCITT-FALSE.

## Important wire-format boundary

Canonical RP-13 v1 uses one byte for version/opcode and twelve bytes for the body. These experimental records are 13-byte raw payloads, not canonical RP-13 frames. They must not be passed directly to `rp13_codec.decode` or a radio adapter. A negotiated extension/profile would need to define how they are carried, identified, sequenced, and authenticated.

## Recovery and limits

The XOR delta stream requires identical initial state and in-order delivery. A missing or reordered delta desynchronizes subsequent decoding. Use an authenticated out-of-band checkpoint or a separately specified resynchronization frame. An all-zero delta still consumes airtime if transmitted; it is only a no-change indication and can be suppressed by a higher layer.

The pointer stores the XOR token for the most recent edge. It reverses that one edge without a lookup table. A multi-level walk needs one token per outstanding edge, or a deterministic way to recompute the path; a single 16-bit register cannot encode an arbitrary-depth return path.

The Fax-80 parity row can recover exactly one missing preceding row when the following row arrives intact. It does not recover adjacent missing rows or the final row without additional redundancy. CRC detects record corruption; it is not error correction. The record layout is not compatible with canonical FAX_DELTA's row semantics.

LoRa chirp modulation and symbol timing are controlled by the radio PHY. This prototype does not encode metadata in chirp polarity or inter-frame gaps, and does not change radio modulation settings.

## Golden vectors

- Zero seed to target bytes `01 02 ... 0d` produces delta `0102030405060708090a0b0c0d`.
- Pointer hop `ed5d -> 0cbe` stores link token `e1e3`; XORing that token with `0cbe` returns `ed5d`.
- The fixture pattern's Fax-80 row 5 record is `05441144115702570257024d1e`.

## Tests

Run `python -m unittest tests.test_woz_precompound` from the repository root.
