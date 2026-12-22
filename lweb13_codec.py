"""LWeb13 helpers over the original RP-13 bytes and trailing MNP bridge."""
from rp13_codec import (
    FRAME_SIZE, MNP_FRAME_SIZE, OP_WEB_OPEN, OP_WEB_PATCH, OP_WEB_ACTION,
    encode, decode, append_mnp_bridge, decode_mnp,
)

def encode_web_action(page_id: int, btn_id: int, sender_id: int,
                      args: bytes = b"\0" * 8) -> bytes:
    if not 0 <= page_id <= 255 or not 0 <= btn_id <= 255 or not 0 <= sender_id <= 65535 or len(args) != 8:
        raise ValueError("invalid WEB_ACTION field")
    return encode(OP_WEB_ACTION, bytes([page_id, btn_id]) + sender_id.to_bytes(2, "big") + args)

def encode_web_action_mnp(page_id: int, btn_id: int, sender_id: int,
                          args: bytes = b"\0" * 8, *, mnp_verb: int = 0,
                          polarity: int = 0, context: int = 0) -> bytes:
    base = encode_web_action(page_id, btn_id, sender_id, args)
    return append_mnp_bridge(base, mnp_verb, polarity, context)

def decode_web_frame(packet: bytes):
    frame = decode_mnp(packet, strict=False) if len(packet) == MNP_FRAME_SIZE else decode(packet, strict=False)
    if frame is None or frame["opcode"] not in (OP_WEB_OPEN, OP_WEB_PATCH, OP_WEB_ACTION):
        return None
    return frame
