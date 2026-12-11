#!/usr/bin/env python3
"""RP13 reverse-pointer transmitter: shared geographic anchors + XOR scanlines."""
import argparse
import asyncio
import math
import socket
import time

try:
    import serial
except ImportError:
    serial = None
try:
    import cv2
except ImportError:
    cv2 = None
import websockets

from gen_anchors import (
    MIN_LAT, MAX_LAT, MIN_LON, MAX_LON, STEP_METERS,
    build_anchor_grid, gps_to_rev_ptr,
)
from rp13_codec import encode_reverse_pointer

W, H = 80, 60
PREV = [bytearray(10) for _ in range(H)]
CLIENTS = set()
UDP = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
UDP.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
SER = None
ANCHORS, DLAT, DLON, COLS, ROWS = build_anchor_grid(
    MIN_LAT, MAX_LAT, MIN_LON, MAX_LON, STEP_METERS
)

def pack_delta(node, row, old, new):
    if not 0 <= row < H:
        raise ValueError("scanline row out of range")
    return bytes([(3 << 4) | (node & 15)]) + row.to_bytes(2, "big") + bytes(
        a ^ b for a, b in zip(old, new)
    )

async def emit(packet):
    if len(packet) != 13:
        raise ValueError("RP13 frame must be exactly 13 bytes")
    UDP.sendto(packet, ("255.255.255.255", 9150))
    if SER:
        SER.write(packet)
    dead = []
    for client in tuple(CLIENTS):
        try:
            await client.send(packet)
        except Exception:
            dead.append(client)
    for client in dead:
        CLIENTS.discard(client)

def capture_rows(cap, tick):
    rows = [bytearray(10) for _ in range(H)]
    if cap is not None:
        ok, frame = cap.read()
        if ok:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            small = cv2.resize(gray, (W, H), interpolation=cv2.INTER_AREA)
            for y in range(H):
                for x in range(W):
                    if small[y, x] > 120:
                        rows[y][x >> 3] |= 1 << (7 - (x & 7))
            return rows
    for y in range(H):
        x = (tick + y * 2) % W
        rows[y][x >> 3] |= 1 << (7 - (x & 7))
    return rows

def simulated_position(lat0, lon0, tick):
    # Small deterministic walk around the configured start point.
    lat = lat0 + 0.00012 * math.sin(tick / 18)
    lon = lon0 + 0.00016 * math.cos(tick / 18)
    return min(MAX_LAT, max(MIN_LAT, lat)), min(MAX_LON, max(MIN_LON, lon))

async def ws_handler(ws):
    CLIENTS.add(ws)
    try:
        await ws.wait_closed()
    finally:
        CLIENTS.discard(ws)

async def main(args):
    global SER
    if args.serial:
        if serial is None:
            raise SystemExit("Install pyserial: python -m pip install pyserial")
        SER = serial.Serial(args.serial, 115200, timeout=0)
        print("Serial output:", args.serial)

    cap = cv2.VideoCapture(args.camera) if cv2 is not None and not args.simulate else None
    if cap is not None and not cap.isOpened():
        cap.release()
        cap = None
        print("Camera unavailable; using synthetic scanlines.")
    print(f"RP13 anchors: {len(ANCHORS)} entries; grid {COLS} x {ROWS}")
    print(f"WebSocket ws://{args.host}:{args.port} | UDP broadcast :9150")
    print("Security: unauthenticated binary broadcast; keep this endpoint on a trusted LAN and do not expose it to the public internet.")
    print(f"Reverse-pointer origin: {args.lat:.6f}, {args.lon:.6f}")
    async with websockets.serve(ws_handler, args.host, args.port, max_size=1024, ping_interval=20, ping_timeout=20):
        tick = 0
        try:
            while True:
                tick += 1
                if tick % args.pointer_interval == 0:
                    lat, lon = simulated_position(args.lat, args.lon, tick)
                    idx, dx, dy = gps_to_rev_ptr(
                        lat, lon, ANCHORS, MIN_LAT, MAX_LAT, MIN_LON, MAX_LON,
                        DLAT, DLON, COLS, ROWS
                    )
                    packet = encode_reverse_pointer(
                        args.node, idx, dx, dy, tick & 0xFFFF
                    )
                    await emit(packet)
                    print(f"RP13 rev_ptr={idx} dx={dx} dy={dy} state={tick & 0xffff} "
                          f"resolved={lat:.7f},{lon:.7f}")
                rows = capture_rows(cap, tick)
                for y, row in enumerate(rows):
                    if row != PREV[y]:
                        await emit(pack_delta(args.node, y, PREV[y], row))
                        PREV[y][:] = row
                        await asyncio.sleep(args.packet_delay)
                await asyncio.sleep(args.frame_delay)
        finally:
            if cap:
                cap.release()
            if SER:
                SER.close()

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--serial", help="USB serial device, e.g. /dev/ttyUSB0 or COM3")
    parser.add_argument("--host", default="0.0.0.0", help="WebSocket bind address (default: 0.0.0.0 for LAN clients)")
    parser.add_argument("--port", type=int, default=8765, help="WebSocket TCP port (default: 8765)")
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--simulate", action="store_true", help="use synthetic scanlines")
    parser.add_argument("--lat", type=float, default=34.0000, help="starting latitude within RP13 grid")
    parser.add_argument("--lon", type=float, default=-118.4500, help="starting longitude within RP13 grid")
    parser.add_argument("--node", type=int, default=1)
    parser.add_argument("--pointer-interval", type=int, default=20)
    parser.add_argument("--packet-delay", type=float, default=0.03)
    parser.add_argument("--frame-delay", type=float, default=0.03)
    args = parser.parse_args()
    if not (MIN_LAT <= args.lat <= MAX_LAT and MIN_LON <= args.lon <= MAX_LON):
        parser.error("starting coordinates must be inside the generated anchor bounds")
    if not 1 <= args.pointer_interval:
        parser.error("--pointer-interval must be positive")
    asyncio.run(main(args))
