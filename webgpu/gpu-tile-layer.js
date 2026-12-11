/* WebGPU raster tile underlay. Tile pixels upload directly into GPU textures; no Canvas2D composition or readback. */
const TILE_WGSL = `
struct VertexOut {
  @builtin(position) position: vec4<f32>,
  @location(0) uv: vec2<f32>,
};
@group(0) @binding(0) var tileTexture: texture_2d<f32>;
@group(0) @binding(1) var tileSampler: sampler;
@vertex fn vs(@location(0) position: vec2<f32>, @location(1) uv: vec2<f32>) -> VertexOut {
  var out: VertexOut;
  out.position = vec4<f32>(position, 0.0, 1.0);
  out.uv = uv;
  return out;
}
@fragment fn fs(input: VertexOut) -> @location(0) vec4<f32> {
  return textureSample(tileTexture, tileSampler, input.uv);
}
`;

export function tileQuadVertices(x, y, width, height, viewportWidth, viewportHeight) {
  if (![x,y,width,height,viewportWidth,viewportHeight].every(Number.isFinite) ||
      width <= 0 || height <= 0 || viewportWidth <= 0 || viewportHeight <= 0) {
    throw new RangeError("Tile and viewport dimensions must be finite and positive.");
  }
  const left = x / viewportWidth * 2 - 1;
  const right = (x + width) / viewportWidth * 2 - 1;
  const top = 1 - y / viewportHeight * 2;
  const bottom = 1 - (y + height) / viewportHeight * 2;
  return new Float32Array([
    left,top,0,0, right,top,1,0, left,bottom,0,1,
    left,bottom,0,1, right,top,1,0, right,bottom,1,1
  ]);
}

