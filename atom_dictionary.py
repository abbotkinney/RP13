"""Compiler and strict runtime decoder for the RP-13 0x23 atom-sentinel profile.

atoms.bin: RPAT | dict_version:u8 | reserved:u8 | count:u16be | crc32:u32be
CRC-32/IEEE covers offset_table || UTF-8 pool. IDs are dense, 1..count.
Each offset-table entry is offset:u16be,length:u16be, relative to the pool.
"""
from __future__ import annotations
from dataclasses import dataclass
import argparse
from pathlib import Path
import struct
import zlib

MAGIC = b"RPAT"
HEADER = struct.Struct(">4sBBHI")
INDEX = struct.Struct(">HH")
ATOM_SENTINEL = 0xFF
MAX_POOL_BYTES = 0xFFFF
MAX_ATOMS = 0xFFFE
SLOT_ENCODING = "atom-sentinel-v1"


class PrereqMismatchError(ValueError):
    """Atom/profile prerequisite failure; maps to DROP_PREREQ_MISMATCH."""


@dataclass(frozen=True)
class AtomDictionary:
    version: int
    atoms: dict[int, str]
    crc32: int

    @classmethod
    def compile(cls, phrases, version: int = 1):
        if not 1 <= int(version) <= 0xFF:
            raise ValueError("dict_version must be in 1..255")
        ordered = []
        seen = set()
        for phrase in phrases:
            if not isinstance(phrase, str):
                raise TypeError("phrases must be strings")
            raw = phrase.encode("utf-8", errors="strict")
            if not raw:
                raise ValueError("empty atoms are not permitted")
            if phrase not in seen:
                seen.add(phrase)
                ordered.append(phrase)
        if len(ordered) > MAX_ATOMS:
            raise ValueError("maximum 65534 atoms supported")
        pool = bytearray()
        index = bytearray()
        atoms = {}
        for atom_id, phrase in enumerate(ordered, 1):
            raw = phrase.encode("utf-8", errors="strict")
            offset, length = len(pool), len(raw)
            if offset > 0xFFFF or length > 0xFFFF or offset + length > MAX_POOL_BYTES:
                raise ValueError("atom pool exceeds 65535 bytes")
            index.extend(INDEX.pack(offset, length))
            pool.extend(raw)
            atoms[atom_id] = phrase
        body = bytes(index + pool)
        checksum = zlib.crc32(body) & 0xFFFFFFFF
        blob = HEADER.pack(MAGIC, int(version), 0, len(atoms), checksum) + body
        return cls(int(version), atoms, checksum), blob

    @classmethod
    def from_bytes(cls, blob: bytes):
        if not isinstance(blob, (bytes, bytearray)) or len(blob) < HEADER.size:
            raise ValueError("atoms.bin header is truncated")
        magic, version, reserved, count, expected_crc = HEADER.unpack_from(blob)
        if magic != MAGIC or reserved != 0 or version == 0:
            raise ValueError("invalid atoms.bin header")
        index_size = count * INDEX.size
        if len(blob) < HEADER.size + index_size:
            raise ValueError("atoms.bin offset table is truncated")
        body = bytes(blob[HEADER.size:])
        actual_crc = zlib.crc32(body) & 0xFFFFFFFF
        if actual_crc != expected_crc:
            raise ValueError("atoms.bin CRC-32 mismatch")
        table = body[:index_size]
        pool = body[index_size:]
        if len(pool) > MAX_POOL_BYTES:
            raise ValueError("atoms.bin pool exceeds 65535 bytes")
        atoms = {}
        expected_offset = 0
        for i in range(count):
            offset, length = INDEX.unpack_from(table, i * INDEX.size)
            if length == 0 or offset != expected_offset or offset + length > len(pool):
                raise ValueError("non-canonical or out-of-bounds atom index")
            raw = pool[offset:offset + length]
            try:
                value = raw.decode("utf-8", errors="strict")
            except UnicodeDecodeError as exc:
                raise ValueError("atom pool contains invalid UTF-8") from exc
            atoms[i + 1] = value
            expected_offset += length
        if expected_offset != len(pool):
            raise ValueError("atoms.bin has unindexed or trailing pool bytes")
        return cls(version, atoms, actual_crc)

    def to_bytes(self):
        phrases = [self.atoms[i] for i in range(1, len(self.atoms) + 1)]
        rebuilt, blob = self.compile(phrases, self.version)
        if rebuilt.crc32 != self.crc32:
            raise ValueError("dictionary object is not canonical")
        return blob

    def write(self, path):
        Path(path).write_bytes(self.to_bytes())

    @classmethod
    def read(cls, path):
        return cls.from_bytes(Path(path).read_bytes())

    def encode_slot(self, tokens, separator: str = " ") -> bytes:
        tokens = list(tokens)
        literal = separator.join(tokens).encode("utf-8", errors="strict")
        # Preserve legacy literals whenever they already fit. Atom mode is for
        # compression of phrases that cannot fit in the eight-byte slot.
        if (len(literal) > 8 and 1 <= len(tokens) <= 3 and
                all(token in self.atoms.values() for token in tokens)):
            reverse = {text: atom_id for atom_id, text in self.atoms.items()}
            ids = [reverse[token] for token in tokens] + [0] * (3 - len(tokens))
            return bytes([ATOM_SENTINEL, self.version]) + b"".join(x.to_bytes(2, "big") for x in ids)
        if len(literal) > 8 or (literal and literal[0] == ATOM_SENTINEL):
            raise ValueError("literal fallback must be valid UTF-8 and at most 8 bytes")
        return literal.ljust(8, b"\x00")

    def decode_slot(self, payload: bytes, separator: str = " ") -> str:
        if not isinstance(payload, (bytes, bytearray)) or len(payload) != 8:
            raise ValueError("0x23 slot payload must be exactly eight bytes")
        payload = bytes(payload)
        if payload[0] == ATOM_SENTINEL:
            version = payload[1]
            if version != self.version:
                raise ValueError(f"dictionary version mismatch: frame={version}, installed={self.version}")
            ids = [int.from_bytes(payload[i:i + 2], "big") for i in (2, 4, 6)]
            parts, padding = [], False
            for atom_id in ids:
                if atom_id == 0:
                    padding = True
                else:
                    if padding or atom_id not in self.atoms:
                        raise ValueError("unknown or non-canonical atom reference")
                    parts.append(self.atoms[atom_id])
            if not parts:
                raise ValueError("atom payload contains no references")
            return separator.join(parts)
        raw = payload.split(b"\x00", 1)[0]
        try:
            return raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise ValueError("literal slot is not valid UTF-8") from exc


    # --- Section 12.4: atom-bundle-64x-v1 ---

    def encode_bundle_64x(self, variant_64: int, tokens) -> bytes:
        """Encode [sentinel | dict_version | variant:6 | atom IDs:14x3]."""
        if self.version < 2:
            raise ValueError("atom-bundle-64x-v1 requires dictionary version >= 2")
        if not isinstance(variant_64, int) or not 0 <= variant_64 <= 63:
            raise ValueError("variant_64 must be in 0..63")
        tokens = list(tokens)
        if not 1 <= len(tokens) <= 3:
            raise ValueError("one to three tokens are required")
        if any(atom_id > 0x3FFF for atom_id in self.atoms):
            raise ValueError("atom-bundle-64x-v1 dictionaries are limited to 16383 entries")
        reverse = {value: atom_id for atom_id, value in self.atoms.items()}
        ids = []
        for token in tokens:
            atom_id = reverse.get(token)
            if atom_id is None or not 1 <= atom_id <= 0x3FFF:
                raise KeyError(f"token not representable in 14-bit dictionary: {token!r}")
            ids.append(atom_id)
        ids.extend([0] * (3 - len(ids)))
        packed48 = ((variant_64 << 42) | (ids[0] << 28) |
                    (ids[1] << 14) | ids[2])
        return bytes((ATOM_SENTINEL, self.version)) + packed48.to_bytes(6, "big")

    def decode_bundle_64x(self, payload: bytes, min_dict_version: int = 2):
        """Return (variant_64, resolved tokens); reject every noncanonical form."""
        if not isinstance(payload, (bytes, bytearray)) or len(payload) != 8:
            raise PrereqMismatchError("atom-bundle-64x-v1 payload must be exactly eight bytes")
        payload = bytes(payload)
        if payload[0] != ATOM_SENTINEL:
            raise PrereqMismatchError("missing 0xFF atom sentinel")
        version = payload[1]
        if (not isinstance(min_dict_version, int) or min_dict_version < 2 or
                min_dict_version > 255 or self.version < 2 or version == 0 or
                version < min_dict_version or version != self.version):
            raise PrereqMismatchError("dictionary version mismatch")
        if len(self.atoms) > 0x3FFF:
            raise PrereqMismatchError("dictionary exceeds 14-bit atom ID limit")
        packed48 = int.from_bytes(payload[2:8], "big")
        variant_64 = (packed48 >> 42) & 0x3F
        ids = ((packed48 >> 28) & 0x3FFF,
               (packed48 >> 14) & 0x3FFF,
               packed48 & 0x3FFF)
        if ids[0] == 0:
            raise PrereqMismatchError("atom_0 must be nonzero")
        saw_padding = False
        resolved = []
        for atom_id in ids:
            if atom_id == 0:
                saw_padding = True
                continue
            if saw_padding:
                raise PrereqMismatchError("noncanonical atom padding")
            value = self.atoms.get(atom_id)
            if value is None:
                raise PrereqMismatchError(f"unknown atom ID {atom_id}")
            resolved.append(value)
        return variant_64, resolved

    def apply_bundle_64x_atomic(
        self, payload: bytes, page_slots: dict[int, str], allowed_slots,
        expand_fn, min_dict_version: int = 2
    ) -> None:
        """Stage and validate all local updates before committing any slot."""
        variant_64, tokens = self.decode_bundle_64x(
            payload, min_dict_version=min_dict_version)
        try:
            staged = expand_fn(variant_64, list(tokens))
        except Exception as exc:
            raise PrereqMismatchError("64-entry expansion lookup failed") from exc
        if not isinstance(staged, dict) or not staged or len(staged) > 16:
            raise PrereqMismatchError("expansion must yield 1..16 slot updates")
        allowed = set(allowed_slots)
        validated = {}
        for target_slot, value in staged.items():
            if (not isinstance(target_slot, int) or
                    not 1 <= target_slot <= 255 or target_slot not in allowed):
                raise PrereqMismatchError(
                    f"target slot {target_slot!r} is not declared by the template")
            if not isinstance(value, str):
                raise PrereqMismatchError("expanded slot values must be strings")
            try:
                encoded = value.encode("utf-8", errors="strict")
                if len(encoded) > 63:
                    raise PrereqMismatchError("expanded slot value exceeds 63 UTF-8 bytes")
            except UnicodeEncodeError as exc:
                raise PrereqMismatchError("expanded slot value is not valid UTF-8") from exc
            validated[target_slot] = value
        # Atomic commit: no validation or expansion work remains after this point.
        page_slots.update(validated)

def decode_slot_value(payload: bytes, encoding: str, dictionary: AtomDictionary | None = None) -> str:
    if encoding == SLOT_ENCODING:
        if dictionary is None:
            raise ValueError("atom dictionary required")
        return dictionary.decode_slot(payload)
    if encoding == "utf8":
        raw = payload.split(b"\x00", 1)[0]
        return raw.decode("utf-8", errors="strict")
    raise ValueError(f"unsupported slot encoding: {encoding}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compile deterministic RP-13 atoms.bin")
    parser.add_argument("source", help="UTF-8 text file, one atom phrase per line")
    parser.add_argument("output", nargs="?", default="atoms.bin")
    parser.add_argument("--version", type=int, default=1)
    args = parser.parse_args(argv)
    phrases = Path(args.source).read_text(encoding="utf-8").splitlines()
    dictionary, blob = AtomDictionary.compile(phrases, version=args.version)
    Path(args.output).write_bytes(blob)
    print(f"wrote {args.output}: {len(dictionary.atoms)} atoms, "
          f"{len(blob)} bytes, CRC32={dictionary.crc32:08X}")


if __name__ == "__main__":
    main()
