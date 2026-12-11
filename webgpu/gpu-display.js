/* RP13 WebGPU-only display passes. No framebuffer or point readback. */
const MAP_WGSL=`
struct View { cx:f32, cy:f32, span_x:f32, span_y:f32 };
@group(0) @binding(0) var<storage,read> peers:array<vec4<i32>>;
@group(0) @binding(1) var<storage,read> anchors:array<vec2<i32>>;
@group(0) @binding(2) var<uniform> view:View;
@group(0) @binding(3) var<storage,read> gridLines:array<vec4<i32>>;
struct Out { @builtin(position) p:vec4<f32>, @location(0) uv:vec2<f32>, @location(1) color:vec4<f32> };
fn mercY(latE7:i32)->f32 {
 let lat=clamp(f32(latE7)/10000000.0,-85.0511,85.0511)*0.017453292519943295;
 return (1.0-(log2(tan(lat)+1.0/cos(lat))*0.6931471805599453)/3.141592653589793)/2.0;
}
fn project(lat:i32,lon:i32)->vec2<f32>{
 let x=(f32(lon)/10000000.0+180.0)/360.0;
 let y=mercY(lat);
 return vec2<f32>((x-view.cx)/view.span_x*2.0,(view.cy-y)/view.span_y*2.0);
}
@vertex fn peer_vs(@builtin(vertex_index) v:u32,@builtin(instance_index) i:u32)->Out{
 let p=peers[i];let corners=array<vec2<f32>,6>(vec2(-1.0,-1.0),vec2(1.0,-1.0),vec2(-1.0,1.0),vec2(-1.0,1.0),vec2(1.0,-1.0),vec2(1.0,1.0));
 var o:Out;let valid=p.x==1||p.x==2;let center=select(vec2(3.0,3.0),project(p.z,p.w),valid);
 o.p=vec4(center+corners[v]*0.012,0.0,1.0);o.uv=corners[v];
 let hue=f32(p.y&15)/15.0;o.color=vec4(0.2+0.65*hue,0.9-0.35*hue,0.78,1.0);return o;
}
@vertex fn grid_vs(@builtin(vertex_index) v:u32,@builtin(instance_index) i:u32)->Out{
 let e=gridLines[i];let a=project(e.x,e.y);let b=project(e.z,e.w);let d=normalize(b-a);let n=vec2<f32>(-d.y,d.x)*0.00065;
 let p=array<vec2<f32>,6>(a+n,b+n,a-n,a-n,b+n,b-n);var o:Out;o.p=vec4(p[v],0.0,1.0);o.uv=vec2<f32>(0.0,0.0);o.color=vec4(0.22,0.72,0.78,0.24);return o;
}
@vertex fn anchor_vs(@builtin(vertex_index) v:u32,@builtin(instance_index) i:u32)->Out{
 let a=anchors[i];let corners=array<vec2<f32>,6>(vec2(-1.0,-1.0),vec2(1.0,-1.0),vec2(-1.0,1.0),vec2(-1.0,1.0),vec2(1.0,-1.0),vec2(1.0,1.0));
 var o:Out;let center=project(a.x,a.y);o.p=vec4(center+corners[v]*0.0028,0.0,1.0);o.uv=corners[v];o.color=vec4(0.35,0.65,0.72,0.55);return o;
}
@fragment fn fs(i:Out)->@location(0) vec4<f32>{if(dot(i.uv,i.uv)>1.0){discard;}return i.color;}
`;
const FB_WGSL=`
@group(0) @binding(0) var<storage,read_write> fb:array<atomic<u32>>;
@vertex fn vs(@builtin(vertex_index) i:u32)->@builtin(position) vec4<f32>{
 let p=array<vec2<f32>,3>(vec2(-1.0,-1.0),vec2(3.0,-1.0),vec2(-1.0,3.0));return vec4(p[i],0.0,1.0);
}
@fragment fn fs(@builtin(position) p:vec4<f32>)->@location(0) vec4<f32>{
 let x=min(u32(p.x),79u);let y=min(u32(p.y),59u);let byteIndex=x>>3u;let wordIndex=y*3u+(byteIndex>>2u);
 let shift=(byteIndex&3u)*8u+(7u-(x&7u));let on=(atomicLoad(&fb[wordIndex])>>shift)&1u;
 if(on==1u){return vec4(0.22,0.92,0.64,1.0);}return vec4(0.025,0.045,0.055,1.0);
}
`;
function mercator(lat,lon){const p=Math.max(-85.0511,Math.min(85.0511,lat))*Math.PI/180;return{x:(lon+180)/360,y:(1-Math.log(Math.tan(p)+1/Math.cos(p))/Math.PI)/2};}
export class RP13GPUDisplay{
 constructor({device,anchors,anchorBuffer,cols,rows,mapCanvas,screenCanvas}){this.device=device;this.anchors=anchors;this.anchorBuffer=anchorBuffer;this.cols=cols;this.rows=rows;this.mapCanvas=mapCanvas;this.screenCanvas=screenCanvas;this.mapContext=mapCanvas.getContext("webgpu");this.screenContext=screenCanvas.getContext("webgpu");this.peers=null;this.peerCount=0;this.framebuffer=null;this.dummyPeerBuffer=null;this.view={lat:33.985,lon:-118.469,zoom:10};}
 async init(){
  const fmt=navigator.gpu.getPreferredCanvasFormat();this.mapFormat=fmt;this.screenFormat=fmt;
  this.mapContext.configure({device:this.device,format:fmt,alphaMode:"premultiplied"});
  this.screenCanvas.width=80;this.screenCanvas.height=60;this.screenContext.configure({device:this.device,format:fmt,alphaMode:"opaque"});
  const mm=this.device.createShaderModule({code:MAP_WGSL}),fm=this.device.createShaderModule({code:FB_WGSL});
  const infos=await Promise.all([mm.getCompilationInfo(),fm.getCompilationInfo()]);
  const errors=infos.flatMap(x=>x.messages).filter(m=>m.type==="error");
  if(errors.length)throw new Error("RP13 display WGSL compile failed: "+errors.map(e=>e.message).join("; "));
  this.mapBindLayout=this.device.createBindGroupLayout({entries:[
   {binding:0,visibility:GPUShaderStage.VERTEX,buffer:{type:"read-only-storage"}},
   {binding:1,visibility:GPUShaderStage.VERTEX,buffer:{type:"read-only-storage"}},
   {binding:2,visibility:GPUShaderStage.VERTEX,buffer:{type:"uniform"}},
   {binding:3,visibility:GPUShaderStage.VERTEX,buffer:{type:"read-only-storage"}}
  ]});
  this.mapPipelineLayout=this.device.createPipelineLayout({bindGroupLayouts:[this.mapBindLayout]});
  this.mapPipeline=this.device.createRenderPipeline({layout:this.mapPipelineLayout,vertex:{module:mm,entryPoint:"peer_vs"},fragment:{module:mm,entryPoint:"fs",targets:[{format:fmt,blend:{color:{srcFactor:"src-alpha",dstFactor:"one-minus-src-alpha",operation:"add"},alpha:{srcFactor:"one",dstFactor:"one-minus-src-alpha",operation:"add"}}}]},primitive:{topology:"triangle-list"}});
  this.anchorPipeline=this.device.createRenderPipeline({layout:this.mapPipelineLayout,vertex:{module:mm,entryPoint:"anchor_vs"},fragment:{module:mm,entryPoint:"fs",targets:[{format:fmt,blend:{color:{srcFactor:"src-alpha",dstFactor:"one-minus-src-alpha",operation:"add"},alpha:{srcFactor:"one",dstFactor:"one-minus-src-alpha",operation:"add"}}}]},primitive:{topology:"triangle-list"}});
  this.gridPipeline=this.device.createRenderPipeline({layout:this.mapPipelineLayout,vertex:{module:mm,entryPoint:"grid_vs"},fragment:{module:mm,entryPoint:"fs",targets:[{format:fmt,blend:{color:{srcFactor:"src-alpha",dstFactor:"one-minus-src-alpha",operation:"add"},alpha:{srcFactor:"one",dstFactor:"one-minus-src-alpha",operation:"add"}}}]},primitive:{topology:"triangle-list"}});
  this.fbPipeline=this.device.createRenderPipeline({layout:"auto",vertex:{module:fm,entryPoint:"vs"},fragment:{module:fm,entryPoint:"fs",targets:[{format:fmt}]},primitive:{topology:"triangle-list"}});
  this.viewBuffer=this.device.createBuffer({size:16,usage:GPUBufferUsage.UNIFORM|GPUBufferUsage.COPY_DST});
  this.dummyPeerBuffer=this.device.createBuffer({size:16,usage:GPUBufferUsage.STORAGE});
  const lines=[];
  if(this.cols>1&&this.rows>1){
   for(let r=0;r<this.rows;r++)for(let c=0;c<this.cols-1;c++){const a=this.anchors[r*this.cols+c],b=this.anchors[r*this.cols+c+1];lines.push(a.lat,a.lon,b.lat,b.lon);}
   for(let r=0;r<this.rows-1;r++)for(let c=0;c<this.cols;c++){const a=this.anchors[r*this.cols+c],b=this.anchors[(r+1)*this.cols+c];lines.push(a.lat,a.lon,b.lat,b.lon);}
  }
  const lineData=lines.length?new Int32Array(lines):new Int32Array([0,0,0,0]);this.gridCount=lines.length/4;
  this.gridBuffer=this.device.createBuffer({size:lineData.byteLength,usage:GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST});this.device.queue.writeBuffer(this.gridBuffer,0,lineData);
  this.framebuffer=null;this.render();return this;
 }
 setBuffers({peerBuffer,peerCount,framebufferBuffer}){this.peers=peerBuffer;this.peerCount=peerCount;this.framebuffer=framebufferBuffer;this.render();}
 setView({lat=this.view.lat,lon=this.view.lon,zoom=this.view.zoom}){this.view={lat,lon,zoom:Math.max(2,Math.min(18,zoom))};this.render();}
 render(){
  if(!this.device||!this.mapPipeline)return;
  const m=mercator(this.view.lat,this.view.lon),width=this.mapCanvas.width||900,height=this.mapCanvas.height||500,scale=2**this.view.zoom;
  const spanX=width/(256*scale),spanY=height/(256*scale);
  this.device.queue.writeBuffer(this.viewBuffer,0,new Float32Array([m.x,m.y,spanX,spanY]));
  const peer=this.peers||this.dummyPeerBuffer;
  const bind=this.device.createBindGroup({layout:this.mapBindLayout,entries:[{binding:0,resource:{buffer:peer}},{binding:1,resource:{buffer:this.anchorBuffer}},{binding:2,resource:{buffer:this.viewBuffer}},{binding:3,resource:{buffer:this.gridBuffer}}]});
  const enc=this.device.createCommandEncoder(),pass=enc.beginRenderPass({colorAttachments:[{view:this.mapContext.getCurrentTexture().createView(),clearValue:{r:0,g:0,b:0,a:0},loadOp:"clear",storeOp:"store"}]});
  if(this.gridCount){pass.setPipeline(this.gridPipeline);pass.setBindGroup(0,bind);pass.draw(6,this.gridCount);}
  pass.setPipeline(this.anchorPipeline);pass.setBindGroup(0,bind);pass.draw(6,this.anchors.length);
  if(this.peerCount&&this.peers){pass.setPipeline(this.mapPipeline);pass.setBindGroup(0,bind);pass.draw(6,this.peerCount);}
  pass.end();
  if(this.framebuffer){const fbBind=this.device.createBindGroup({layout:this.fbPipeline.getBindGroupLayout(0),entries:[{binding:0,resource:{buffer:this.framebuffer}}]});const fbPass=enc.beginRenderPass({colorAttachments:[{view:this.screenContext.getCurrentTexture().createView(),loadOp:"clear",storeOp:"store",clearValue:{r:.025,g:.045,b:.055,a:1}}]});fbPass.setPipeline(this.fbPipeline);fbPass.setBindGroup(0,fbBind);fbPass.draw(3);fbPass.end();}
  this.device.queue.submit([enc.finish()]);
 }
 destroy(){this.dummyPeerBuffer?.destroy();this.gridBuffer?.destroy();this.viewBuffer?.destroy();this.device?.destroy();this.device=null;}
}