export class RP13GPUTileLayer {
  constructor({device, canvas, onStatus=()=>{}, onError=()=>{}}) {
    this.device=device; this.canvas=canvas; this.onStatus=onStatus; this.onError=onError; this.disabled=false;
    this.context=null; this.pipeline=null; this.sampler=null;
    this.textures=new Map(); this.visible=[]; this.vertexBuffer=null;
    this.width=1; this.height=1; this.format=null; this.destroyed=false; this.stats={uploads:0,cacheHits:0,cacheMisses:0,evictions:0,drawCalls:0,renderCount:0,lastRenderMs:0,totalUploadBytes:0};
  }
  async init() {
    this.context=this.canvas.getContext("webgpu");
    if (!this.context) throw new Error("WebGPU tile canvas unavailable.");
    this.format=navigator.gpu.getPreferredCanvasFormat();
    this.context.configure({device:this.device,format:this.format,alphaMode:"opaque"});
    const module=this.device.createShaderModule({code:TILE_WGSL});
    const info=await module.getCompilationInfo();
    const errors=info.messages.filter(m=>m.type==="error");
    if(errors.length) throw new Error("Tile WGSL compilation failed: "+errors.map(e=>e.message).join("; "));
    const layout=this.device.createBindGroupLayout({entries:[
      {binding:0,visibility:GPUShaderStage.FRAGMENT,texture:{sampleType:"float"}},
      {binding:1,visibility:GPUShaderStage.FRAGMENT,sampler:{type:"filtering"}}
    ]});
    this.pipeline=this.device.createRenderPipeline({
      layout:this.device.createPipelineLayout({bindGroupLayouts:[layout]}),
      vertex:{module,entryPoint:"vs",buffers:[{arrayStride:16,attributes:[
        {shaderLocation:0,offset:0,format:"float32x2"},
        {shaderLocation:1,offset:8,format:"float32x2"}
      ]}]},
      fragment:{module,entryPoint:"fs",targets:[{format:this.format}]},
      primitive:{topology:"triangle-list"}
    });
    this.layout=layout;
    this.sampler=this.device.createSampler({magFilter:"linear",minFilter:"linear"});
    this.resize(this.canvas.width||1,this.canvas.height||1);
    return this;
  }
  resize(width,height) {
    this.width=Math.max(1,width|0); this.height=Math.max(1,height|0);
    this.render();
  }
  textureFor(tile) {
    let entry=this.textures.get(tile.key);
    if(entry){this.stats.cacheHits++;return entry;}
    this.stats.cacheMisses++;
    const texture=this.device.createTexture({
      size:{width:256,height:256,depthOrArrayLayers:1},
      format:"rgba8unorm",
      usage:GPUTextureUsage.TEXTURE_BINDING|GPUTextureUsage.COPY_DST
    });
    try {
      this.device.queue.copyExternalImageToTexture(
        {source:tile.image||tile.img},
        {texture},
        {width:256,height:256}
      );
      const bindGroup=this.device.createBindGroup({layout:this.layout,entries:[
        {binding:0,resource:texture.createView()},
        {binding:1,resource:this.sampler}
      ]});
      entry={texture,bindGroup};this.textures.set(tile.key,entry);this.stats.uploads++;this.stats.totalUploadBytes+=256*256*4;
      return entry;
    } catch(error) {
      texture.destroy();
      throw error;
    }
  }
  setTiles(tiles,width=this.width,height=this.height) {
    this.visible=Array.isArray(tiles)?tiles.slice():[];
    this.width=Math.max(1,width|0);this.height=Math.max(1,height|0);
    this.render();
  }
  render() {
    if(!this.pipeline||!this.context||this.disabled||this.destroyed)return;
    const started=globalThis.performance?.now?.()??Date.now();
    let next=null;
    try {
      const visible=this.visible.filter(t=>t&&(t.image||t.img));
      const packed=new Float32Array(visible.length*24);
      visible.forEach((tile,i)=>packed.set(
        tileQuadVertices(tile.x,tile.y,tile.width||256,tile.height||256,this.width,this.height),i*24
      ));
      next=packed.length?this.device.createBuffer({
        size:packed.byteLength,usage:GPUBufferUsage.VERTEX|GPUBufferUsage.COPY_DST
      }):null;
      if(next)this.device.queue.writeBuffer(next,0,packed);
      const encoder=this.device.createCommandEncoder();
      const pass=encoder.beginRenderPass({colorAttachments:[{
        view:this.context.getCurrentTexture().createView(),
        clearValue:{r:0.035,g:0.075,b:0.09,a:1},loadOp:"clear",storeOp:"store"
      }]});
      if(next){
        pass.setPipeline(this.pipeline);pass.setVertexBuffer(0,next);
        visible.forEach((tile,i)=>{
          const entry=this.textureFor(tile);
          pass.setBindGroup(0,entry.bindGroup);
          pass.draw(6,1,i*6,0);this.stats.drawCalls++;
        });
      }
      pass.end();this.device.queue.submit([encoder.finish()]);
      const previous=this.vertexBuffer;this.vertexBuffer=next;next=null;
      if(previous)this.device.queue.onSubmittedWorkDone().then(()=>previous.destroy()).catch(()=>previous.destroy());
      if(this.textures.size>96){
        const keep=new Set(visible.map(t=>t.key)),retired=[];
        for(const [key,entry] of this.textures){
          if(this.textures.size<=72)break;
          if(!keep.has(key)){retired.push(entry.texture);this.textures.delete(key);}
        }
        if(retired.length){this.stats.evictions+=retired.length;this.device.queue.onSubmittedWorkDone().then(()=>retired.forEach(texture=>texture.destroy())).catch(()=>retired.forEach(texture=>texture.destroy()));}
      }
      this.stats.renderCount++;this.stats.lastRenderMs=(globalThis.performance?.now?.()??Date.now())-started;
    } catch(error) {
      if(next){const release=()=>next?.destroy();this.device.queue.onSubmittedWorkDone().then(release).catch(release);}
      this.disabled=true;
      this.onStatus("GPU tile upload/render failed: "+error.message+" · using the CPU map layer.");
      this.onError(error);
    }
  }
  report(){return {...this.stats,cacheEntries:this.textures.size,visibleTiles:this.visible.length,renderer:"webgpu",disabled:this.disabled,destroyed:this.destroyed};}
  destroy() {
    if(this.destroyed)return Promise.resolve();
    this.destroyed=true;this.disabled=true;
    const vertex=this.vertexBuffer,textures=[...this.textures.values()].map(entry=>entry.texture);
    this.vertexBuffer=null;this.textures.clear();this.visible=[];
    const release=()=>{vertex?.destroy();for(const texture of textures)texture.destroy();};
    return this.device.queue.onSubmittedWorkDone().then(release).catch(release);
  }
}
