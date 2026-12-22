import { RP13AtomRuntime, SlotProfile } from "./rp13_atoms.js";
/* RP-13 deterministic receiver port. Must remain behaviorally identical to rp13_state_engine.py. */
export const FRAME_SIZE = 13;
export const MNP_FRAME_SIZE = 14;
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

export class AtomDictionary {
  constructor(version, atoms, crc) { this.version=version; this.atoms=atoms; this.crc32=crc; }
  static fromBytes(input) {
    if(!(input instanceof Uint8Array) || input.length<12) throw Error("atoms.bin header is truncated");
    const b=input;
    if(String.fromCharCode(...b.slice(0,4))!=="RPAT" || b[4]===0 || b[5]!==0)
      throw Error("invalid atoms.bin header");
    const view=new DataView(b.buffer,b.byteOffset,b.byteLength), count=view.getUint16(6,false);
    const indexSize=count*4;
    if(12+indexSize>b.length) throw Error("atoms.bin offset table is truncated");
    const body=b.slice(12);
    const expected=view.getUint32(8,false), actual=crc32(body);
    if(actual!==expected) throw Error("atoms.bin CRC-32 mismatch");
    const pool=b.slice(12+indexSize);
    if(pool.length>65535) throw Error("atoms.bin pool exceeds 65535 bytes");
    const decoder=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true});
    const atoms=new Map(); let expectedOffset=0;
    for(let i=0;i<count;i++){
      const offset=view.getUint16(12+i*4,false), length=view.getUint16(14+i*4,false);
      if(length===0 || offset!==expectedOffset || offset+length>pool.length)
        throw Error("non-canonical or out-of-bounds atom index");
      let phrase;
      try { phrase=decoder.decode(pool.slice(offset,offset+length)); }
      catch { throw Error("atom pool contains invalid UTF-8"); }
      atoms.set(i+1,phrase); expectedOffset+=length;
    }
    if(expectedOffset!==pool.length) throw Error("atoms.bin has unindexed or trailing pool bytes");
    return new AtomDictionary(b[4],atoms,actual);
  }
  decodeSlot(payload) {
    if(!(payload instanceof Uint8Array) || payload.length!==8)
      throw Error("0x23 slot payload must be exactly eight bytes");
    if(payload[0]!==0xFF){
      const zero=payload.indexOf(0), raw=payload.slice(0,zero<0?8:zero);
      return new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(raw);
    }
    if(payload[1]!==this.version) throw Error("dictionary version mismatch");
    const view=new DataView(payload.buffer,payload.byteOffset,payload.byteLength);
    const parts=[]; let padding=false;
    for(const offset of [2,4,6]){
      const id=view.getUint16(offset,false);
      if(id===0){padding=true;continue;}
      if(padding || !this.atoms.has(id)) throw Error("unknown or non-canonical atom reference");
      parts.push(this.atoms.get(id));
    }
    if(parts.length===0) throw Error("atom payload contains no references");
    return parts.join(" ");
  }
}
export function decodeFrame(input) {
  if(!(input instanceof Uint8Array)||(input.length!==FRAME_SIZE&&input.length!==MNP_FRAME_SIZE))return null;
  const hasMnp=input.length===MNP_FRAME_SIZE;
  const b=hasMnp?input.subarray(0,FRAME_SIZE):input, ver=b[0]>>>6, opcode=b[0]&63;
  if(ver!==0||![...Object.values(OP)].includes(opcode))return null;
  const d={version:ver,opcode,body:b.slice(1)};
  if(hasMnp){const bridge=input[13];Object.assign(d,{mnp_bridge:bridge,mnp_verb:(bridge>>>4)&15,mnp_polarity:(bridge>>>3)&1,mnp_context:bridge&7});}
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
export function packMnpBridge(verb=0,polarity=0,context=0) {
  if(!Number.isInteger(verb)||verb<0||verb>15)throw Error("MNP verb must fit 4 bits");
  if(polarity!==0&&polarity!==1)throw Error("MNP polarity must be 0 or 1");
  if(!Number.isInteger(context)||context<0||context>7)throw Error("MNP context must fit 3 bits");
  return (verb<<4)|(polarity<<3)|context;
}
export function appendMnpBridge(base,verb=0,polarity=0,context=0) {
  if(!(base instanceof Uint8Array)||base.length!==FRAME_SIZE||!decodeFrame(base))
    throw Error("RP-13 base frame must be a valid 13-byte frame");
  const packet=new Uint8Array(MNP_FRAME_SIZE);packet.set(base);
  packet[13]=packMnpBridge(verb,polarity,context);return packet;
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
    this.peers=new Map();this.dictionaries=new Map();this.pages=new Map();this.templates=new Map();this.bundleExpansions=new Map();this.fax=new Map();this.gps=new Map();
    this.counters=new Map();this.expiredPeers=new Set();this.expiredPages=new Set();
  }
  registerDictionary(id,dictionary) {
    if(typeof id!=="string"||!id)throw Error("dictionary_id must be a non-empty string");
    if(!(dictionary instanceof AtomDictionary))throw Error("dictionary must be an AtomDictionary");
    this.dictionaries.set(id,dictionary);
  }
  registerTemplate(id,slots=[],actions=[],{slotEncodings={},dictionaryId=null}={}) {
    if(!Number.isInteger(id)||id<0||id>255)throw Error("template_id must fit u8");
    const s=new Set([...slots].map(Number)),a=new Set([...actions].map(Number));
    if([...s,...a].some(x=>!Number.isInteger(x)||x<1||x>255))throw Error("slot/action IDs must be in 1..255");
    const encodings=new Map(Object.entries(slotEncodings).map(([k,v])=>[Number(k),String(v)]));
    if([...encodings.keys()].some(k=>!s.has(k)))throw Error("slot_encodings may only name registered slots");
    if([...encodings.values()].some(v=>!["utf8","utf8-literal","atom-sentinel-v1","atom-bundle-64x-v1"].includes(v)))throw Error("unsupported slot encoding");
    if([...encodings.values()].some(v=>["atom-sentinel-v1","atom-bundle-64x-v1"].includes(v))&&!dictionaryId)throw Error("atom slots require dictionary_id");
    this.templates.set(id,{slots:s,actions:a,slotEncodings:encodings,dictionaryId});
  }
  registerBundleExpansion(templateId,slotId,table,minDictVersion=2) {
    const template=this.templates.get(templateId);
    if(!template || template.slotEncodings.get(slotId)!=="atom-bundle-64x-v1")
      throw Error("target slot must be registered as atom-bundle-64x-v1");
    if(!Number.isInteger(minDictVersion)||minDictVersion<2||minDictVersion>255)
      throw Error("64x min_dict_version must be 2..255");
    if(!Array.isArray(table)||table.length!==64)
      throw Error("64x expansion table must define exactly 64 variants");
    const normalized=table.map((mappings,variant)=>{
      if(!mappings||typeof mappings!=="object"||Array.isArray(mappings))
        throw Error("each variant must map canonical token tuples to updates");
      const result={};
      for(const [tupleKey,updates] of Object.entries(mappings)){
        let tokens;
        try { tokens=JSON.parse(tupleKey); } catch { throw Error("invalid expansion token tuple key"); }
        if(!Array.isArray(tokens)||tokens.length<1||tokens.length>3||
           tokens.some(x=>typeof x!=="string")||JSON.stringify(tokens)!==tupleKey)
          throw Error("expansion token keys must be canonical arrays of one to three strings");
        if(!updates||typeof updates!=="object"||Array.isArray(updates))
          throw Error("expansion updates must be an object");
        const pairs=Object.entries(updates);
        if(pairs.length<1||pairs.length>16)throw Error("expansion must produce 1..16 slot writes");
        const checked={};
        for(const [targetText,value] of pairs){
          const target=Number(targetText);
          if(!Number.isInteger(target)||!template.slots.has(target)||typeof value!=="string")
            throw Error("expansion target/value violates template declarations");
          const encoded=new TextEncoder().encode(value);
          if(encoded.length>63||new TextDecoder("utf-8",{fatal:true}).decode(encoded)!==value)
            throw Error("expansion value exceeds UTF-8 bounds");
          checked[String(target)]=value;
        }
        result[tupleKey]=checked;
      }
      return result;
    });
    this.bundleExpansions.set(templateId+":"+slotId,{minDictVersion,table:normalized});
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
    const result=this.apply(frame,nowMs,peerId);
    if(frame instanceof Uint8Array&&frame.length===MNP_FRAME_SIZE){
      const decoded=decodeFrame(frame);
      if(decoded)result.mnp={bridge:decoded.mnp_bridge,verb:decoded.mnp_verb,polarity:decoded.mnp_polarity,context:decoded.mnp_context};
    }
    return result;
  }
  apply(frame,nowMs,peerId=null) {
    if(!(frame instanceof Uint8Array)||(frame.length!==FRAME_SIZE&&frame.length!==MNP_FRAME_SIZE))return this.result("DROP_MALFORMED");
    const d=decodeFrame(frame);if(!d)return this.result("DROP_MALFORMED");
    if(frame.length===MNP_FRAME_SIZE)frame=frame.subarray(0,FRAME_SIZE);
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
      if(!((boundPeer.caps_mask||0)&0x0004))return this.result("DROP_PREREQ_MISMATCH",op,{node_id:boundPeer.node_id,detail:"peer did not advertise FAX capability"});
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
    if(op===OP.HELLO){const n=d.node_id;this.peers.set(n,{node_id:n,table_hash:d.table_hash,caps_mask:d.caps_mask,expires_at_ms:nowMs+this.peerLeaseMs,hello_expires_at_ms:nowMs+this.peerLeaseMs,last_keyframe:null});
      if(d.caps_mask&0x0004){if(!this.fax.has(n))this.fax.set(n,new Uint8Array(600));}else this.fax.delete(n);
      this.expiredPeers.delete(n);return this.result("APPLIED",op,{node_id:n,value:{table_match:d.table_hash===this.anchorHash}});}
    if(op===OP.KEYFRAME){const n=d.node_id,prev=this.peers.get(n),hash=prev?prev.table_hash:0,hello=prev?prev.hello_expires_at_ms:null,caps=prev?(prev.caps_mask||0):0;
      this.peers.set(n,{node_id:n,table_hash:hash,caps_mask:caps,expires_at_ms:nowMs+this.peerLeaseMs,hello_expires_at_ms:hello,last_keyframe:d});
      this.expiredPeers.delete(n);const point=[d.lat_e7,d.lon_e7,d.tick];this.gps.set(n,point);return this.result("APPLIED",op,{node_id:n,value:point});}
    if(op===OP.WEB_OPEN){const n=d.node_id,p=d.page_id,t=d.tpl_id;if(!this.templates.has(t))return this.result("DROP_PREREQ_MISMATCH",op,{node_id:n,page_id:p,detail:"template not installed"});
      const key=pageKey(n,p);this.pages.set(key,{node_id:n,page_id:p,template_id:t,expires_at_ms:nowMs+this.pageLeaseMs,slots:new Map()});this.expiredPages.delete(key);return this.result("APPLIED",op,{node_id:n,page_id:p});}
    if(op===OP.TABLE_PTR){const a=this.anchors[d.anchor_idx],lat=a[0]+d.dy_i16,lon=a[1]+d.dx_i16;
      if(lat < -900000000||lat>900000000||lon < -1800000000||lon>1800000000)return this.result("DROP_OUT_OF_BOUNDS",op,{node_id:boundPeer.node_id});
      const point=[lat,lon,d.state_id];this.gps.set(boundPeer.node_id,point);return this.result("APPLIED",op,{node_id:boundPeer.node_id,value:point});}
    if(op===OP.FAX_DELTA){const fb=this.fax.get(boundPeer.node_id),start=d.row_y*10;for(let i=0;i<10;i++)fb[start+i]^=d.xor_mask[i];
      return this.result("APPLIED",op,{node_id:boundPeer.node_id,value:fb.slice()});}
    if(op===OP.WEB_PATCH||op===OP.WEB_PATCH_EX){const raw=d.utf8_bytes;let value;
      const template=this.templates.get(pageEntry.template_id);
      const encoding=template.slotEncodings.get(d.slot_id)||"utf8";
      if(encoding==="atom-bundle-64x-v1"){
        const dictionary=this.dictionaries.get(template.dictionaryId);
        const expansion=this.bundleExpansions.get(pageEntry.template_id+":"+d.slot_id);
        if(!dictionary||!expansion)
          return this.result("DROP_PREREQ_MISMATCH",op,{node_id:pageEntry.node_id,page_id:d.page_id,slot_id:d.slot_id,detail:"64x profile assets unavailable"});
        try{
          const runtime=new RP13AtomRuntime(dictionary.version,[...dictionary.atoms.values()]);
          const decoded=runtime.decode64x(raw,expansion.minDictVersion);
          let staged=null;
          const expand=(variant,tokens)=>{
            const mapping=expansion.table[variant];
            staged=mapping?mapping[JSON.stringify(tokens)]??null:null;
            return staged;
          };
          const result=runtime.applyPatchExPayload({
            payload:raw,slotId:d.slot_id,slotProfile:SlotProfile.ATOM_BUNDLE_64X_V1,
            minDictVersion:expansion.minDictVersion,allowedSlots:template.slots,
            pageSlots:pageEntry.slots,expand64xFn:expand
          });
          if(result!== "APPLIED")
            return this.result(result,op,{node_id:pageEntry.node_id,page_id:d.page_id,slot_id:d.slot_id,detail:"64x profile validation failed"});
          value={variant_64:decoded.variant64,tokens:decoded.tokens,updates:staged};
        }catch{
          return this.result("DROP_PREREQ_MISMATCH",op,{node_id:pageEntry.node_id,page_id:d.page_id,slot_id:d.slot_id,detail:"64x profile/dictionary mismatch"});
        }
      }else if(encoding==="atom-sentinel-v1"){
        const dictionary=this.dictionaries.get(template.dictionaryId);
        if(!dictionary||raw[0]!==0xFF)
          return this.result("DROP_PREREQ_MISMATCH",op,{node_id:pageEntry.node_id,page_id:d.page_id,slot_id:d.slot_id,detail:"atom-sentinel-v1 profile mismatch"});
        try{value=dictionary.decodeSlot(raw);}
        catch{return this.result("DROP_PREREQ_MISMATCH",op,{node_id:pageEntry.node_id,page_id:d.page_id,slot_id:d.slot_id,detail:"atom-sentinel-v1 dictionary mismatch"});}
        pageEntry.slots.set(d.slot_id,value);
      }else{
        if(raw[0]===0xFF)
          return this.result("DROP_MALFORMED",op,{node_id:pageEntry.node_id,page_id:d.page_id,slot_id:d.slot_id,detail:"0xFF is invalid in UTF-8 literal profile"});
        const zero=raw.indexOf(0),payload=raw.slice(0,zero<0?raw.length:zero);
        try{value=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(payload);}
        catch{return this.result("DROP_MALFORMED",op,{node_id:pageEntry.node_id,page_id:d.page_id,slot_id:d.slot_id,detail:"invalid UTF-8 literal"});}
        pageEntry.slots.set(d.slot_id,value);
      }
      if(op===OP.WEB_PATCH_EX)pageEntry.expires_at_ms=nowMs+this.pageLeaseMs;
      return this.result("APPLIED",op,{node_id:pageEntry.node_id,page_id:d.page_id,slot_id:d.slot_id,value});}
    if(op===OP.WEB_ACTION)return this.result("APPLIED",op,{node_id:pageEntry.node_id,page_id:d.page_id,value:{action_id:d.btn_id,sender_id:d.sender_id,args:d.arg_bytes}});
    return this.result("DROP_MALFORMED",op);
  }
  expiredPagesHasPage(pageId){for(const key of this.expiredPages)if(Number(key.split(":")[1])===pageId)return true;return false;}
}
