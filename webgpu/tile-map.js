/* Lightweight slippy-map base. Requests only currently visible OSM tiles; no prefetch/offline download. */
export class RP13TileMap{
 constructor({canvas,attribution,template="https://tile.openstreetmap.org/{z}/{x}/{y}.png",onView=()=>{},onTiles=()=>{}}){
  this.canvas=canvas;this.ctx=canvas.getContext("2d");this.rendererMode="cpu";this.attribution=attribution;this.template=template;this.onView=onView;this.onTiles=onTiles;this.visibleTiles=[];
  this.center={lat:33.985,lon:-118.469};this.zoom=10;this.cache=new Map();this.queue=[];this.active=0;this.inflight=new Set();this.wanted=new Set();this.version=0;this.drag=null;
  this.bind();this.resize();this.draw();
 }
 setRendererMode(mode){if(mode!=="cpu"&&mode!=="gpu")throw new RangeError("renderer mode must be cpu or gpu");if(this.rendererMode!==mode){this.rendererMode=mode;this.draw();}}
 resize(){const rect=this.canvas.getBoundingClientRect(),dpr=Math.min(2,window.devicePixelRatio||1);this.canvas.width=Math.max(1,Math.round(rect.width*dpr));this.canvas.height=Math.max(1,Math.round(rect.height*dpr));this.draw();}
 world(lat,lon,z=this.zoom){const n=256*2**z,p=Math.max(-85.0511,Math.min(85.0511,lat))*Math.PI/180;return{x:(lon+180)/360*n,y:(1-Math.asinh(Math.tan(p))/Math.PI)/2*n};}
 fromWorld(x,y,z=this.zoom){const n=256*2**z,lon=x/n*360-180,lat=Math.atan(Math.sinh(Math.PI*(1-2*y/n)))*180/Math.PI;return{lat,lon};}
 bind(){
  this.canvas.addEventListener("pointerdown",e=>{this.canvas.setPointerCapture(e.pointerId);this.drag={x:e.clientX,y:e.clientY,center:{...this.center}};});
  this.canvas.addEventListener("pointermove",e=>{if(!this.drag)return;const dpr=Math.min(2,window.devicePixelRatio||1),c=this.world(this.drag.center.lat,this.drag.center.lon),x=c.x-(e.clientX-this.drag.x)*dpr,y=c.y-(e.clientY-this.drag.y)*dpr;this.center=this.fromWorld(x,y);this.draw();});
  const end=()=>{if(this.drag){this.drag=null;this.onView(this.getView());}};this.canvas.addEventListener("pointerup",end);this.canvas.addEventListener("pointercancel",end);
  this.canvas.addEventListener("wheel",e=>{e.preventDefault();this.setZoom(this.zoom+(e.deltaY<0?1:-1));},{passive:false});
 }
 getView(){return{lat:this.center.lat,lon:this.center.lon,zoom:this.zoom};}
 setZoom(z){this.zoom=Math.max(3,Math.min(18,z));this.draw();this.onView(this.getView());}
 zoomBy(n){this.setZoom(this.zoom+n);}
 setCenter(lat,lon){this.center={lat,lon};this.draw();this.onView(this.getView());}
 tileKey(z,x,y){const n=2**z;return z+"/"+((x%n+n)%n)+"/"+y;}
 enqueue(key,z,x,y,version){
  if(this.cache.has(key)||this.inflight.has(key)||this.queue.some(t=>t.key===key))return;
  this.queue.push({key,z,x,y,version});this.pump();
 }
 pump(){
  while(this.active<2&&this.queue.length){const t=this.queue.shift();if(!this.wanted.has(t.key))continue;this.active++;this.inflight.add(t.key);
   const img=new Image();img.crossOrigin="anonymous";img.decoding="async";img.onload=()=>{this.cache.set(t.key,img);this.inflight.delete(t.key);this.active--;if(this.cache.size>256)this.cache.delete(this.cache.keys().next().value);if(this.wanted.has(t.key))this.drawTilesOnly();this.pump();};
   img.onerror=()=>{this.inflight.delete(t.key);this.active--;this.pump();};img.src=this.template.replace("{z}",t.z).replace("{x}",((t.x%2**t.z)+2**t.z)%2**t.z).replace("{y}",t.y);
  }
 }
 drawTilesOnly(){this.draw(false);}
 draw(notify=true){
  const c=this.canvas,ctx=this.ctx,w=c.width,h=c.height,z=this.zoom,center=this.world(this.center.lat,this.center.lon),left=center.x-w/2,top=center.y-h/2;
  ctx.clearRect(0,0,w,h);ctx.fillStyle="#17232a";ctx.fillRect(0,0,w,h);
  const x0=Math.floor(left/256),x1=Math.floor((left+w)/256),y0=Math.floor(top/256),y1=Math.floor((top+h)/256);
  this.version++;const version=this.version;this.wanted.clear();const visible=[];
  for(let ty=y0;ty<=y1;ty++){if(ty<0||ty>=2**z)continue;for(let tx=x0;tx<=x1;tx++){const key=this.tileKey(z,tx,ty);this.wanted.add(key);const img=this.cache.get(key),sx=tx*256-left,sy=ty*256-top;if(img){if(this.rendererMode==="cpu")ctx.drawImage(img,sx,sy,256,256);visible.push({key,image:img,x:sx,y:sy,width:256,height:256});}else this.enqueue(key,z,tx,ty,version);}}
  this.visibleTiles=visible;if(this.onTiles)this.onTiles(visible,w,h);
  if(notify)this.onView(this.getView());
 }
}
