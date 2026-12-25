import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import {StateEngine,OP,crc32,AtomDictionary,appendMnpBridge} from "../rp13_state_engine.js";
const vectors=JSON.parse(fs.readFileSync(new URL("../vectors.json",import.meta.url),"utf8"));
const anchor=(lat,lon)=>{const b=new Uint8Array(8),v=new DataView(b.buffer);v.setInt32(0,lat,false);v.setInt32(4,lon,false);return b;};

function compileAtoms(phrases,version=1){
 const encoder=new TextEncoder(),parts=phrases.map(x=>encoder.encode(x));
 const poolLength=parts.reduce((n,x)=>n+x.length,0),body=new Uint8Array(phrases.length*4+poolLength);
 const dv=new DataView(body.buffer);let offset=0,at=phrases.length*4;
 parts.forEach((part,i)=>{dv.setUint16(i*4,offset,false);dv.setUint16(i*4+2,part.length,false);body.set(part,at);at+=part.length;offset+=part.length;});
 const blob=new Uint8Array(12+body.length);blob.set([0x52,0x50,0x41,0x54,version,0,phrases.length>>8,phrases.length&255]);
 const out=new DataView(blob.buffer);out.setUint32(8,crc32(body),false);blob.set(body,12);return blob;
}

const cat=(...xs)=>{const b=new Uint8Array(xs.reduce((n,x)=>n+x.length,0));let o=0;for(const x of xs){b.set(x,o);o+=x.length;}return b;};
const u16=n=>new Uint8Array([n>>8,n&255]);
function frame(op,body){return cat(new Uint8Array([op]),body);}
const hello=(id,hash,caps=0)=>frame(OP.HELLO,cat(u16(id),u16(caps),new Uint8Array([hash>>>24,(hash>>>16)&255,(hash>>>8)&255,hash&255]),new Uint8Array(4)));
const open=(page,tpl,node)=>frame(OP.WEB_OPEN,cat(new Uint8Array([page,tpl]),u16(node),new Uint8Array([0,0,110,111,100,101,0,0])));
const patchEx=(node,page,slot,value)=>{const raw=new TextEncoder().encode(value),body=new Uint8Array(12);body.set(u16(node));body[2]=page;body[3]=slot;body.set(raw.slice(0,8),4);return frame(OP.WEB_PATCH_EX,body);};
function build(spec,hash){switch(spec.op){
 case "HELLO":return hello(spec.node_id,spec.table_hash==="$LOCAL_CRC32"?hash:spec.table_hash==="$LOCAL_CRC32_XOR_1"?(hash^1)>>>0:spec.table_hash);
 case "WEB_OPEN":return open(spec.page_id,spec.template_id,spec.node_id);
 case "WEB_PATCH":{const body=new Uint8Array(12);body[0]=spec.page_id;body[1]=spec.slot_id;body[2]=spec.chunk_idx??0;body.set(new TextEncoder().encode(spec.value??"").slice(0,9),3);return frame(OP.WEB_PATCH,body);}
 case "WEB_PATCH_EX":return patchEx(spec.node_id,spec.page_id,spec.slot_id,spec.value??"");
 case "WEB_ACTION":{const body=new Uint8Array(12);body[0]=spec.page_id;body[1]=spec.btn_id;body.set(u16(spec.sender_id),2);return frame(OP.WEB_ACTION,body);}
 case "TABLE_PTR":{const body=new Uint8Array(12);body.set(u16(spec.anchor_idx),0);return frame(OP.TABLE_PTR,body);}
 default:throw Error(spec.op);
}}

test("14-byte RP13 plus MNP byte preserves base frame and reaches JS engine",()=>{
 const a=anchor(340000000,-1184000000),e=new StateEngine(a);
 const base=hello(7,crc32(a)),packet=appendMnpBridge(base,1,1,2);
 assert.equal(base.length,13);assert.equal(packet.length,14);
 assert.deepEqual(packet.slice(0,13),base);
 const r=e.applyFrame(packet,1000,{node_id:7});
 assert.equal(r.reason,"APPLIED");
 assert.deepEqual(r.mnp,{bridge:0x1a,verb:1,polarity:1,context:2});
});

