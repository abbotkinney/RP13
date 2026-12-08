/* RP-13 deterministic receiver port. Must remain behaviorally identical to rp13_state_engine.py. */
export const FRAME_SIZE = 13;
export const OP = Object.freeze({ HELLO:0x01, KEYFRAME:0x10, TABLE_PTR:0x11, FAX_DELTA:0x12,
  WEB_OPEN:0x20, WEB_PATCH:0x21, WEB_ACTION:0x22, WEB_PATCH_EX:0x23 });
export const RESULT = Object.freeze(["APPLIED","DROP_MALFORMED","DROP_BAD_ID","DROP_AMBIGUOUS_HOST",
  "DROP_PREREQ_MISMATCH","DROP_OUT_OF_BOUNDS","DROP_EXPIRED_LEASE"]);
const u16=(b,o)=>((b[o]<<8)|b[o+1])>>>0;
const i16=(b,o)=>{const n=u16(b,o);return n&0x8000?n-0x10000:n;};
const u32=(b,o)=>((b[o]*0x1000000)+(b[o+1]<<16)+(b[o+2]<<8)+b[o+3])>>>0;
const i32=(b,o)=>{const n=u32(b,o);return n>0x7fffffff?n-0x100000000:n;};
const validNode=n=>Number.isInteger(n)&&n>=1&&n<=0xfffe;
const hex=b=>Array.from(b,x=>x.toString(16).padStart(2,"0")).join("");
export function crc32(bytes) {
  let crc=0xffffffff;
  for(const byte of bytes){crc^=byte;for(let k=0;k<8;k++)crc=(crc>>>1)^((crc&1)?0xedb88320:0);}
  return (crc^0xffffffff)>>>0;
}
export function decodeFrame(input) {
  if(!(input instanceof Uint8Array)||input.length!==FRAME_SIZE)return null;
  const b=input, ver=b[0]>>>6, opcode=b[0]&63;
  if(ver!==0||![...Object.values(OP)].includes(opcode))return null;
  const d={version:ver,opcode,body:b.slice(1)};
  if(opcode===OP.HELLO) Object.assign(d,{node_id:u16(b,1),caps_mask:u16(b,3),table_hash:u32(b,5),uptime_s:u32(b,9)});
  else if(opcode===OP.KEYFRAME){Object.assign(d,{node_id:u16(b,1),lat_e7:i32(b,3),lon_e7:i32(b,7),tick:u16(b,11)});
    if(d.lat_e7 < -900000000||d.lat_e7>900000000||d.lon_e7 < -1800000000||d.lon_e7>1800000000)return null;}
  else if(opcode===OP.TABLE_PTR)Object.assign(d,{anchor_idx:u16(b,1),dx_i16:i16(b,3),dy_i16:i16(b,5),state_id:u16(b,7),aux:b.slice(9,13)});
  else if(opcode===OP.FAX_DELTA)Object.assign(d,{row_y:u16(b,1),xor_mask:b.slice(3,13)});
  else if(opcode===OP.WEB_OPEN){const slugBytes=b.slice(7,13);if(slugBytes.some(x=>x>0x7f))return null;
    let end=slugBytes.length;while(end>0&&slugBytes[end-1]===0)end--;
    Object.assign(d,{page_id:b[1],tpl_id:b[2],node_id:u16(b,3),theme:b[5],flags:b[6],slug_short:new TextDecoder().decode(slugBytes.slice(0,end))});}
  else if(opcode===OP.WEB_PATCH)Object.assign(d,{page_id:b[1],slot_id:b[2],chunk_idx:b[3],utf8_bytes:b.slice(4,13)});
  else if(opcode===OP.WEB_ACTION)Object.assign(d,{page_id:b[1],btn_id:b[2],sender_id:u16(b,3),arg_bytes:b.slice(5,13)});
  else if(opcode===OP.WEB_PATCH_EX)Object.assign(d,{node_id:u16(b,1),page_id:b[3],slot_id:b[4],utf8_bytes:b.slice(5,13)});
  return d;
}
function outcome(reason, extra={}) { return {reason,opcode:null,node_id:null,page_id:null,slot_id:null,value:null,detail:"",...extra}; }
export class StateEngine {
  constructor(anchorsBin,{peerLeaseMs=45000,pageLeaseMs=60000}={}) {
    if(!(anchorsBin instanceof Uint8Array)||anchorsBin.length===0||anchorsBin.length%8)throw Error("anchors.bin must contain whole 8-byte records");
    if(peerLeaseMs<=0||pageLeaseMs<=0)throw Error("lease durations must be positive");
    this.anchorHash=crc32(anchorsBin);this.anchors=[];
    const dv=new DataView(anchorsBin.buffer,anchorsBin.byteOffset,anchorsBin.byteLength);
    for(let i=0;i<anchorsBin.length;i+=8)this.anchors.push([dv.getInt32(i,false),dv.getInt32(i+4,false)]);
    this.peerLeaseMs=peerLeaseMs;this.pageLeaseMs=pageLeaseMs;
    this.peers=new Map();this.pages=new Map();this.templates=new Map();this.fax=new Map();this.gps=new Map();
    this.counters=new Map();this.expiredPeers=new Set();this.expiredPages=new Set();
  }
  registerTemplate(id,slots=[],actions=[]) {
    if(!Number.isInteger(id)||id<0||id>255)throw Error("template_id must fit u8");
    const s=new Set([...slots].map(Number)),a=new Set([...actions].map(Number));
    if([...s,...a].some(x=>!Number.isInteger(x)||x<1||x>255))throw Error("slot/action IDs must be in 1..255");
    this.templates.set(id,{slots:s,actions:a});
  }
  installFaxBaseline(peerId,baseline) {
    if(!validNode(peerId))throw Error("peer_id must be a non-reserved node ID");
    if(!(baseline instanceof Uint8Array)||baseline.length!==600)throw Error("80x60 1bpp baseline must be exactly 600 bytes");
    this.fax.set(peerId,baseline.slice());
  }
  expire(nowMs) {
    const stalePeers=[],stalePages=[];
    for(const [id,p] of this.peers)if(nowMs>=p.expires_at_ms){stalePeers.push(id);this.peers.delete(id);this.expiredPeers.add(id);this.fax.delete(id);}
    for(const [key,p] of this.pages)if(nowMs>=p.expires_at_ms){stalePages.push([p.node_id,p.page_id]);this.pages.delete(key);this.expiredPages.add(key);}
    return {peers:stalePeers,pages:stalePages};
  }
  result(reason,opcode=null,extra={}) {
    this.counters.set(reason,(this.counters.get(reason)||0)+1);return outcome(reason,{opcode,...extra});
  }
  stateDigest() {
    const peer_table=[...this.peers.values()].sort((a,b)=>a.node_id-b.node_id).map(p=>({
      node_id:p.node_id,table_hash:p.table_hash,expires_at_ms:p.expires_at_ms,hello_expires_at_ms:p.hello_expires_at_ms}));
    const web_directory=[...this.pages.values()].sort((a,b)=>a.node_id-b.node_id||a.page_id-b.page_id).map(p=>({
      node_id:p.node_id,page_id:p.page_id,template_id:p.template_id,expires_at_ms:p.expires_at_ms,
      slots:Object.fromEntries([...p.slots].sort((a,b)=>a[0]-b[0]).map(([k,v])=>[String(k),v]))}));
    const framebuffer=[...this.fax].sort((a,b)=>a[0]-b[0]).map(([node_id,buf])=>({node_id,hex:hex(buf)}));
    const gps=[...this.gps].sort((a,b)=>a[0]-b[0]).map(([node_id,p])=>({node_id,lat_e7:p[0],lon_e7:p[1],state_id:p[2]}));
    return {peer_table,web_directory,framebuffer,gps};
  }
  applyFrame(frame,nowMs,peerCtx=null) {
    let peerId=null;
    if(typeof peerCtx==="number")peerId=peerCtx;
    else if(peerCtx&&typeof peerCtx==="object")peerId=peerCtx.node_id??null;
    return this.apply(frame,nowMs,peerId);
  }
  apply(frame,nowMs,peerId=null) {
    if(!(frame instanceof Uint8Array)||frame.length!==FRAME_SIZE)return this.result("DROP_MALFORMED");
    const d=decodeFrame(frame);if(!d)return this.result("DROP_MALFORMED");
    const op=d.opcode;this.expire(nowMs);
    const explicitNode=d.node_id;
    if(explicitNode!==undefined&&!validNode(explicitNode))return this.result("DROP_BAD_ID",op,{node_id:explicitNode});
    if(op===OP.WEB_ACTION&&(d.sender_id===0||d.sender_id===0xffff))return this.result("DROP_BAD_ID",op,{node_id:d.sender_id,page_id:d.page_id});
    if([OP.WEB_OPEN,OP.WEB_PATCH,OP.WEB_ACTION,OP.WEB_PATCH_EX].includes(op)){
      if(d.page_id===0)return this.result("DROP_BAD_ID",op,{page_id:d.page_id});
      if([OP.WEB_PATCH,OP.WEB_PATCH_EX].includes(op)&&d.slot_id===0)return this.result("DROP_BAD_ID",op,{page_id:d.page_id,slot_id:d.slot_id});
      if(op===OP.WEB_ACTION&&d.btn_id===0)return this.result("DROP_BAD_ID",op,{page_id:d.page_id});
    }
    let boundPeer=null;
    if(op===OP.TABLE_PTR||op===OP.FAX_DELTA){
      if(peerId===null||!validNode(peerId))return this.result("DROP_AMBIGUOUS_HOST",op);
      boundPeer=this.peers.get(peerId);
      if(!boundPeer)return this.expiredPeers.has(peerId)?this.result("DROP_EXPIRED_LEASE",op,{node_id:peerId}):this.result("DROP_AMBIGUOUS_HOST",op);
    }
    const pageKey=(node,page)=>node+":"+page;let pageEntry=null;
    if(op===OP.WEB_PATCH){const matches=[...this.pages.values()].filter(p=>p.page_id===d.page_id);
      if(matches.length!==1)return this.result("DROP_AMBIGUOUS_HOST",op,{page_id:d.page_id});pageEntry=matches[0];}
    else if(op===OP.WEB_ACTION){const matches=[...this.pages.values()].filter(p=>p.page_id===d.page_id);
      if(matches.length>1)return this.result("DROP_AMBIGUOUS_HOST",op,{page_id:d.page_id});
      if(!matches.length)return this.expiredPagesHasPage(d.page_id)?this.result("DROP_EXPIRED_LEASE",op,{page_id:d.page_id}):this.result("DROP_PREREQ_MISMATCH",op,{page_id:d.page_id});
      pageEntry=matches[0];}
    else if(op===OP.WEB_PATCH_EX){const key=pageKey(d.node_id,d.page_id);pageEntry=this.pages.get(key);
      if(!pageEntry)return this.expiredPages.has(key)?this.result("DROP_EXPIRED_LEASE",op,{node_id:d.node_id,page_id:d.page_id}):this.result("DROP_PREREQ_MISMATCH",op,{node_id:d.node_id,page_id:d.page_id});}
    if(op===OP.TABLE_PTR){
      if(boundPeer.hello_expires_at_ms===null||nowMs>=boundPeer.hello_expires_at_ms||boundPeer.table_hash===0||boundPeer.table_hash!==this.anchorHash)
        return this.result("DROP_PREREQ_MISMATCH",op,{node_id:boundPeer.node_id});
      if(d.anchor_idx>=this.anchors.length)return this.result("DROP_OUT_OF_BOUNDS",op,{node_id:boundPeer.node_id});
    } else if(op===OP.FAX_DELTA){
      if(!this.fax.has(boundPeer.node_id))return this.result("DROP_PREREQ_MISMATCH",op,{node_id:boundPeer.node_id,detail:"FAX baseline not installed"});
      if(d.row_y>=60)return this.result("DROP_OUT_OF_BOUNDS",op,{node_id:boundPeer.node_id});
    } else if([OP.WEB_PATCH,OP.WEB_PATCH_EX,OP.WEB_ACTION].includes(op)){
      if(!pageEntry)return this.result("DROP_PREREQ_MISMATCH",op,{node_id:explicitNode??null,page_id:d.page_id});
      const tpl=this.templates.get(pageEntry.template_id);
      if(!tpl)return this.result("DROP_PREREQ_MISMATCH",op,{node_id:pageEntry.node_id,page_id:d.page_id,detail:"template prerequisite unavailable"});
      if([OP.WEB_PATCH,OP.WEB_PATCH_EX].includes(op)&&!tpl.slots.has(d.slot_id))
        return this.result("DROP_PREREQ_MISMATCH",op,{node_id:pageEntry.node_id,page_id:d.page_id,slot_id:d.slot_id,detail:"slot not registered by template"});
      if(op===OP.WEB_ACTION&&!tpl.actions.has(d.btn_id))
        return this.result("DROP_PREREQ_MISMATCH",op,{node_id:pageEntry.node_id,page_id:d.page_id,detail:"action not registered by template"});
    }
    if(op===OP.HELLO){const n=d.node_id;this.peers.set(n,{node_id:n,table_hash:d.table_hash,expires_at_ms:nowMs+this.peerLeaseMs,hello_expires_at_ms:nowMs+this.peerLeaseMs,last_keyframe:null});
      this.expiredPeers.delete(n);return this.result("APPLIED",op,{node_id:n,value:{table_match:d.table_hash===this.anchorHash}});}
    if(op===OP.KEYFRAME){const n=d.node_id,prev=this.peers.get(n),hash=prev?prev.table_hash:0,hello=prev?prev.hello_expires_at_ms:null;
      this.peers.set(n,{node_id:n,table_hash:hash,expires_at_ms:nowMs+this.peerLeaseMs,hello_expires_at_ms:hello,last_keyframe:d});
      this.expiredPeers.delete(n);const point=[d.lat_e7,d.lon_e7,d.tick];this.gps.set(n,point);return this.result("APPLIED",op,{node_id:n,value:point});}
    if(op===OP.WEB_OPEN){const n=d.node_id,p=d.page_id,t=d.tpl_id;if(!this.templates.has(t))return this.result("DROP_PREREQ_MISMATCH",op,{node_id:n,page_id:p,detail:"template not installed"});
      const key=pageKey(n,p);this.pages.set(key,{node_id:n,page_id:p,template_id:t,expires_at_ms:nowMs+this.pageLeaseMs,slots:new Map()});this.expiredPages.delete(key);return this.result("APPLIED",op,{node_id:n,page_id:p});}
    if(op===OP.TABLE_PTR){const a=this.anchors[d.anchor_idx],lat=a[0]+d.dy_i16,lon=a[1]+d.dx_i16;
      if(lat < -900000000||lat>900000000||lon < -1800000000||lon>1800000000)return this.result("DROP_OUT_OF_BOUNDS",op,{node_id:boundPeer.node_id});
      const point=[lat,lon,d.state_id];this.gps.set(boundPeer.node_id,point);return this.result("APPLIED",op,{node_id:boundPeer.node_id,value:point});}
    if(op===OP.FAX_DELTA){const fb=this.fax.get(boundPeer.node_id),start=d.row_y*10;for(let i=0;i<10;i++)fb[start+i]^=d.xor_mask[i];
      return this.result("APPLIED",op,{node_id:boundPeer.node_id,value:fb.slice()});}
    if(op===OP.WEB_PATCH||op===OP.WEB_PATCH_EX){const raw=d.utf8_bytes,zero=raw.indexOf(0),payload=raw.slice(0,zero<0?raw.length:zero);let value;
      try{value=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(payload);}catch{return this.result("DROP_MALFORMED",op,{node_id:pageEntry.node_id,page_id:d.page_id,slot_id:d.slot_id,detail:"invalid UTF-8"});}
      pageEntry.slots.set(d.slot_id,value);if(op===OP.WEB_PATCH_EX)pageEntry.expires_at_ms=nowMs+this.pageLeaseMs;
      return this.result("APPLIED",op,{node_id:pageEntry.node_id,page_id:d.page_id,slot_id:d.slot_id,value});}
    if(op===OP.WEB_ACTION)return this.result("APPLIED",op,{node_id:pageEntry.node_id,page_id:d.page_id,value:{action_id:d.btn_id,sender_id:d.sender_id,args:d.arg_bytes}});
    return this.result("DROP_MALFORMED",op);
  }
  expiredPagesHasPage(pageId){for(const key of this.expiredPages)if(Number(key.split(":")[1])===pageId)return true;return false;}
}
