import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {decodeReversePointer} from "../integrations/reverse_pointer.mjs";
const vectors=JSON.parse(readFileSync(new URL("../vectors/reverse_pointer_v1.json",import.meta.url),"utf8"));
const bytes=h=>new Uint8Array(h.match(/../g).map(x=>parseInt(x,16)));
test("JavaScript RP13 decoder conforms to shared v1 vectors",()=>{
 for(const v of vectors.cases){
  if(v.expected_error){
   let caught;
   try { decodeReversePointer(bytes(v.frame_hex),vectors.anchors); } catch(e) { caught=e; }
   assert.ok(caught,v.id);
   assert.equal(caught.message,v.expected_error,v.id);
   continue;
  }
  const got=decodeReversePointer(bytes(v.frame_hex),vectors.anchors);
  for(const [k,value] of Object.entries(v.expected)){
   assert.equal(k==="aux_hex"?Buffer.from(got.aux).toString("hex"):got[k],value,v.id);
  }
 }
});
