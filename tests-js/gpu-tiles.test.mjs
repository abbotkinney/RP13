import test from "node:test";
import assert from "node:assert/strict";
import { tileQuadVertices, RP13GPUTileLayer } from "../webgpu/gpu-tile-layer.js";
import { RP13TileMap } from "../webgpu/tile-map.js";

test("GPU tile quad maps pixel bounds to clip space with top-left UV origin", () => {
  const v = tileQuadVertices(0, 0, 256, 256, 512, 512);
  assert.deepEqual(Array.from(v), [
    -1,1,0,0, 0,1,1,0, -1,0,0,1,
    -1,0,0,1, 0,1,1,0, 0,0,1,1
  ]);
});

test("GPU tile quad positions correctly offset tiles in the viewport", () => {
  const v = tileQuadVertices(256, 256, 256, 256, 512, 512);
  assert.deepEqual(Array.from(v), [
    0,0,0,0, 1,0,1,0, 0,-1,0,1,
    0,-1,0,1, 1,0,1,0, 1,-1,1,1
  ]);
});

test("GPU tile quad rejects invalid dimensions", () => {
  assert.throws(() => tileQuadVertices(0, 0, 256, 256, 0, 512), /finite and positive/);
  assert.throws(() => tileQuadVertices(0, 0, -1, 256, 512, 512), /finite and positive/);
});

test("GPU basemap mode skips duplicate Canvas 2D tile painting and CPU fallback restores it", () => {
  let painted = 0;
  const ctx = {clearRect(){},fillRect(){},drawImage(){painted++;}};
  const map = Object.create(RP13TileMap.prototype);
  Object.assign(map, {
    canvas:{width:256,height:256},ctx,rendererMode:"gpu",
    center:{lat:33.985,lon:-118.469},zoom:10,cache:new Map(),
    visibleTiles:[],queue:[],active:0,inflight:new Set(),wanted:new Set(),version:0,
    onTiles(){},onView(){},template:"",enqueue(){}
  });
  const center=map.world(map.center.lat,map.center.lon);
  const key=map.tileKey(map.zoom,Math.floor(center.x/256),Math.floor(center.y/256));
  map.cache.set(key,{image:"fixture"});
  map.draw();
  assert.equal(painted,0);
  assert.equal(map.visibleTiles.length,1);
  map.setRendererMode("cpu");
  assert.equal(painted,1);
});

test("GPU tile layer reports uploads, cache and draw diagnostics", () => {
  const layer = new RP13GPUTileLayer({device:{queue:{}},canvas:{}});
  layer.stats.uploads=3;layer.stats.cacheHits=5;layer.stats.cacheMisses=3;
  layer.stats.drawCalls=3;layer.stats.totalUploadBytes=786432;
  layer.textures.set("a",{texture:{}});layer.visible=[{key:"a"}];
  const report=layer.report();
  assert.equal(report.uploads,3);
  assert.equal(report.cacheHits,5);
  assert.equal(report.cacheEntries,1);
  assert.equal(report.visibleTiles,1);
  assert.equal(report.totalUploadBytes,786432);
});

test("GPU tile resource destruction waits for submitted work", async () => {
  let released=false,completed=false;
  const layer = new RP13GPUTileLayer({device:{queue:{onSubmittedWorkDone:()=>new Promise(resolve=>{completed=true;resolve();})}},canvas:{}});
  layer.vertexBuffer={destroy(){released=true;}};
  const pending=layer.destroy();
  assert.equal(released,false);
  await pending;
  assert.equal(completed,true);
  assert.equal(released,true);
  assert.equal(layer.report().destroyed,true);
});
