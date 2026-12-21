import{LWebMapEngine}from"./map-engine.js";import{deriveNetworkState}from"./map-model.js";
import{inspectNode}from"./map-inspector.js";
import{fetchPublicMeshBundle,MESH_SOURCE}from"./meshmap-source.js";
import{buildRadioDirectoryBundle,RADIO_DIRECTORY_SOURCE}from"./radio-directory.js";
import{initGeoMap}from"./geo-map.js";
const svg=document.querySelector("#topology"),engine=new LWebMapEngine();let selected=null,loading=false,routeMode=false,routeStart=null,routeResult=null;
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const status=document.querySelector("#status"),list=document.querySelector("#node-list"),inspector=document.querySelector("#inspector"),metrics=document.querySelector("#metrics"),queryInput=document.querySelector("#node-query"),queryCount=document.querySelector("#query-count");
window.__LWEB_TOPOLOGY__=Object.freeze({snapshot:()=>engine.snapshot(),health:()=>engine.health(),status:()=>engine.status(),query:q=>{const s=engine.snapshot(),term=String(q??"").trim().toLowerCase(),matches=x=>!term||JSON.stringify(x).toLowerCase().includes(term);return{revision:s.revision,nodes:s.nodes.filter(matches),links:s.links.filter(matches),observations:s.observations.filter(matches),status:engine.status()};},importMNP:(bundle,options)=>engine.importMNP(bundle,options),importHostSnapshot:s=>engine.importHostSnapshot(s),importRP13Event:(r,o)=>engine.importRP13Event(r,o),importRLink:r=>engine.importRLink(r),importBundle:(b,o)=>engine.importBundle(b,o),importAPRSResource:d=>engine.importAPRSResource(d),importSoCalSnapshot:d=>engine.importSoCalSnapshot(d),route:(a,b)=>engine.route(a,b)});
function layout(nodes,links){const ids=nodes.map(n=>n.id).sort(),adj=new Map(ids.map(id=>[id,new Set()]));for(const l of links){if(adj.has(l.from)&&adj.has(l.to)){adj.get(l.from).add(l.to);adj.get(l.to).add(l.from);}}const groups=[],seen=new Set();for(const id of ids){if(seen.has(id))continue;const q=[id],g=[];seen.add(id);while(q.length){const x=q.shift();g.push(x);for(const y of adj.get(x)||[])if(!seen.has(y)){seen.add(y);q.push(y);}}groups.push(g);}const out=new Map();groups.forEach((g,k)=>g.forEach((id,i)=>{const a=2*Math.PI*i/Math.max(1,g.length)-Math.PI/2,r=g.length===1?0:Math.min(180,48+g.length*9),cx=500+Math.cos(k*2*Math.PI/groups.length)*Math.min(190,70+k*32),cy=305+Math.sin(k*2*Math.PI/groups.length)*Math.min(190,70+k*32);out.set(id,{x:cx+Math.cos(a)*r,y:cy+Math.sin(a)*r});}));return out;}
function inspect(id){if(routeMode){if(!routeStart){routeStart=id;status.textContent='Route start: '+id+' · select destination';return;}routeResult=engine.route(routeStart,id);routeMode=false;status.textContent=routeResult?'Topology route: '+routeResult.nodes.join(' → ')+' · evidence '+routeResult.grades.join(', '):'No admissible path in current topology.';render();return;}const s=engine.snapshot(),d=inspectNode(s,id,engine.index);if(!d)return;selected=id;const n=d.node,state=deriveNetworkState(d.node);inspector.innerHTML="<h3>"+esc(n.label)+"</h3><dl><dt>Network state</dt><dd>"+esc(state)+"</dd><dt>Membership</dt><dd>"+esc(n.membership)+"</dd><dt>Delivery</dt><dd>"+esc(n.deliveryMode)+"</dd><dt>Transports</dt><dd>"+esc((n.transports||[]).join(", ")||"unknown")+"</dd><dt>Round trip</dt><dd>"+(n.roundTripMs==null?"not measured":n.roundTripMs+" ms")+"</dd><dt>Last round trip</dt><dd>"+(n.lastRoundTripAt==null?"not verified":new Date(n.lastRoundTripAt*1000).toISOString())+"</dd><dt>Source</dt><dd>"+esc(n.source)+"</dd><dt>Role</dt><dd>"+esc(n.role||"not supplied")+"</dd><dt>Directory metadata</dt><dd>"+esc(JSON.stringify(n.metadata||{}))+"</dd><dt>Evidence</dt><dd>"+esc(n.evidence)+"</dd><dt>Reliability</dt><dd>"+(n.reliability==null?"not measured":n.reliability)+"</dd><dt>Capacity</dt><dd>"+esc(n.capacity?JSON.stringify(n.capacity):"not advertised")+"</dd><dt>Provenance</dt><dd>"+esc(n.provenance||"not supplied")+"</dd><dt>Authorization</dt><dd>"+esc(n.authorization)+"</dd><dt>Coordinates</dt><dd>"+(n.lat==null?"not required":n.lat+", "+n.lon)+"</dd><dt>Neighbors</dt><dd>"+d.neighbors.length+"</dd></dl><p class='muted'>A fresh round trip establishes current reachability. A store-and-forward member between contacts remains a participating DTN node. Authorization is independent.</p>";render();}
function render(){
 const s=engine.snapshot(),topo=engine.topology(),p=layout(s.nodes,s.links);
 const states=new Map(topo.links.map(e=>[e.id,e.state]));
 const routeIds=new Set((routeResult?.edges||[]).map(e=>e.id));
 const edges=s.links.map(l=>{
  const a=p.get(l.from),b=p.get(l.to);if(!a||!b)return"";
  const ev=states.get(l.id),grade=ev?.grade||"E";
  const color={A:"#57e0b0",B:"#7aa2ff",C:"#c4a0ff",D:"#e7b45b",E:"#e77b82"}[grade];
  const cls=routeIds.has(l.id)?"active":(["discovered","contacted"].includes(l.state)?"discovered":["deferred","unreachable"].includes(l.state)?"unreachable":"");
  return '<line class="edge '+cls+'" style="stroke:'+color+';opacity:'+(ev?.opacity??.5)+'" x1="'+a.x+'" y1="'+a.y+'" x2="'+b.x+'" y2="'+b.y+'"><title>Grade '+grade+' · confidence '+(ev?.confidence??0).toFixed(2)+' · '+esc(l.kind)+' · '+esc(l.transport||"unknown")+'</title></line>';
 }).join("");
 const nodes=s.nodes.map(n=>{const q=p.get(n.id);return '<g class="node '+esc(deriveNetworkState(n))+' '+(selected===n.id?"selected":"")+'" data-id="'+esc(n.id)+'" tabindex="0" role="button"><circle cx="'+q.x+'" cy="'+q.y+'" r="13"/><text x="'+q.x+'" y="'+(q.y+31)+'">'+esc(n.label.slice(0,22))+'</text></g>';}).join("");
 svg.innerHTML=edges+nodes+(s.nodes.length?"":'<text x="500" y="290" text-anchor="middle" fill="#c3d5df" font-size="22">Waiting for LWeb topology observations</text><text x="500" y="322" text-anchor="middle" fill="#8fa7b5" font-size="14">No fabricated nodes. Local host data can populate this view.</text>');
 svg.querySelectorAll(".node").forEach(el=>{el.onclick=()=>inspect(el.dataset.id);el.onkeydown=e=>{if(e.key==="Enter"||e.key===" ")inspect(el.dataset.id);};});
 const h=engine.health();
 metrics.innerHTML=[["Nodes",h.nodeCount],["Reachable now",h.counts.reachableNow||0],["DTN deferred",h.counts.participatingDeferred||0],["Verified links",h.verifiedLinks],["Transport types",h.transportDiversity],["Recent round trips",h.activeRoundTrips]].map(([k,v])=>'<div class="metric"><b>'+v+'</b><small>'+k+'</small></div>').join("");
 const term=(queryInput?.value||"").trim().toLowerCase(),matches=s.nodes.filter(n=>!term||JSON.stringify(n).toLowerCase().includes(term));if(queryCount)queryCount.textContent=term?(matches.length+" of "+s.nodes.length+" nodes match “"+queryInput.value.trim()+"”."):(s.nodes.length+" nodes in the current topology.");list.innerHTML=matches.map(n=>'<button class="node-row" data-id="'+esc(n.id)+'">'+esc(n.label)+' <small>'+esc(deriveNetworkState(n))+'</small></button>').join("")||(term?"<p class='muted'>No matching nodes in the current topology.</p>":"<p class='muted'>No node records. Waiting for a local host.</p>");
 list.querySelectorAll("button").forEach(el=>el.onclick=()=>inspect(el.dataset.id));
 window.dispatchEvent(new Event("lweb-topology-updated"));
}
function loadRadioDirectory(){const b=buildRadioDirectoryBundle();engine.replaceExternalSource(RADIO_DIRECTORY_SOURCE.id,b.nodes,b.links);status.textContent="Loaded "+b.nodes.length+" public amateur-radio directory records and "+b.links.length+" published relationships. These are discovery records, not live RF observations or LWeb-authorized nodes.";render();}
async function discover(){if(loading)return;loading=true;status.textContent="Fetching optional third-party discovery candidates…";try{const b=await fetchPublicMeshBundle();engine.replaceExternalSource(MESH_SOURCE.id,b.nodes,b.links);status.textContent="Imported "+b.nodes.length+" third-party candidates and "+b.links.length+" reported relationships; none are LWeb-authorized RF nodes.";}catch(e){status.textContent="Public discovery unavailable: "+e.message+". Local topology is unchanged.";}finally{loading=false;render();}}
queryInput?.addEventListener("input",render);document.querySelector("#refresh").onclick=discover;
document.querySelector("#radio-directory").onclick=loadRadioDirectory;document.querySelector("#route-mode").onclick=()=>{routeMode=true;routeStart=null;routeResult=null;status.textContent="Select a start node, then a destination. Topology selects the route.";render();};
const bootstrap=window.__LWEB_MAP_BOOTSTRAP__;if(bootstrap){try{engine.importHostSnapshot(bootstrap);status.textContent="Loaded local RP13/LWeb host topology snapshot.";}catch(e){status.textContent="Rejected host snapshot: "+e.message;}}
const params=new URLSearchParams(location.search);
const relayUrl=window.LWEB_TOPOLOGY_RELAY_URL||params.get("relay");
const localHostUrl=params.get("host");
const topologyUrl=localHostUrl||relayUrl||"wss://lweb-topology-relay.onrender.com/viewer";
let topologySocket=null,retryDelay=1000,retryTimer=null,closedByUser=false;
function connectTopology(){
  if(closedByUser)return;
  status.textContent="Connecting to "+(localHostUrl?"local RP13 host":"LWeb topology relay")+"…";
  try{
    topologySocket=new WebSocket(topologyUrl);
    topologySocket.addEventListener("open",()=>{
      retryDelay=1000;
      status.textContent="Connected to "+(localHostUrl?"local RP13 host":"LWeb relay")+" · waiting for host snapshot.";
    });
    topologySocket.addEventListener("message",event=>{
      try{
        const snapshot=JSON.parse(event.data);
        engine.importHostSnapshot(snapshot);
        status.textContent=(localHostUrl?"Live local RP13 host":"Live RP13 host via LWeb relay")+" · revision "+snapshot.revision+" · "+snapshot.nodes.length+" node records.";
      }catch(e){status.textContent="Rejected host update: "+e.message;}
    });
    topologySocket.addEventListener("close",()=>{
      if(closedByUser)return;
      status.textContent="Topology feed disconnected; reconnecting…";
      scheduleTopologyReconnect();
    });
    topologySocket.addEventListener("error",()=>{
      status.textContent="Topology feed unavailable; retrying…";
    });
  }catch(e){
    status.textContent="Topology connection unavailable: "+e.message;
    scheduleTopologyReconnect();
  }
}
function scheduleTopologyReconnect(){
  if(retryTimer||closedByUser)return;
  retryTimer=setTimeout(()=>{
    retryTimer=null;
    connectTopology();
  },retryDelay);
  retryDelay=Math.min(retryDelay*2,30000);
}
connectTopology();
fetch("./data/socal.json",{cache:"no-store"}).then(r=>{if(!r.ok)throw Error("regional crawl not published yet");return r.json();}).then(d=>{engine.importSoCalSnapshot(d);status.textContent="Merged "+d.nodes.length+" external regional observations into live LWeb topology.";render();}).catch(()=>{});
engine.store.subscribe(render);render();initGeoMap(()=>engine.snapshot());
