/** RP13 v1 reverse-pointer decoder; receiver table remains authoritative. */
export function decodeReversePointer(frame, anchors) {
  if (!(frame instanceof Uint8Array) || frame.length !== 13)
    throw new Error("RP13 frame must be exactly 13 bytes");
  const header=frame[0],mode=header>>>4,node=header&0x0f;
  const readU16=(i)=>(frame[i]<<8)|frame[i+1];
  const readI16=(i)=>{const n=readU16(i);return n>=0x8000?n-0x10000:n;};
  const index=readU16(1),dx=readI16(3),dy=readI16(5),stateId=readU16(7);
  if(mode!==2)throw new Error("frame is not a reverse-pointer frame");
  if(index>=anchors.length)throw new Error("reverse pointer is outside receiver anchor table");
  const anchor=anchors[index];
  const lat=Number(anchor.lat_e7)+dy,lon=Number(anchor.lon_e7)+dx;
  if(!Number.isInteger(lat)||lat < -900000000||lat > 900000000)
    throw new Error("reconstructed latitude out of range");
  if(!Number.isInteger(lon)||lon < -1800000000||lon > 1800000000)
    throw new Error("reconstructed longitude out of range");
  return {mode,node,rev_ptr:index,dx_e7:dx,dy_e7:dy,state_id:stateId,
    aux:new Uint8Array(frame.slice(9,13)),lat_e7:lat,lon_e7:lon};
}
