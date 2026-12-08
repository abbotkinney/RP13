"""LWeb13 opcode helpers using the unified RP-13 version/opcode header."""
from rp13_codec import (FRAME_SIZE, OP_WEB_OPEN, OP_WEB_PATCH, OP_WEB_ACTION,
                        encode, decode)
def encode_web_action(page_id:int,btn_id:int,sender_id:int,args:bytes=b"\0"*8)->bytes:
    if not 0<=page_id<=255 or not 0<=btn_id<=255 or not 0<=sender_id<=65535 or len(args)!=8:
        raise ValueError("invalid WEB_ACTION field")
    return encode(OP_WEB_ACTION,bytes([page_id,btn_id])+sender_id.to_bytes(2,"big")+args)
def decode_web_frame(packet:bytes):
    frame=decode(packet,strict=False)
    if frame is None or frame["opcode"] not in (OP_WEB_OPEN,OP_WEB_PATCH,OP_WEB_ACTION):
        return None
    return frame
