"""Canonical RP-13 v1 codec. Header = version[7:6] | opcode[5:0]."""
from __future__ import annotations
import struct, zlib
FRAME_SIZE=13
VERSION_V1=0
OP_HELLO=0x01
OP_KEYFRAME=0x10
OP_TABLE_PTR=0x11
OP_FAX_DELTA=0x12
OP_WEB_OPEN=0x20
OP_WEB_PATCH=0x21
OP_WEB_ACTION=0x22
KNOWN_OPS={OP_HELLO,OP_KEYFRAME,OP_TABLE_PTR,OP_FAX_DELTA,OP_WEB_OPEN,OP_WEB_PATCH,OP_WEB_ACTION}
def make_header(opcode:int,version:int=0)->int:
    if not 0<=version<=3 or not 0<=opcode<=63: raise ValueError("version/opcode out of range")
    return (version<<6)|opcode
def parse_header(value:int)->tuple[int,int]: return (value>>6)&3,value&63
def encode(opcode:int,body:bytes,version:int=0)->bytes:
    if len(body)!=12: raise ValueError("body must be exactly 12 bytes")
    if version!=0: raise ValueError("v1 encoder only emits version 0")
    if opcode not in KNOWN_OPS: raise ValueError("unknown opcode")
    return bytes([make_header(opcode,version)])+body
def decode(frame:bytes,strict:bool=True):
    if len(frame)!=FRAME_SIZE:
        if strict: raise ValueError("frame length must be 13")
        return None
    ver,op=parse_header(frame[0])
    if ver!=0 or op not in KNOWN_OPS: return None
    b=frame[1:]
    d={"version":ver,"opcode":op,"body":b}
    if op==OP_HELLO:
        d.update(node_id=int.from_bytes(b[0:2],"big"),caps_mask=int.from_bytes(b[2:4],"big"),table_hash=int.from_bytes(b[4:8],"big"),uptime_s=int.from_bytes(b[8:12],"big"))
    elif op==OP_KEYFRAME:
        d.update(node_id=int.from_bytes(b[0:2],"big"),lat_e7=int.from_bytes(b[2:6],"big",signed=True),lon_e7=int.from_bytes(b[6:10],"big",signed=True),tick=int.from_bytes(b[10:12],"big"))
        if not -900000000<=d["lat_e7"]<=900000000 or not -1800000000<=d["lon_e7"]<=1800000000: return None
    elif op==OP_TABLE_PTR:
        d.update(anchor_idx=int.from_bytes(b[0:2],"big"),dx_i16=int.from_bytes(b[2:4],"big",signed=True),dy_i16=int.from_bytes(b[4:6],"big",signed=True),state_id=int.from_bytes(b[6:8],"big"),aux=b[8:12])
    elif op==OP_FAX_DELTA:
        d.update(row_y=int.from_bytes(b[0:2],"big"),xor_mask=b[2:12])
    elif op==OP_WEB_OPEN:
        try: slug=b[6:12].rstrip(bytes([0])).decode("ascii")
        except UnicodeDecodeError: return None
        d.update(page_id=b[0],tpl_id=b[1],node_id=int.from_bytes(b[2:4],"big"),theme=b[4],flags=b[5],slug_short=slug)
    elif op==OP_WEB_PATCH:
        d.update(page_id=b[0],slot_id=b[1],chunk_idx=b[2],utf8_bytes=b[3:12])
    elif op==OP_WEB_ACTION:
        d.update(page_id=b[0],btn_id=b[1],sender_id=int.from_bytes(b[2:4],"big"),arg_bytes=b[4:12])
    return d
def anchors_crc32(raw:bytes)->int: return zlib.crc32(raw)&0xffffffff
def pack_anchor(lat_e7:int,lon_e7:int)->bytes: return struct.pack(">ii",lat_e7,lon_e7)
def pack_table(anchors)->bytes: return b"".join(pack_anchor(int(a["lat_e7"]),int(a["lon_e7"])) for a in anchors)
