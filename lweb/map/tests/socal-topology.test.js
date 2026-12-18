import test from "node:test";
import assert from "node:assert/strict";
import {LWebMapEngine} from "../map-engine.js";
test("SoCal crawl imports as third-party nodes and graph links",()=>{
 const e=new LWebMapEngine(),now=Date.now();
 e.importSoCalSnapshot({schema:"bluebox.socal/1",built:new Date(now).toISOString(),sources:{meshtastic:"meshmap.net"},nodes:[
  {id:"mt:1",name:"Repeater",net:"meshtastic",kind:"router",infra:true,lat:34,lon:-118,seen:now/1000},
  {id:"mt:2",name:"Client",net:"meshtastic",kind:"client",infra:false,lat:34.01,lon:-118.01,seen:now/1000}
 ],links:[{a:"mt:1",b:"mt:2",km:1,kind:"observed",evidence_grade:"B",last_seen_ms:now}]});
 const s=e.snapshot();assert.equal(s.nodes.length,2);assert.equal(s.links.length,1);
 assert.equal(s.nodes[0].trust,"third-party-unverified");assert.equal(s.nodes[0].authorization,"not-authorized");
 assert.equal(e.route("mt:1","mt:2",now).grades[0],"B");
});
test("local RP13 and external crawl records coexist in one topology",()=>{
 const e=new LWebMapEngine();
 e.importBundle({nodes:[{id:"rp13:9",label:"Phone",source:"rp13-engine"}]},{source:"rp13-engine"});
 e.importSoCalSnapshot({schema:"bluebox.socal/1",nodes:[{id:"mt:3",name:"Radio",net:"meshtastic",lat:34,lon:-118,seen:1000}],links:[]});
 assert.deepEqual(new Set(e.snapshot().nodes.map(n=>n.id)),new Set(["rp13:9","mt:3"]));
});
