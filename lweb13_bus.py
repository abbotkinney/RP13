#!/usr/bin/env python3
"""Canonical 13-byte RP-13/LWeb13 UDP <-> WebSocket relay."""
import argparse, asyncio
import websockets
from rp13_codec import decode
CLIENTS=set()
UDP_TRANSPORT=None
def valid(frame):
    return decode(frame,strict=False) is not None
async def fanout(frame):
    stale=[]
    for ws in tuple(CLIENTS):
        try: await ws.send(frame)
        except Exception: stale.append(ws)
    for ws in stale: CLIENTS.discard(ws)
class UDPProtocol(asyncio.DatagramProtocol):
    def datagram_received(self,data,addr):
        if not valid(data):
            print("UDP DROP",addr,"invalid v1 frame")
            return
        print("UDP RX",addr,"opcode=0x%02x"%data[0])
        asyncio.create_task(fanout(data))
async def ws_handler(ws):
    CLIENTS.add(ws)
    print("Web client joined")
    try:
        async for msg in ws:
            if not isinstance(msg,bytes) or not valid(msg):
                print("WS DROP: expected valid 13-byte v1 binary frame")
                continue
            UDP_TRANSPORT.sendto(msg,("127.0.0.1",9150))
    finally:
        CLIENTS.discard(ws)
        print("Web client left")
async def main(args):
    global UDP_TRANSPORT
    loop=asyncio.get_running_loop()
    transport,_=await loop.create_datagram_endpoint(UDPProtocol,local_addr=("127.0.0.1",9150))
    UDP_TRANSPORT=transport
    print("RP-13/LWeb13 canonical bus: UDP 127.0.0.1:9150 | WS 127.0.0.1:%d"%args.ws_port)
    print("One binary frame per message. Plaintext, unauthenticated prototype.")
    try:
        async with websockets.serve(ws_handler,"127.0.0.1",args.ws_port,max_size=13):
            await asyncio.Future()
    finally: transport.close()
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--ws-port",type=int,default=8765)
    asyncio.run(main(p.parse_args()))
