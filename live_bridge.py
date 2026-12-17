#!/usr/bin/env python3
"""RP13 v1 demo/serial bridge feeding the canonical LWeb host bus.

RP13 frames remain 13-byte binary messages. By default generated frames and
serial-received frames are sent to the local host bus over UDP; the optional
standalone WebSocket listener is disabled to avoid competing with lweb13_bus.
"""
import argparse
import asyncio
import math
import socket
import time
import zlib

try:
    import serial
except ImportError:
    serial = None
try:
    import cv2
except ImportError:
    cv2 = None

import websockets
from gen_anchors import MIN_LAT, MAX_LAT, MIN_LON, MAX_LON, STEP_METERS, build_anchor_grid, gps_to_rev_ptr
from rp13_codec import OP_HELLO, OP_KEYFRAME, OP_TABLE_PTR, OP_FAX_DELTA, encode, pack_table, decode

W, H = 80, 60
PREV = [bytearray(10) for _ in range(H)]
CLIENTS = set()
UDP = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
UDP.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
SER = None
SERIAL_UDP = None
UDP_TARGET = ("127.0.0.1", 9150)
SERIAL_RX = bytearray()
ANCHORS, DLAT, DLON, COLS, ROWS = build_anchor_grid(
    MIN_LAT, MAX_LAT, MIN_LON, MAX_LON, STEP_METERS
)
TABLE_HASH = zlib.crc32(pack_table(ANCHORS)) & 0xffffffff


def hello(node, caps, uptime):
    body = (
        node.to_bytes(2, "big") + caps.to_bytes(2, "big")
        + TABLE_HASH.to_bytes(4, "big") + uptime.to_bytes(4, "big")
    )
    return encode(OP_HELLO, body)


def table_ptr(index, dx, dy, state):
    body = (
        index.to_bytes(2, "big") + dx.to_bytes(2, "big", signed=True)
        + dy.to_bytes(2, "big", signed=True) + state.to_bytes(2, "big")
        + b"\0" * 4
    )
    return encode(OP_TABLE_PTR, body)


def fax_delta(row, old, new):
    if not 0 <= row < H:
        raise ValueError("scanline row out of range")
    return encode(OP_FAX_DELTA, row.to_bytes(2, "big") + bytes(a ^ b for a, b in zip(old, new)))


async def fanout(packet):
    stale = []
    for client in tuple(CLIENTS):
        try:
            await client.send(packet)
        except Exception:
            stale.append(client)
    for client in stale:
        CLIENTS.discard(client)


async def emit(packet):
    if len(packet) != 13:
        raise ValueError("RP13 frame must be 13 bytes")
    UDP.sendto(packet, UDP_TARGET)
    if SER:
        SER.write(packet)
    await fanout(packet)


async def serial_reader():
    """Forward complete, validated 13-byte RF frames from the attached USB bridge."""
    while SER is not None and SERIAL_UDP is not None:
        waiting = SER.in_waiting
        if waiting:
            SERIAL_RX.extend(SER.read(waiting))
            while len(SERIAL_RX) >= 13:
                candidate = bytes(SERIAL_RX[:13])
                if decode(candidate, strict=False) is not None:
                    del SERIAL_RX[:13]
                    SERIAL_UDP.sendto(candidate, UDP_TARGET)
                    await fanout(candidate)
                else:
                    # Recover alignment after a dropped byte or a serial diagnostic.
                    del SERIAL_RX[0]
        await asyncio.sleep(0.005)


def capture_rows(cap, tick, simulate=False):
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
    if simulate:
        for y in range(H):
            x = (tick + y * 2) % W
            rows[y][x >> 3] |= 1 << (7 - (x & 7))
    return rows


async def ws_handler(ws):
    CLIENTS.add(ws)
    try:
        await ws.wait_closed()
    finally:
        CLIENTS.discard(ws)


