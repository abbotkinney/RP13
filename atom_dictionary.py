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
