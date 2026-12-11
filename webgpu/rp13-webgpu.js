/* RP13 WebGPU receiver. Wire bytes are unchanged; CPU helpers remain the oracle. */
const WGSL = `
struct Params { count:u32, anchor_count:u32, framebuffer_rows:u32, _pad:u32 };
@group(0) @binding(0) var<storage,read> frames:array<vec4<u32>>;
@group(0) @binding(1) var<storage,read> anchors:array<vec2<i32>>;
@group(0) @binding(2) var<storage,read_write> output:array<vec4<i32>>;
@group(0) @binding(3) var<uniform> params:Params;
@group(0) @binding(4) var<storage,read_write> framebuffer:array<atomic<u32>>;
@group(0) @binding(5) var<storage,read_write> history:array<vec4<i32>>;
@group(0) @binding(6) var<storage,read_write> historyCounter:array<atomic<u32>>;
fn s16(v:u32)->i32 { let n=i32(v&65535u); return select(n,n-65536,(n&32768)!=0); }
@compute @workgroup_size(64)
fn resolve(@builtin(global_invocation_id) gid:vec3<u32>) {
 let i=gid.x; if(i>=params.count){return;}
 let a=frames[i].x;let b=frames[i].y;let c=frames[i].z;let d=frames[i].w;
 let mode=(a>>28u)&15u;let node=(a>>24u)&15u;
 var status=0;var lat=0;var lon=0;
 if(mode==1u){
  lat=bitcast<i32>(((a&255u)<<24u)|(b>>8u));
  lon=bitcast<i32>(((b&255u)<<24u)|(c>>8u));
  if(lat < -900000000 || lat > 900000000 || lon < -1800000000 || lon > 1800000000){status=-1;}else{status=1;}
 }else if(mode==2u){
  let idx=(a>>8u)&65535u;
  let dx=s16(((a&255u)<<8u)|(b>>24u));let dy=s16((b>>8u)&65535u);
  if(idx>=params.anchor_count){status=-2;}else{
   let anchor=anchors[idx];lon=anchor.y+dx;lat=anchor.x+dy;
   if(lat < -900000000 || lat > 900000000 || lon < -1800000000 || lon > 1800000000){status=-3;}else{status=2;}
  }
 }else if(mode==3u){
  let row=(a>>8u)&65535u;
  if(row>=params.framebuffer_rows){status=-5;}else{
   // Pack payload bytes 3..12 in native little-endian storage-word order.
   let m0=(a&255u)|((b&255u)<<8u)|(((b>>8u)&255u)<<16u)|(((b>>16u)&255u)<<24u);
   let m1=((b>>24u)&255u)|((c&255u)<<8u)|(((c>>8u)&255u)<<16u)|(((c>>16u)&255u)<<24u);
   let m2=((c>>24u)&255u)|(((d>>24u)&255u)<<8u);
   atomicXor(&framebuffer[row*3u],m0);atomicXor(&framebuffer[row*3u+1u],m1);atomicXor(&framebuffer[row*3u+2u],m2);
   status=3;lat=i32(row);
  }
 }else{status=-4;}
 output[i]=vec4<i32>(status,i32(node),lat,lon);
 if(status==1||status==2){let slot=atomicAdd(&historyCounter[0],1u)%256u;history[slot]=vec4<i32>(status,i32(node),lat,lon);}
}`;
const FRAME_BYTES=13, MAX_BATCH=4096;
export class RP13WebGPU {
 constructor({anchors,onStatus=()=>{}}){this.anchors=anchors;this.onStatus=onStatus;this.device=null;this.pipeline=null;this.anchorBuffer=null;this.framebufferBuffer=null;this.frameBuffer=null;this.outputBuffer=null;this.paramsBuffer=null;this.historyBuffer=null;this.historyCounterBuffer=null;this.capacity=0;this.lastCount=0;}
 async init(){
  if(!navigator.gpu)throw new Error("WebGPU unavailable; CPU fallback required.");
  const adapter=await navigator.gpu.requestAdapter();if(!adapter)throw new Error("No WebGPU adapter.");
  this.device=await adapter.requestDevice();this.device.lost.then(i=>this.onStatus("GPU device lost: "+i.message));
  const mod=this.device.createShaderModule({code:WGSL});
  const compilation=await mod.getCompilationInfo(),errors=compilation.messages.filter(m=>m.type==="error");
  if(errors.length)throw new Error("RP13 WGSL compile failed: "+errors.map(e=>e.message).join("; "));
  this.pipeline=this.device.createComputePipeline({layout:"auto",compute:{module:mod,entryPoint:"resolve"}});
  const packed=new Int32Array(this.anchors.length*2);
  this.anchors.forEach((a,i)=>{packed[i*2]=a.lat;packed[i*2+1]=a.lon;});
  this.anchorBuffer=this.device.createBuffer({size:packed.byteLength,usage:GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST});
  this.device.queue.writeBuffer(this.anchorBuffer,0,packed);
  this.framebufferBuffer=this.device.createBuffer({size:60*3*4,usage:GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST});
  this.paramsBuffer=this.device.createBuffer({size:16,usage:GPUBufferUsage.UNIFORM|GPUBufferUsage.COPY_DST});
  this.historyBuffer=this.device.createBuffer({size:256*16,usage:GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST});
  this.historyCounterBuffer=this.device.createBuffer({size:4,usage:GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST});
  this.device.queue.writeBuffer(this.historyBuffer,0,new Int32Array(256*4));this.device.queue.writeBuffer(this.historyCounterBuffer,0,new Uint32Array([0]));
  this.device.queue.writeBuffer(this.framebufferBuffer,0,new Uint32Array(180));
  this.onStatus("WebGPU ready · "+this.anchors.length+" anchors resident on GPU.");return this;
 }
 ensureCapacity(count){
  if(count<=this.capacity)return;
  const cap=Math.min(MAX_BATCH,Math.max(64,2**Math.ceil(Math.log2(count))));
  const oldFrames=this.frameBuffer,oldOutput=this.outputBuffer;
  this.frameBuffer=this.device.createBuffer({size:cap*16,usage:GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST});
  this.outputBuffer=this.device.createBuffer({size:cap*16,usage:GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_SRC});
  if(oldFrames||oldOutput)this.device.queue.onSubmittedWorkDone().then(()=>{oldFrames?.destroy();oldOutput?.destroy();}).catch(()=>{oldFrames?.destroy();oldOutput?.destroy();});
  this.capacity=cap;
 }
 async resolveBatch(inputFrames,{readback=false}={}){
  if(!this.device)throw new Error("Call init() first.");
  if(!Array.isArray(inputFrames)||!inputFrames.length)return {count:0,results:[]};
  const count=inputFrames.length;if(count>MAX_BATCH)throw new RangeError("Batch exceeds "+MAX_BATCH+" frames.");
  const packed=new Uint32Array(count*4);
  for(let i=0;i<count;i++){
   const f=inputFrames[i] instanceof Uint8Array?inputFrames[i]:new Uint8Array(inputFrames[i]);
   if(f.byteLength!==FRAME_BYTES)throw new Error("Every RP13 frame must be exactly 13 bytes.");
   const word=o=>(((f[o]||0)<<24)|((f[o+1]||0)<<16)|((f[o+2]||0)<<8)|(f[o+3]||0))>>>0;
   packed[i*4]=word(0);packed[i*4+1]=word(4);packed[i*4+2]=word(8);packed[i*4+3]=((f[12]||0)<<24)>>>0;
  }
  this.ensureCapacity(count);
  this.device.queue.writeBuffer(this.frameBuffer,0,packed);
  this.device.queue.writeBuffer(this.paramsBuffer,0,new Uint32Array([count,this.anchors.length,60,0]));
  const bind=this.device.createBindGroup({layout:this.pipeline.getBindGroupLayout(0),entries:[
   {binding:0,resource:{buffer:this.frameBuffer}},{binding:1,resource:{buffer:this.anchorBuffer}},
   {binding:2,resource:{buffer:this.outputBuffer}},{binding:3,resource:{buffer:this.paramsBuffer}},
   {binding:4,resource:{buffer:this.framebufferBuffer}},{binding:5,resource:{buffer:this.historyBuffer}},{binding:6,resource:{buffer:this.historyCounterBuffer}}
  ]});
  const enc=this.device.createCommandEncoder(),pass=enc.beginComputePass();pass.setPipeline(this.pipeline);pass.setBindGroup(0,bind);pass.dispatchWorkgroups(Math.ceil(count/64));pass.end();
  let read=null;if(readback){read=this.device.createBuffer({size:count*16,usage:GPUBufferUsage.COPY_DST|GPUBufferUsage.MAP_READ});enc.copyBufferToBuffer(this.outputBuffer,0,read,0,count*16);}
  this.device.queue.submit([enc.finish()]);this.lastCount=count;
  if(!read)return {count,results:null,outputBuffer:this.outputBuffer,framebufferBuffer:this.framebufferBuffer,historyBuffer:this.historyBuffer};
  await read.mapAsync(GPUMapMode.READ);const raw=new Int32Array(read.getMappedRange().slice(0));read.unmap();read.destroy();
  const results=Array.from({length:count},(_,i)=>({status:raw[i*4],node:raw[i*4+1],lat_e7:raw[i*4+2],lon_e7:raw[i*4+3]}));
  return {count,results,outputBuffer:this.outputBuffer,framebufferBuffer:this.framebufferBuffer,historyBuffer:this.historyBuffer};
 }
 destroy(){for(const b of [this.anchorBuffer,this.framebufferBuffer,this.frameBuffer,this.outputBuffer,this.paramsBuffer,this.historyBuffer,this.historyCounterBuffer])b?.destroy();this.device?.destroy();this.device=null;}
}
export function packScanlineWords(frame){
 const f=frame instanceof Uint8Array?frame:new Uint8Array(frame);
 if(f.length!==13)throw new Error("RP13 frame must be exactly 13 bytes");
 if((f[0]>>>4)!==3)throw new Error("Not an XOR scanline");
 const b=i=>f[i]>>>0;
 return new Uint32Array([
  (b(3)|(b(4)<<8)|(b(5)<<16)|(b(6)<<24))>>>0,
  (b(7)|(b(8)<<8)|(b(9)<<16)|(b(10)<<24))>>>0,
  (b(11)|(b(12)<<8))>>>0
 ]);
}
export function applyXORCPU(frame,fb,width=80,height=60){
 const f=frame instanceof Uint8Array?frame:new Uint8Array(frame);
 if(f.length!==FRAME_BYTES)throw new Error("RP13 frame must be exactly 13 bytes");
 if((f[0]>>>4)!==3)throw new Error("Not an XOR scanline");
 if(!(fb instanceof Uint8Array)||fb.length!==height*10||width!==80)throw new Error("Expected 80x60 bit-packed framebuffer");
 const v=new DataView(f.buffer,f.byteOffset,f.byteLength),row=v.getUint16(1,false);if(row>=height)throw new Error("Scanline row out of range");
 for(let i=0;i<10;i++)fb[row*10+i]^=f[3+i];return row;
}
export function resolveCPU(frame,anchors){
 const f=frame instanceof Uint8Array?frame:new Uint8Array(frame);if(f.length!==13)throw new Error("RP13 frame must be exactly 13 bytes");
 const v=new DataView(f.buffer,f.byteOffset,f.byteLength),mode=f[0]>>>4,node=f[0]&15;
 if(mode===1){const lat_e7=v.getInt32(3,false),lon_e7=v.getInt32(7,false);if(lat_e7< -900000000||lat_e7>900000000||lon_e7< -1800000000||lon_e7>1800000000)throw new Error("Absolute coordinate out of range");return{status:1,node,lat_e7,lon_e7};}
 if(mode===2){const idx=v.getUint16(1,false);if(idx>=anchors.length)throw new Error("Unknown anchor index");const lat_e7=anchors[idx].lat+v.getInt16(5,false),lon_e7=anchors[idx].lon+v.getInt16(3,false);if(lat_e7< -900000000||lat_e7>900000000||lon_e7< -1800000000||lon_e7>1800000000)throw new Error("Resolved coordinate out of range");return{status:2,node,lat_e7,lon_e7};}
 if(mode===3)return{status:3,node,row:v.getUint16(1,false)};
 throw new Error("Unsupported RP13 mode "+mode);
}
