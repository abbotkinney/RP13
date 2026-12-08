#!/usr/bin/env python3
"""Canonical RP-13 v1 demo bridge: 13-byte UDP/WebSocket/serial frames."""
import argparse, asyncio, math, socket, time, zlib
try:
    import serial
except ImportError: serial=None
try:
    import cv2
except ImportError: cv2=None
import websockets
from gen_anchors import MIN_LAT,MAX_LAT,MIN_LON,MAX_LON,STEP_METERS,build_anchor_grid,gps_to_rev_ptr
from rp13_codec import OP_HELLO,OP_KEYFRAME,OP_TABLE_PTR,OP_FAX_DELTA,encode,pack_table

W,H=80,60
PREV=[bytearray(10) for _ in range(H)]
CLIENTS=set()
UDP=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
UDP.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1)
SER=None
ANCHORS,DLAT,DLON,COLS,ROWS=build_anchor_grid(MIN_LAT,MAX_LAT,MIN_LON,MAX_LON,STEP_METERS)
TABLE_HASH=zlib.crc32(pack_table(ANCHORS))&0xffffffff

def hello(node,caps,uptime):
    body=node.to_bytes(2,"big")+caps.to_bytes(2,"big")+TABLE_HASH.to_bytes(4,"big")+uptime.to_bytes(4,"big")
    return encode(OP_HELLO,body)
def table_ptr(index,dx,dy,state):
    body=index.to_bytes(2,"big")+dx.to_bytes(2,"big",signed=True)+dy.to_bytes(2,"big",signed=True)+state.to_bytes(2,"big")+b"\0"*4
    return encode(OP_TABLE_PTR,body)
def fax_delta(row,old,new):
    if not 0<=row<H: raise ValueError("scanline row out of range")
    return encode(OP_FAX_DELTA,row.to_bytes(2,"big")+bytes(a^b for a,b in zip(old,new)))
async def emit(packet):
    if len(packet)!=13: raise ValueError("RP13 frame must be 13 bytes")
    UDP.sendto(packet,("255.255.255.255",9150))
    if SER: SER.write(packet)
    stale=[]
    for c in tuple(CLIENTS):
        try: await c.send(packet)
        except Exception: stale.append(c)
    for c in stale: CLIENTS.discard(c)
def capture_rows(cap,tick):
    rows=[bytearray(10) for _ in range(H)]
    if cap is not None:
        ok,frame=cap.read()
        if ok:
            gray=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY); small=cv2.resize(gray,(W,H),interpolation=cv2.INTER_AREA)
            for y in range(H):
                for x in range(W):
                    if small[y,x]>120: rows[y][x>>3]|=1<<(7-(x&7))
            return rows
    for y in range(H):
        x=(tick+y*2)%W; rows[y][x>>3]|=1<<(7-(x&7))
    return rows
async def ws_handler(ws):
    CLIENTS.add(ws)
    try: await ws.wait_closed()
    finally: CLIENTS.discard(ws)
async def main(args):
    global SER
    if not 1<=args.node<=65534: raise SystemExit("--node must be 1..65534")
    if args.serial:
        if serial is None: raise SystemExit("Install pyserial")
        SER=serial.Serial(args.serial,115200,timeout=0)
    cap=cv2.VideoCapture(args.camera) if cv2 is not None and not args.simulate else None
    if cap is not None and not cap.isOpened(): cap.release(); cap=None
    print(f"RP13 v1 node={args.node} anchors={len(ANCHORS)} table_hash=0x{TABLE_HASH:08x}")
    print("WebSocket ws://0.0.0.0:8765 | UDP broadcast :9150")
    async with websockets.serve(ws_handler,"0.0.0.0",8765,max_size=1024):
        tick=0; started=time.monotonic(); last_hello=0
        try:
            while True:
                tick+=1; uptime=int(time.monotonic()-started)
                if uptime-last_hello>=10:
                    await emit(hello(args.node,0x000f,uptime)); last_hello=uptime
                if tick%args.pointer_interval==0:
                    lat=args.lat+0.00012*math.sin(tick/18); lon=args.lon+0.00016*math.cos(tick/18)
                    lat=min(MAX_LAT,max(MIN_LAT,lat)); lon=min(MAX_LON,max(MIN_LON,lon))
                    idx,dx,dy=gps_to_rev_ptr(lat,lon,ANCHORS,MIN_LAT,MAX_LAT,MIN_LON,MAX_LON,DLAT,DLON,COLS,ROWS)
                    await emit(table_ptr(idx,dx,dy,tick&0xffff))
                rows=capture_rows(cap,tick)
                for y,row in enumerate(rows):
                    if row!=PREV[y]:
                        await emit(fax_delta(y,PREV[y],row)); PREV[y][:]=row
                        await asyncio.sleep(args.packet_delay)
                await asyncio.sleep(args.frame_delay)
        finally:
            if cap: cap.release()
            if SER: SER.close()
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--serial"); p.add_argument("--camera",type=int,default=0)
    p.add_argument("--simulate",action="store_true")
    p.add_argument("--lat",type=float,default=34.0); p.add_argument("--lon",type=float,default=-118.45)
    p.add_argument("--node",type=int,default=1); p.add_argument("--pointer-interval",type=int,default=20)
    p.add_argument("--packet-delay",type=float,default=.03); p.add_argument("--frame-delay",type=float,default=.03)
    a=p.parse_args()
    if not(MIN_LAT<=a.lat<=MAX_LAT and MIN_LON<=a.lon<=MAX_LON): p.error("coordinates outside anchor bounds")
    if a.pointer_interval<1: p.error("--pointer-interval must be positive")
    asyncio.run(main(a))