async def run_loop(args, cap):
    reader_task = asyncio.create_task(serial_reader()) if SER is not None else None
    produce_local_node = args.simulate or cap is not None
    tick = 0
    started = time.monotonic()
    last_hello = 0
    try:
        if not produce_local_node:
            print("No synthetic node traffic enabled; forwarding only validated serial RX frames.")
        while True:
            if not produce_local_node:
                await asyncio.sleep(0.5)
                continue
            tick += 1
            uptime = int(time.monotonic() - started)
            if uptime - last_hello >= 10:
                await emit(hello(args.node, 0x000f, uptime))
                last_hello = uptime
            if tick % args.pointer_interval == 0:
                lat = args.lat + 0.00012 * math.sin(tick / 18)
                lon = args.lon + 0.00016 * math.cos(tick / 18)
                lat = min(MAX_LAT, max(MIN_LAT, lat))
                lon = min(MAX_LON, max(MIN_LON, lon))
                idx, dx, dy = gps_to_rev_ptr(
                    lat, lon, ANCHORS, MIN_LAT, MAX_LAT, MIN_LON, MAX_LON,
                    DLAT, DLON, COLS, ROWS
                )
                await emit(table_ptr(idx, dx, dy, tick & 0xffff))
            rows = capture_rows(cap, tick, args.simulate)
            for y, row in enumerate(rows):
                if row != PREV[y]:
                    await emit(fax_delta(y, PREV[y], row))
                    PREV[y][:] = row
                    await asyncio.sleep(args.packet_delay)
            await asyncio.sleep(args.frame_delay)
    finally:
        if reader_task is not None:
            reader_task.cancel()
            try:
                await reader_task
            except asyncio.CancelledError:
                pass
        if cap:
            cap.release()
        if SER:
            SER.close()
        if SERIAL_UDP:
            SERIAL_UDP.close()


async def main(args):
    global SER, SERIAL_UDP, UDP_TARGET
    UDP_TARGET = (
        ("255.255.255.255" if args.udp_broadcast else args.udp_target),
        args.udp_port,
    )
    if not 1 <= args.node <= 65534:
        raise SystemExit("--node must be 1..65534")
    if args.serial:
        if serial is None:
            raise SystemExit("Install pyserial")
        SER = serial.Serial(args.serial, 115200, timeout=0)
        SERIAL_UDP = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        SERIAL_UDP.bind((args.serial_source_host, args.serial_source_port))
    cap = None
    if args.camera is not None and not args.simulate:
        if cv2 is None:
            raise SystemExit("Install opencv-python to use --camera")
        cap = cv2.VideoCapture(args.camera)
        if not cap.isOpened():
            cap.release()
            raise SystemExit("Unable to open requested camera")
    print(f"RP13 v1 node={args.node} anchors={len(ANCHORS)} table_hash=0x{TABLE_HASH:08x}")
    print("Host bus UDP target %s:%d" % UDP_TARGET)
    if SER:
        print("Serial RX forwarded from %s:%d" % (args.serial_source_host, args.serial_source_port))
    if args.serve_ws:
        async with websockets.serve(ws_handler, args.ws_host, args.ws_port, max_size=1024):
            await run_loop(args, cap)
    else:
        await run_loop(args, cap)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--serial")
    parser.add_argument("--serial-source-host", default="127.0.0.1")
    parser.add_argument("--serial-source-port", type=int, default=9151)
    parser.add_argument("--camera", type=int, default=None)
    parser.add_argument("--simulate", action="store_true")
    parser.add_argument("--lat", type=float, default=34.0)
    parser.add_argument("--lon", type=float, default=-118.45)
    parser.add_argument("--node", type=int, default=1)
    parser.add_argument("--pointer-interval", type=int, default=20)
    parser.add_argument("--packet-delay", type=float, default=.03)
    parser.add_argument("--frame-delay", type=float, default=.03)
    parser.add_argument("--udp-target", default="127.0.0.1")
    parser.add_argument("--udp-port", type=int, default=9150)
    parser.add_argument("--udp-broadcast", action="store_true")
    parser.add_argument("--serve-ws", action="store_true")
    parser.add_argument("--ws-host", default="127.0.0.1")
    parser.add_argument("--ws-port", type=int, default=8767)
    args = parser.parse_args()
    if not (MIN_LAT <= args.lat <= MAX_LAT and MIN_LON <= args.lon <= MAX_LON):
        parser.error("coordinates outside anchor bounds")
    if args.pointer_interval < 1:
        parser.error("--pointer-interval must be positive")
    asyncio.run(main(args))
