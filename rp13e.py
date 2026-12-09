"""Small standard-library RP-13E auth-only reference; AES-CTR is not implemented."""
import hashlib
import hmac
import struct

DOMAIN_KDF = b"RP13E-v2\x00"
KNOWN_V1_OPS = {0x01, 0x10, 0x11, 0x12, 0x20, 0x21, 0x22, 0x23}
DOMAIN_TAG = b"RP13E-v2 TAG\x00"


def hkdf_extract(salt: bytes, ikm: bytes) -> bytes:
    return hmac.new(salt, ikm, hashlib.sha256).digest()


def hkdf_expand(prk: bytes, info: bytes, length: int) -> bytes:
    out, block, counter = b"", b"", 1
    while len(out) < length:
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        out += block
        counter += 1
        if counter > 256:
            raise ValueError("HKDF output too long")
    return out[:length]


def derive_mac_key(psk, anchors_crc32, atoms_crc32, key_epoch, ctx_sel):
    if len(psk) < 16:
        raise ValueError("PSK must be at least 16 bytes")
    if not 0 <= anchors_crc32 <= 0xFFFFFFFF or not 0 <= atoms_crc32 <= 0xFFFFFFFF:
        raise ValueError("CRC32 out of range")
    if not 0 <= key_epoch <= 255 or not 0 <= ctx_sel <= 31:
        raise ValueError("epoch/context out of range")
    salt = DOMAIN_KDF + struct.pack(">IIBB", anchors_crc32, atoms_crc32,
                                    key_epoch, ctx_sel)
    prk = hkdf_extract(salt, psk)
    return hkdf_expand(prk, b"RP13E-v2 MAC", 32)


def _prefix(ctx_sel, counter, inner):
    if not 0 <= ctx_sel <= 31 or not 0 <= counter <= 0xFFFF:
        raise ValueError("context/counter out of range")
    if len(inner) != 13:
        raise ValueError("inner frame must be exactly 13 bytes")
    if inner[0] >> 6 != 0 or (inner[0] & 0x3F) not in KNOWN_V1_OPS:
        raise ValueError("inner frame must be version 00")
    return bytes([0x40 | (ctx_sel << 1) | 1]) + struct.pack(">H", counter) + inner


def encode_auth(psk, anchors_crc32, atoms_crc32, key_epoch, ctx_sel, counter, inner):
    key = derive_mac_key(psk, anchors_crc32, atoms_crc32, key_epoch, ctx_sel)
    prefix = _prefix(ctx_sel, counter, inner)
    tag = hmac.new(key, DOMAIN_TAG + prefix, hashlib.sha256).digest()[:3]
    return prefix + tag


def decode_auth(frame, psk, anchors_crc32, atoms_crc32, key_epoch,
                expected_ctx_sel, last_counter=None):
    """Return (inner, counter); caller commits counter only after application admission."""
    if len(frame) != 19:
        raise ValueError("DROP_LENGTH")
    outer_hdr = frame[0]
    if outer_hdr >> 6 != 1:
        raise ValueError("DROP_VERSION")
    ctx_sel, mode = (outer_hdr >> 1) & 0x1F, outer_hdr & 1
    if ctx_sel != expected_ctx_sel:
        raise ValueError("DROP_CONTEXT")
    if mode != 1:
        raise NotImplementedError("DROP_UNSUPPORTED_MODE")
    counter = int.from_bytes(frame[1:3], "big")
    prefix, supplied_tag = frame[:16], frame[16:]
    key = derive_mac_key(psk, anchors_crc32, atoms_crc32, key_epoch, ctx_sel)
    expected_tag = hmac.new(key, DOMAIN_TAG + prefix, hashlib.sha256).digest()[:3]
    if not hmac.compare_digest(supplied_tag, expected_tag):
        raise ValueError("DROP_BAD_TAG")
    inner = frame[3:16]
    if inner[0] >> 6 != 0:
        raise ValueError("DROP_INNER_FRAME")
    if last_counter is not None and counter <= last_counter:
        raise ValueError("DROP_REPLAY")
    return inner, counter
