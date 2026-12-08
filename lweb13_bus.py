#!/usr/bin/env python3
"""Local LWeb13 reverse-pointer bus: UDP <-> WebSocket fanout.

One UDP datagram / one binary WebSocket message is exactly one 13-byte frame.
No text messages are sent over the protocol.
"""
import argparse
import asyncio
import socket

import websockets

from lweb13_codec import ReversePointer, encode_pointer, resolve_pointer

# Shared symbol table. Browser ships the matching table in lweb13.html.
SYMBOLS = {
    1: {"name": "HOME_PAGE", "states": {1, 2}},
    2: {"name": "NETWORK_STATUS", "states": {0, 1, 2, 3}},
    3: {"name": "NODE_COUNT", "states": {0, 1}},
    4: {"name": "COMMUNITY_BOARD", "states": {1, 2}},
    5: {"name": "CHECK_IN_ACTION", "states": {1}},
    6: {"name": "SURF_CONDITIONS", "states": {0, 1, 2, 3}},
}
CLIENTS = set()
UDP_TRANSPORT = None


async def fanout(packet):
    dead = []
    for client in tuple(CLIENTS):
        try:
            await client.send(packet)
        except Exception:
            dead.append(client)
    for client in dead:
        CLIENTS.discard(client)


class UDPProtocol(asyncio.DatagramProtocol):
    def datagram_received(self, data, addr):
        try:
            decoded = resolve_pointer(data, SYMBOLS)
        except ValueError as exc:
            print(f"UDP DROP {addr}: {exc}")
            return
        print(f"UDP RX {addr}: ptr={decoded['rev_ptr']} "
              f"symbol={decoded['symbol']['name']} state={decoded['state_id']}")
        asyncio.create_task(fanout(data))


async def ws_handler(ws):
    CLIENTS.add(ws)
    print("Web client joined")
    try:
        async for message in ws:
            if not isinstance(message, bytes) or len(message) != 13:
                print("WS DROP: expected one 13-byte binary frame")
                continue
            try:
                decoded = resolve_pointer(message, SYMBOLS)
            except ValueError as exc:
                print(f"WS DROP: {exc}")
                continue
            print(f"WS TX -> UDP: ptr={decoded['rev_ptr']} "
                  f"symbol={decoded['symbol']['name']} state={decoded['state_id']}")
            UDP_TRANSPORT.sendto(message, ("127.0.0.1", 9150))
            # UDP loopback delivers this frame to UDPProtocol, which fans it out once.
    finally:
        CLIENTS.discard(ws)
        print("Web client left")


async def demo_state_loop():
    """Emit binary state pointers; no text is put on the wire."""
    tick = 0
    while True:
        tick += 1
        updates = (
            ReversePointer(0, 2, 0, 0, 1),  # NETWORK_STATUS = ONLINE
            ReversePointer(0, 3, 0, 0, 0, bytes((2 + (tick % 4), 0, 0, 0))),
            ReversePointer(0, 6, 0, 0, 1),  # SURF_CONDITIONS = GOOD
        )
        for update in updates:
            UDP_TRANSPORT.sendto(encode_pointer(update), ("127.0.0.1", 9150))
            await asyncio.sleep(0.08)
        await asyncio.sleep(2.0)


async def main(args):
    global UDP_TRANSPORT
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(
        UDPProtocol, local_addr=("127.0.0.1", 9150)
    )
    UDP_TRANSPORT = transport
    print("LWeb13 bus ready: UDP 127.0.0.1:9150 | WebSocket 127.0.0.1:8765")
    print("Plaintext prototype. Do not expose to an untrusted network.")
    try:
        async with websockets.serve(ws_handler, "127.0.0.1", args.ws_port, max_size=13):
            print(f"WebSocket listening on 127.0.0.1:{args.ws_port}")
            state_task = asyncio.create_task(demo_state_loop())
            try:
                await asyncio.Future()
            finally:
                state_task.cancel()
    finally:
        transport.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ws-port", type=int, default=8765)
    args = parser.parse_args()
    asyncio.run(main(args))
