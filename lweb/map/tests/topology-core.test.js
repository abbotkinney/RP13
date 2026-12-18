import test from "node:test";
import assert from "node:assert/strict";
import {buildTopology,findPath,edgeState,mergeTopologySnapshots} from "../topology-core.js";
import {LWebMapEngine} from "../map-engine.js";

test("five evidence grades are ordered by initial confidence",()=>{
 const grades=["A","B","C","D","E"].map(evidence_grade=>edgeState({evidence_grade,last_seen_ms:1000},1000).confidence);
 assert.deepEqual(grades,[1,.9,.7,.42,.2]);
});
test("age decay fades stale edges and excludes them from routing",()=>{
 const old=edgeState({evidence_grade:"A",last_seen_ms:0},60*60*1000);
 assert.ok(old.opacity<.2); assert.equal(old.stale,true);
 const t=buildTopology({nodes:[{id:"a"},{id:"b"}],links:[{a:"a",b:"b",evidence_grade:"A",last_seen_ms:0}]},60*60*1000);
 assert.equal(findPath(t,"a","b"),null);
});
test("links without observation timestamps stay unknown and cannot route",()=>{
 const state=edgeState({evidence_grade:"A"},10_000);
 assert.equal(state.stale,true);
 assert.equal(state.confidence,0);
 const t=buildTopology({nodes:[{id:"a"},{id:"b"}],links:[{a:"a",b:"b",evidence_grade:"A"}]},10_000);
 assert.equal(findPath(t,"a","b"),null);
});
test("map adapter does not invent a current timestamp for an undated link",()=>{
 const map=new LWebMapEngine();
 map.importBundle({nodes:[{id:"a"},{id:"b"}],links:[{id:"ab",from:"a",to:"b",evidence:"observed"}]});
 const edge=map.topology(10_000).links[0];
 assert.equal(edge.last_seen_ms,undefined);
 assert.equal(edge.state.stale,true);
 assert.equal(map.route("a","b",10_000),null);
});
test("topology itself selects the path, preferring stronger evidence",()=>{
 const t=buildTopology({nodes:[{id:"a"},{id:"b"},{id:"c"}],links:[
  {a:"a",b:"b",km:2,evidence_grade:"E",last_seen_ms:1000},
  {a:"a",b:"c",km:5,evidence_grade:"A",last_seen_ms:1000},
  {a:"c",b:"b",km:5,evidence_grade:"A",last_seen_ms:1000}
 ]},1000);
 const p=findPath(t,"a","b"); assert.deepEqual(p.edges.map(e=>e.a+"-"+e.b),["a-c","c-b"]);
});
test("unknown endpoints and disconnected graphs have no path",()=>{
 const t=buildTopology({nodes:[{id:"a"},{id:"b"}],links:[]},1000);
 assert.equal(findPath(t,"a","z"),null);assert.equal(findPath(t,"a","b"),null);
});
test("local RP13 and external observations merge into one graph",()=>{
 const merged=mergeTopologySnapshots(
  {source:"rp13",nodes:[{id:"rp13:1",kind:"phone"}],links:[]},
  {source:"meshmap",nodes:[{id:"mt:2",kind:"radio"}],links:[{a:"rp13:1",b:"mt:2",evidence_grade:"C",last_seen_ms:1000}]}
 );
 assert.equal(merged.nodes.length,2);assert.equal(merged.links.length,1);
 assert.equal(findPath(buildTopology(merged,1000),"rp13:1","mt:2").grades[0],"C");
});
test("directed observations cannot be traversed backwards",()=>{
 const t=buildTopology({nodes:[{id:"tx"},{id:"rx"}],links:[
  {a:"tx",b:"rx",directed:true,evidence_grade:"B",last_seen_ms:1000}
 ]},1000);
 assert.ok(findPath(t,"tx","rx"));
 assert.equal(findPath(t,"rx","tx"),null);
});
