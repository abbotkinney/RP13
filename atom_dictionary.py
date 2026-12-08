"""RP-13 local atom dictionary compiler/runtime.

The dictionary is provisioned out-of-band and selected by the installed template.
A slot configured as atom-seq-u16x4 interprets all eight 0x23 value bytes as four
big-endian u16 atom IDs (zero is padding). No wire-format change is made.
"""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import struct
from pathlib import Path

MAGIC = b"RP13ATOM"
FORMAT_VERSION = 1
HEADER = struct.Struct(">8sHH")  # magic, format version, entry count
ENTRY = struct.Struct(">HB")     # atom_id, UTF-8 byte length
MAX_ATOM_BYTES = 255
SLOT_ATOM_SEQ_U16X4 = "atom-seq-u16x4"


@dataclass(frozen=True)
class AtomDictionary:
    atoms: dict[int, str]
    digest: str

    @classmethod
    def from_mapping(cls, mapping: dict[int, str]) -> "AtomDictionary":
        normalized: dict[int, str] = {}
        for raw_id, text in mapping.items():
            atom_id = int(raw_id)
            if not 1 <= atom_id <= 0xFFFF:
                raise ValueError("atom IDs must be in 1..65535; zero is padding")
            if not isinstance(text, str):
                raise TypeError("atom values must be strings")
            encoded = text.encode("utf-8", errors="strict")
            if not encoded or len(encoded) > MAX_ATOM_BYTES:
                raise ValueError("atom UTF-8 values must contain 1..255 bytes")
            normalized[atom_id] = text
        canonical = cls._serialize(normalized)
        return cls(dict(normalized), hashlib.sha256(canonical).hexdigest())

    @staticmethod
    def _serialize(mapping: dict[int, str]) -> bytes:
        items = sorted(mapping.items())
        if len(items) > 0xFFFF:
            raise ValueError("too many atoms")
        out = bytearray(HEADER.pack(MAGIC, FORMAT_VERSION, len(items)))
        for atom_id, text in items:
            raw = text.encode("utf-8", errors="strict")
            if not 1 <= atom_id <= 0xFFFF or not 1 <= len(raw) <= MAX_ATOM_BYTES:
                raise ValueError("invalid atom entry")
            out.extend(ENTRY.pack(atom_id, len(raw)))
            out.extend(raw)
        return bytes(out)

    def to_bytes(self) -> bytes:
        return self._serialize(self.atoms)

    def write(self, path: str | Path) -> None:
        Path(path).write_bytes(self.to_bytes())

    @classmethod
    def from_bytes(cls, raw: bytes) -> "AtomDictionary":
        if len(raw) < HEADER.size:
            raise ValueError("truncated atom dictionary header")
        magic, version, count = HEADER.unpack_from(raw)
        if magic != MAGIC or version != FORMAT_VERSION:
            raise ValueError("unsupported atom dictionary format")
        offset = HEADER.size
        atoms: dict[int, str] = {}
        for _ in range(count):
            if offset + ENTRY.size > len(raw):
                raise ValueError("truncated atom entry")
            atom_id, size = ENTRY.unpack_from(raw, offset)
            offset += ENTRY.size
            if atom_id == 0 or size == 0 or offset + size > len(raw) or atom_id in atoms:
                raise ValueError("invalid or duplicate atom entry")
            value = raw[offset:offset + size].decode("utf-8", errors="strict")
            atoms[atom_id] = value
            offset += size
        if offset != len(raw):
            raise ValueError("trailing bytes in atom dictionary")
        return cls.from_mapping(atoms)

    @classmethod
    def read(cls, path: str | Path) -> "AtomDictionary":
        return cls.from_bytes(Path(path).read_bytes())

    def encode_refs(self, atom_ids) -> bytes:
        ids = list(atom_ids)
        if not 1 <= len(ids) <= 4:
            raise ValueError("one to four atom references fit in an eight-byte slot")
        ids += [0] * (4 - len(ids))
        for atom_id in ids:
            if atom_id == 0:
                continue
            if not 1 <= int(atom_id) <= 0xFFFF or int(atom_id) not in self.atoms:
                raise ValueError(f"unknown atom ID: {atom_id}")
        return b"".join(int(atom_id).to_bytes(2, "big") for atom_id in ids)

    def decode_refs(self, payload: bytes) -> str:
        if not isinstance(payload, bytes) or len(payload) != 8:
            raise ValueError("atom sequence payload must be exactly eight bytes")
        ids = [int.from_bytes(payload[i:i + 2], "big") for i in range(0, 8, 2)]
        result = []
        padding_seen = False
        for atom_id in ids:
            if atom_id == 0:
                padding_seen = True
                continue
            if padding_seen:
                raise ValueError("atom IDs after zero padding are non-canonical")
            try:
                result.append(self.atoms[atom_id])
            except KeyError as exc:
                raise ValueError(f"unknown atom ID: {atom_id}") from exc
        if not result:
            raise ValueError("atom sequence cannot be empty")
        return "".join(result)


def decode_slot_value(payload: bytes, encoding: str, dictionary: AtomDictionary | None = None) -> str:
    """Decode according to the locally installed template's slot encoding."""
    if encoding == SLOT_ATOM_SEQ_U16X4:
        if dictionary is None:
            raise ValueError("atom dictionary required for atom-seq-u16x4 slot")
        return dictionary.decode_refs(payload)
    if encoding == "utf8":
        raw = payload.split(b"\x00", 1)[0]
        return raw.decode("utf-8", errors="strict")
    raise ValueError(f"unsupported local slot encoding: {encoding}")
