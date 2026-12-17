import test from"node:test";import assert from"node:assert/strict";import{MapStore}from"../map-store.js";import{buildScene}from"../map-scene-builder.js";
test("scene separates unmapped topology from points",()=>{const s=new MapStore();s.upsertNode({id:"a",lat:34,lon:-118});s.upsertNode({id:"b"});const x=buildScene(s.snapshot());assert.equal(x.nodes.length,2);assert.equal(x.unmapped,1);});
