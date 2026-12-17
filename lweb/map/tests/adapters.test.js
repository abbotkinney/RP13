import test from"node:test";import assert from"node:assert/strict";import{fromAdmittedRP13Event}from"../adapters/rp13.js";import{fromCMOM}from"../adapters/cmom.js";import{fromRLink}from"../adapters/rlink.js";
test("RP13 rejects unadmitted events",()=>assert.equal(fromAdmittedRP13Event({accepted:false}).accepted,false));
test("RP13 accepts only applied engine result",()=>{const r=fromAdmittedRP13Event({accepted:true,outcome:{applied:true,reason:{value:"APPLIED"},node_id:7,opcode:33}},{now:1000});assert.equal(r.accepted,true);});
test("CMOM imports explicit records",()=>{const b=fromCMOM({nodes:[{id:"a"},{id:"b"}],links:[{id:"ab",from:"a",to:"b"}]});assert.equal(b.links.length,1);});
test("R-LINK remains non-authoritative",()=>{const b=fromRLink({nodes:[{id:"a"}]});assert.equal(b.nodes[0].authorization,"not-authorized");});