test("CRC-32 matches Python anchor CRC",()=>assert.equal(crc32(anchor(340000000,-1184000000)),0xd8d1dcea));
test("machine-readable admission vectors match Python",()=>{
 for(const v of vectors.admission_vectors){const e=new StateEngine(anchor(340000000,-1184000000),{peerLeaseMs:v.peer_lease_ms??45000,pageLeaseMs:v.page_lease_ms??60000});
 e.registerTemplate(1,[1,2],[1]);let now=v.initial_now_ms,hash=e.anchorHash;
 for(const s of v.setup){const r=e.apply(build(s,hash),s.at_ms??now,s.peer_id??null);assert.equal(r.reason,"APPLIED",v.name+" setup "+s.op);}
 now+=v.advance_ms??0;const r=e.apply(build(v.frame,hash),now,v.frame.peer_id??null);assert.equal(r.reason,v.expected,v.name);}
});
test("state digest golden vectors match Python",()=>{
 for(const v of vectors.state_digest_vectors){const e=new StateEngine(Uint8Array.from(Buffer.from(v.anchors_hex,"hex")),{peerLeaseMs:v.peer_lease_ms,pageLeaseMs:v.page_lease_ms});
 for(const t of v.templates)e.registerTemplate(t.template_id,t.slots,t.actions);
 for(const item of v.frames){const r=e.apply(Uint8Array.from(Buffer.from(item.hex,"hex")),item.at_ms);assert.equal(r.reason,item.expected,v.name);}
 assert.deepEqual(e.stateDigest(),v.expected_state,v.name);}
});
test("WEB_PATCH_EX is host-attributed and legacy patch collision is rejected",()=>{
 const e=new StateEngine(anchor(1,2));e.registerTemplate(1,[1,2],[1]);
 assert.equal(e.apply(open(1,1,7),1000).reason,"APPLIED");assert.equal(e.apply(open(1,1,42),1000).reason,"APPLIED");
 const legacy=new Uint8Array([0x21,1,1,0,120,0,0,0,0,0,0,0,0]);
 assert.equal(e.apply(legacy,1001).reason,"DROP_AMBIGUOUS_HOST");
 assert.equal(e.apply(patchEx(42,1,2,"VENICE"),1001).reason,"APPLIED");
 assert.equal(e.stateDigest().web_directory.find(x=>x.node_id===42).slots["2"],"VENICE");
});
test("identityless pointer requires peer context and expires exactly at TTL",()=>{
 const a=anchor(1,2),e=new StateEngine(a,{peerLeaseMs:100});const h=e.apply(hello(7,crc32(a)),1000);assert.equal(h.reason,"APPLIED");
 const ptr=frame(OP.TABLE_PTR,new Uint8Array(12));assert.equal(e.apply(ptr,1001).reason,"DROP_AMBIGUOUS_HOST");
 assert.equal(e.apply(ptr,1100,7).reason,"DROP_EXPIRED_LEASE");
});

test("CAP_FAX HELLO creates and preserves baseline; capability removal and expiry clear it",()=>{
 const table=anchor(1,2);
 const e=new StateEngine(table,{peerLeaseMs:100});
 const helloFax=hello(7,crc32(table),0x0004);
 assert.equal(e.apply(helloFax,1000).reason,"APPLIED");
 assert.equal(e.fax.get(7).length,600);
 assert.deepEqual(e.fax.get(7),new Uint8Array(600));

 const custom=Uint8Array.from({length:600},(_,i)=>i&255);
 e.installFaxBaseline(7,custom);
 assert.equal(e.apply(helloFax,1001).reason,"APPLIED");
 assert.deepEqual(e.fax.get(7),custom);

 assert.equal(e.apply(hello(7,0,0),1002).reason,"APPLIED");
 assert.equal(e.fax.has(7),false);

 assert.equal(e.apply(helloFax,2000).reason,"APPLIED");
 e.expire(2100);
 assert.equal(e.fax.has(7),false);
});

