# Superseded specification notice

The early prototype specification used a high-nibble mode / low-nibble node header. That format is retired and MUST NOT be used for new implementations.

The single canonical v1 wire contract is now [RFC0001-DRAFT.md](RFC0001-DRAFT.md): byte 0 = version[7:6] | opcode[5:0], fixed 13-byte frames, big-endian opcode-specific body, 16-bit node IDs in relevant payloads, and CRC-32/IEEE over canonical anchors.bin.

Use `rp13_codec.py`, `rp13.h`, and `vectors.json` as the implementation references. This file remains only as a migration notice so older links do not silently describe the current protocol.
