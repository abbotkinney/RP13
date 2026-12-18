HTML = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>LWeb Node Map</title>
<style>
:root{color-scheme:dark;font:15px system-ui,sans-serif;background:#101820;color:#e9f0f4}body{margin:0;padding:20px;max-width:1100px;margin-inline:auto}header{display:flex;justify-content:space-between;gap:16px;align-items:center;flex-wrap:wrap}h1{font-size:1.6rem;margin:.2rem 0}.muted{color:#9eafb9}.status{border:1px solid #39515e;border-radius:20px;padding:6px 11px;font-size:.82rem}main{display:grid;grid-template-columns:minmax(0,2fr) minmax(250px,1fr);gap:16px;margin-top:18px}.panel{background:#182630;border:1px solid #2d424e;border-radius:14px;padding:14px}svg{width:100%;height:auto;display:block;background:#14212a;border-radius:10px}.node{fill:#7ed6b2;stroke:#d7fff0;stroke-width:2}.node-label{fill:#e9f0f4;font-size:13px}li{margin:10px 0;padding-bottom:10px;border-bottom:1px solid #2d424e;overflow-wrap:anywhere}.small{font-size:.82rem;color:#9eafb9}button{background:#285c55;color:white;border:0;border-radius:8px;padding:9px 13px;font:inherit}@media(max-width:720px){main{grid-template-columns:1fr}}
</style></head><body>
<header><div><h1>LWeb Node Map</h1><div class="muted">Canonical RP13 engine · local topology projection</div></div><div class="status" id="status">Connecting…</div></header>
<main><section class="panel"><h2>Observed nodes</h2><svg id="plot" viewBox="0 0 900 520" role="img" aria-label="Local coordinate plot of RP13 nodes"></svg><p class="small">Nodes are plotted from accepted RP13 GPS keyframes. This is a local coordinate view, not an external map tile service.</p></section><section class="panel"><h2>Node details</h2><button id="refresh">Refresh</button><ul id="nodes"><li class="muted">Waiting for node observations…</li></ul><div class="small" id="meta"></div></section></main>
<script>
const $=id=>document.getElementById(id);
function esc(v){return String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
function render(data){
 const nodes=data.nodes||[],gps=nodes.filter(n=>Number.isFinite(n.lat)&&Number.isFinite(n.lon));
 $("status").textContent=nodes.length+" nodes · revision "+data.revision;
 $("meta").textContent=(data.links||[]).length+" links · "+(data.observations||[]).length+" observations · MNP "+(data.mnp?.enabled?"enabled":"separate / not attached");
 $("nodes").innerHTML=nodes.length?nodes.map(n=>"<li><b>"+esc(n.label)+"</b><div class='small'>"+esc(n.id)+" · "+esc(n.evidence)+" · "+esc(n.availability||"local")+"</div><div class='small'>"+(n.lat==null?"No GPS keyframe":Number(n.lat).toFixed(5)+", "+Number(n.lon).toFixed(5))+" · authorization: "+esc(n.authorization||"not-authorized")+"</div></li>").join(""):"<li class='muted'>No admitted RP13 nodes yet. The native transport adapter must submit received 13-byte frames to the local frame-ingress endpoint.</li>";
 const svg=$("plot"),w=900,h=520,p=48;let out="<rect x='0' y='0' width='900' height='520' fill='#14212a'/>";
 for(let i=0;i<=8;i++){let x=p+i*(w-2*p)/8;out+="<line x1='"+x+"' y1='"+p+"' x2='"+x+"' y2='"+(h-p)+"' stroke='#2d424e'/>";let y=p+i*(h-2*p)/8;out+="<line x1='"+p+"' y1='"+y+"' x2='"+(w-p)+"' y2='"+y+"' stroke='#2d424e'/>";}
 if(gps.length){let minLat=Math.min(...gps.map(n=>n.lat)),maxLat=Math.max(...gps.map(n=>n.lat)),minLon=Math.min(...gps.map(n=>n.lon)),maxLon=Math.max(...gps.map(n=>n.lon));if(minLat===maxLat){minLat-=.001;maxLat+=.001}if(minLon===maxLon){minLon-=.001;maxLon+=.001}for(const n of gps){let x=p+(n.lon-minLon)/(maxLon-minLon)*(w-2*p),y=h-p-(n.lat-minLat)/(maxLat-minLat)*(h-2*p);out+="<circle class='node' cx='"+x+"' cy='"+y+"' r='9'/><text class='node-label' x='"+(x+13)+"' y='"+(y-12)+"'>"+esc(n.label)+"</text>";}}
 else{out+="<text x='450' y='250' text-anchor='middle' fill='#9eafb9' font-size='18'>Waiting for GPS-bearing RP13 nodes</text>";}svg.innerHTML=out;
}
async function refresh(){try{const r=await fetch('/v1/map',{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);render(await r.json());}catch(e){$("status").textContent='Map unavailable: '+e.message;}}
$("refresh").addEventListener('click',refresh);refresh();setInterval(refresh,3000);
</script></body></html>'''
