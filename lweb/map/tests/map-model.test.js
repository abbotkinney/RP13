import test from"node:test";import assert from"node:assert/strict";import{normalizeNode,normalizeLink,normalizeObservation}from"../map-model.js";
test("validates identity and coordinates",()=>{assert.throws(()=>normalizeNode({lat:1,lon:2}),/id/);assert.throws(()=>normalizeNode({id:"x",lat:91,lon:2}),/coordinates/);assert.equal(normalizeNode({id:"x"}).authorization,"not-authorized");});
test("supports topology without geography",()=>assert.equal(normalizeNode({id:"x"}).lat,null));
test("rejects self links",()=>assert.throws(()=>normalizeLink({id:"e",from:"a",to:"a"})));
test("observation has explicit evidence and memory",()=>{const o=normalizeObservation({id:"o",subject:"n",kind:"heard"});assert.equal(o.evidence,"observed");assert.equal(o.memory,"encounter");});