test("shared atom payload vectors decode and reject mismatches",()=>{
 for(const v of vectors.atom_payload_vectors){
  const dictionary=AtomDictionary.fromBytes(compileAtoms(v.dictionary,v.dictionary_version===2?2:1));
  const payload=Uint8Array.from(Buffer.from(v.payload_hex,"hex"));
  if(v.expected==="APPLIED")assert.equal(dictionary.decodeSlot(payload),v.expected_text,v.name);
  else assert.throws(()=>dictionary.decodeSlot(payload),v.name);
 }
});
test("template-scoped atom slots update state; failures do not mutate it",()=>{
 const e=new StateEngine(anchor(1,2));const dict=AtomDictionary.fromBytes(compileAtoms(["RAIN","ING","TODAY"]));
 e.registerDictionary("weather-v1",dict);
 e.registerTemplate(1,[1,2],[1],{slotEncodings:{1:"atom-sentinel-v1"},dictionaryId:"weather-v1"});
 assert.equal(e.apply(open(1,1,7),1000).reason,"APPLIED");
 const makePatch=payload=>{const body=new Uint8Array(12);body.set(u16(7));body[2]=1;body[3]=1;body.set(payload,4);return frame(OP.WEB_PATCH_EX,body);};
 const valid=Uint8Array.from(Buffer.from("ff01000100020003","hex"));
 assert.equal(e.apply(makePatch(valid),1010).value,"RAIN ING TODAY");
 const before=e.stateDigest().web_directory[0].slots["1"];
 assert.equal(e.apply(makePatch(Uint8Array.from(Buffer.from("ff02000100000000","hex"))),1020).reason,"DROP_PREREQ_MISMATCH");
 assert.equal(e.apply(makePatch(Uint8Array.from(Buffer.from("ff01000400000000","hex"))),1030).reason,"DROP_PREREQ_MISMATCH");
 assert.equal(e.stateDigest().web_directory[0].slots["1"],before);
});


test("browser StateEngine applies atom-bundle-64x only on its provisioned slot",()=>{
 const e=new StateEngine(anchor(340000000,-1184000000));
 e.registerTemplate(1,[2,3,4,5,6],[],{
  slotEncodings:{"2":"atom-bundle-64x-v1","5":"utf8-literal","6":"atom-sentinel-v1"},
  dictionaryId:"geo-v2"
 });
 e.registerDictionary("geo-v2",new AtomDictionary(2,new Map([
  [1,"CACHE_NEAR"],[2,"NORTH_RIDGE"],[3,"ACTIVE"]
 ]),0));
 const table=Array.from({length:64},()=>({}));
 table[42][JSON.stringify(["CACHE_NEAR","NORTH_RIDGE"])]={
  2:"CACHE_NEAR",3:"NORTH_RIDGE",4:"VARIANT_42"
 };
 e.registerBundleExpansion(1,2,table,2);
 assert.equal(e.apply(open(1,1,10),1000).reason,"APPLIED");
 const patch=(slot,payload)=>frame(OP.WEB_PATCH_EX,cat(u16(10),new Uint8Array([1,slot]),payload));
 const valid=Uint8Array.from(Buffer.from("ff02a80010008000","hex"));
 assert.equal(e.apply(patch(2,valid),1010).reason,"APPLIED");
 const page=e.pages.get("10:1");
 assert.deepEqual(Object.fromEntries(page.slots),{
  2:"CACHE_NEAR",3:"NORTH_RIDGE",4:"VARIANT_42"
 });
 const before=Object.fromEntries(page.slots);
 assert.equal(e.apply(patch(2,Uint8Array.from(Buffer.from("ff02140010000002","hex"))),1020).reason,"DROP_PREREQ_MISMATCH");
 assert.deepEqual(Object.fromEntries(page.slots),before);
 assert.equal(e.apply(patch(6,valid),1030).reason,"DROP_PREREQ_MISMATCH");
 assert.equal(e.apply(patch(5,valid),1040).reason,"DROP_MALFORMED");
 assert.deepEqual(Object.fromEntries(page.slots),before);
});
