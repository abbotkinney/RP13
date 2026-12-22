#!/usr/bin/env python3
"""Inspect RP-13 v1 frames from UDP :9150 or a raw USB serial stream.

Serial mode assumes the stream begins on a 13-byte boundary. The RFC does not
define a serial sync marker, so arbitrary byte loss requires a future framing
envelope; this tool cannot reliably recover alignment after such loss.
"""
from __future__ import annotations
import argparse
import socket
import struct
import time
import zlib
from pathlib import Path

MTU = 13
MNP_MTU = 14

def decode_rp13(pkt: bytes, expected_table_hash: int | None = None) -> str:
    if len(pkt) == 14:
        bridge = pkt[13]
        base = decode_rp13(pkt[:13], expected_table_hash)
        return (f"{base} | MNP verb={(bridge >> 4) & 0x0F} "
                f"polarity={(bridge >> 3) & 1} context={bridge & 7} "
                f"bridge=0x{bridge:02x}")
    if len(pkt) != MTU:
        return f"[DROP] bad_len={len(pkt)} hex={pkt.hex()}"
    ver, op = pkt[0] >> 6, pkt[0] & 0x3F
    if ver != 0:
        return f"[DROP] ver={ver} reserved op=0x{op:02x} hex={pkt.hex()}"
    b = pkt[1:]
    if op == 0x01:
        node, caps, table_hash, uptime = struct.unpack("!HHII", b)
        status = ""
        if expected_table_hash is not None:
            status = " TABLE_MATCH" if table_hash == expected_table_hash else f" TABLE_MISMATCH(local=0x{expected_table_hash:08x})"
        return f"HELLO_BEACON node={node} caps=0x{caps:04x} hash=0x{table_hash:08x}{status} up={uptime}s"
    if op == 0x10:
        node, lat, lon, tick = struct.unpack("!HiiH", b)
        if not -900000000 <= lat <= 900000000 or not -1800000000 <= lon <= 1800000000:
            return f"[DROP] invalid WGS84 KEYFRAME hex={pkt.hex()}"
        return f"KEYFRAME_GPS node={node} lat={lat/1e7:.7f} lon={lon/1e7:.7f} tick={tick}"
    if op == 0x11:
        idx, dx, dy, state, aux = struct.unpack("!HhhH4s", b)
        return f"TABLE_PTR anchor={idx} dx={dx:+d} dy={dy:+d} state={state} aux={aux.hex()}"
    if op == 0x12:
        row, mask = struct.unpack("!H10s", b)
        return f"FAX_DELTA row={row} flipped_px={sum(x.bit_count() for x in mask)}/80 mask={mask.hex()}"
    if op == 0x20:
        page, tpl, node, theme, flags, slug = struct.unpack("!BBHBB6s", b)
        try:
            route = slug.rstrip(b"\\x00").decode("ascii")
        except UnicodeDecodeError:
            return f"[DROP] invalid WEB_OPEN slug hex={pkt.hex()}"
        return f"WEB_OPEN page={page} tpl={tpl} node={node} theme={theme} flags=0x{flags:02x} slug={route!r}"
    if op == 0x21:
        page, slot, chunk, value = struct.unpack("!BBB9s", b)
        return f"WEB_PATCH page={page} slot={slot} chunk={chunk} value={value.rstrip(bytes([0])).decode('utf-8', errors='replace')!r}"
    if op == 0x22:
        page, button, sender, arg = struct.unpack("!BBH8s", b)
        return f"WEB_ACTION page={page} button={button} sender={sender} arg={arg.rstrip(bytes([0])).hex()}"
    if op == 0x23:
        node, page, slot, value = struct.unpack("!HBB8s", b)
        text = value.rstrip(bytes([0])).decode("utf-8", errors="replace")
        return f"WEB_PATCH_EX node={node} page={page} slot={slot} text={text!r}"
    return f"[IGNORE] unknown_op=0x{op:02x} hex={pkt.hex()}"

def emit(pkt: bytes, source: str, expected_table_hash: int | None = None) -> None:
    print(f"{time.strftime('%H:%M:%S')} {source} | {decode_rp13(pkt, expected_table_hash)}", flush=True)

def udp_listener(host: str, port: int, expected_table_hash: int | None) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((host, port))
    print(f"Listening UDP {host}:{port}", flush=True)
    while True:
        pkt, addr = sock.recvfrom(2048)
        emit(pkt, addr[0], expected_table_hash)

def serial_listener(device: str, baud: int, expected_table_hash: int | None, frame_size: int) -> None:
    try:
        import serial
    except ImportError as exc:
        raise SystemExit("Install pyserial: python -m pip install pyserial") from exc
    with serial.Serial(device, baudrate=baud, timeout=1) as ser:
        print(f"Listening serial {device} at {baud}; fixed {frame_size}-byte alignment assumed", flush=True)
        while True:
            pkt = ser.read(frame_size)
            if pkt:
                emit(pkt, device, expected_table_hash)

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    source = ap.add_mutually_exclusive_group()
    source.add_argument("--serial", metavar="DEVICE")
    source.add_argument("--udp", action="store_true", help="listen on UDP (default)")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=9150)
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--mnp", action="store_true", help="read fixed 14-byte RP-13+MNP packets on serial")
    ap.add_argument("--anchors", help="path to canonical anchors.bin for HELLO table-hash comparison")
    args = ap.parse_args()
    expected_hash = None
    if args.anchors:
        raw = Path(args.anchors).read_bytes()
        if len(raw) % 8:
            raise SystemExit("anchors.bin length must be a multiple of 8")
        expected_hash = zlib.crc32(raw) & 0xFFFFFFFF
        print(f"Local anchor table: {len(raw)//8} entries CRC32=0x{expected_hash:08x}", flush=True)
    if args.serial:
        serial_listener(args.serial, args.baud, expected_hash, MNP_MTU if args.mnp else MTU)
    else:
        udp_listener(args.host, args.port, expected_hash)

if __name__ == "__main__":
    main()
