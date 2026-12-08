#!/usr/bin/env python3
"""RP13 demo transmitter: webcam/synthetic scanlines to WS, UDP and optional serial."""
import argparse, asyncio, socket, struct, time
try:
    import serial
except ImportError:
    serial = None
try:
    import cv2
except ImportError:
    cv2 = None
import websockets

W,H=80,60
PREV=[bytearray(10) for _ in range(H)]
CLIENTS=set()
UDP=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
UDP.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1)
SER=None

def pack_ptr(node,idx,dx,dy,state):
    if not (0<=idx<=65535 and -32768<=dx<=32767 and -32768<=dy<=32767 and 0<=state<=65535):
        raise ValueError("RP13 field overflow")
    return struct.pack("!BHhhH4s",(2<<4)|(node&15),idx,dx,dy,state,b"\0"*4)

def pack_delta(node,row,old,new):
    return struct.pack("!B H 10s",(3<<4)|(node&15),row,bytes(a^b for a,b in zip(old,new)))

async def emit(packet):
    assert len(packet)==13
    UDP.sendto(packet,("255.255.255.255",9150))
    if SER: SER.write(packet)
    dead=[]
    for client in tuple(CLIENTS):
        try: await client.send(packet)
        except Exception: dead.append(client)
    for client in dead: CLIENTS.discard(client)

def capture_rows(cap,tick):
    rows=[bytearray(10) for _ in range(H)]
    if cap is not None:
        ok,frame=cap.read()
        if ok:
            gray=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
            small=cv2.resize(gray,(W,H),interpolation=cv2.INTER_AREA)
            for y in range(H):
                for x in range(W):
                    if small[y,x]>120: rows[y][x>>3]|=1<<(7-(x&7))
            return rows
    for y in range(H):
        x=(tick+y*2)%W
        rows[y][x>>3]|=1<<(7-(x&7))
    return rows

async def ws_handler(ws):
    CLIENTS.add(ws)
    try: await ws.wait_closed()
    finally: CLIENTS.discard(ws)

async def main(args):
    global SER
    if args.serial:
        if serial is None: raise SystemExit("Install pyserial: python -m pip install pyserial")
        SER=serial.Serial(args.serial,115200,timeout=0)
        print("Serial output:",args.serial)
    cap=cv2.VideoCapture(args.camera) if cv2 is not None and not args.simulate else None
    print("RP13 WebSocket ws://0.0.0.0:8765 | UDP broadcast :9150")
    async with websockets.serve(ws_handler,"0.0.0.0",8765,max_size=1024):
        tick=0
        try:
            while True:
                tick+=1
                if tick%20==0:
                    # Demo coordinates are encoded relative to anchor index 0.
                    await emit(pack_ptr(1,0,int(250*__import__('math').sin(tick/20)),int(180*__import__('math').cos(tick/20)),tick&65535))
                rows=capture_rows(cap,tick)
                for y,row in enumerate(rows):
                    if row!=PREV[y]:
                        await emit(pack_delta(1,y,PREV[y],row))
                        PREV[y][:]=row
                        await asyncio.sleep(args.packet_delay)
                await asyncio.sleep(args.frame_delay)
        finally:
            if cap: cap.release()
            if SER: SER.close()

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--serial",help="USB serial device, e.g. /dev/ttyUSB0 or COM3")
    p.add_argument("--camera",type=int,default=0)
    p.add_argument("--simulate",action="store_true")
    p.add_argument("--packet-delay",type=float,default=0.03,help="inter-packet delay; conservative for radio")
    p.add_argument("--frame-delay",type=float,default=0.03)
    asyncio.run(main(p.parse_args()))
