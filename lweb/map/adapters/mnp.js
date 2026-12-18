// MNP v1 is a semantic interchange contract, not an RP13 wire profile.
// Records are normalized into the shared topology; they never grant authority.
const SCHEMA="lweb.mnp/1";
const MAX_NODES=10000, MAX_LINKS=20000, MAX_OBSERVATIONS=20000;
const MEMBERSHIP=new Set(["unknown","candidate","member","gateway"]);
const DELIVERY=new Set(["unknown","realtime","store-forward","intermittent"]);
const TRANSPORTS=new Set(["rf","wifi","ethernet","usb","udp","websocket","internet","unknown"]);
const EVIDENCE=new Set(["observed","simulated","predicted","declared"]);
const MEMORY=new Set(["operational","encounter","learned"]);
const text=(v,max=256)=>typeof v==="string"&&v.trim()&&!/[\u0000-\u001f\u007f]/.test(v)?v.trim().slice(0,max):null;
const idOf=v=>{if(typeof v==="number"&&Number.isSafeInteger(v))v=String(v);return text(v,128);};
const finite=v=>typeof v==="number"&&Number.isFinite(v)?v:null;
const enumOf=(v,set,fallback)=>set.has(v)?v:fallback;
const list=(v,max)=>Array.isArray(v)?v.slice(0,max):[];
const msToSeconds=(v,nowMs)=>{const n=finite(v);return n!==null&&n>=0&&n<=nowMs+300000?n/1000:null;};
const plain=v=>v&&typeof v==="object"&&!Array.isArray(v)?v:{};
export const MNP_ADAPTER_STATUS=Object.freeze({enabled:true,version:"lweb.mnp/1",mode:"semantic-adapter",wireFormat:"independent-of-rp13",authorization:"never-granted-by-import"});
export function fromMNP(bundle,{source="mnp",nowMs=Date.now()}={}){
 const diagnostics=[],nodes=[],links=[],observations=[],ids=new Set();
 const warn=(kind,index,reason)=>{if(diagnostics.length<200)diagnostics.push({kind,index,reason});};
 if(!bundle||typeof bundle!=="object"||Array.isArray(bundle))return{nodes,links,observations,diagnostics:[{kind:"bundle",index:-1,reason:"bundle-must-be-object"}],accepted:false};
 if(bundle.schema!==SCHEMA||bundle.version!==1)return{nodes,links,observations,diagnostics:[{kind:"bundle",index:-1,reason:"unsupported-schema-or-version"}],accepted:false};
 const rawNodes=list(bundle.nodes,MAX_NODES);if(rawNodes.length!==(Array.isArray(bundle.nodes)?bundle.nodes.length:0))warn("nodes",-1,"node-limit-truncated");
 for(let i=0;i<rawNodes.length;i++){
  const r=plain(rawNodes[i]),sid=idOf(r.id??r.node_id);if(!sid){warn("node",i,"invalid-id");continue;}
  const key="mnp:"+sid;if(ids.has(key)){warn("node",i,"duplicate-id");continue;}
  let lat=finite(r.latitude??r.lat),lon=finite(r.longitude??r.lon);
  if((lat===null)!==(lon===null)||(lat!==null&&(lat< -90||lat>90||lon< -180||lon>180))){lat=lon=null;warn("node",i,"invalid-coordinates-dropped");}
  const reportedRoundTripAt=msToSeconds(r.last_round_trip_ms,nowMs);
  if(r.last_round_trip_ms!=null&&reportedRoundTripAt===null)warn("node",i,"invalid-or-future-round-trip-time-dropped");
  const roundTripMs=finite(r.round_trip_ms),reportedMembership=enumOf(r.membership,MEMBERSHIP,"unknown");
  ids.add(key);nodes.push({id:key,label:text(r.label??r.name,160)||sid,kind:text(r.kind,48)||"mnp-node",source,sourceRecordId:sid,lat,lon,evidence:enumOf(r.evidence,EVIDENCE,"declared"),observedAt:msToSeconds(r.observed_at_ms,nowMs),trust:"mnp-reported",availability:"discovered-only",membership:reportedMembership==="member"||reportedMembership==="gateway"?"candidate":reportedMembership,deliveryMode:enumOf(r.delivery_mode,DELIVERY,"unknown"),transports:list(r.transports,16).filter(x=>TRANSPORTS.has(x)),lastRoundTripAt:null,roundTripMs:null,capacity:plain(r.capacity),reliability:finite(r.reliability),provenance:text(r.provenance,256)||source,authorization:"not-authorized",metadata:{...plain(r.metadata),...(r.capabilities==null?{}:{capabilities:r.capabilities}),reportedMembership,reportedLastRoundTripMs:reportedRoundTripAt,reportedRoundTripMs:roundTripMs}});
 }
 const rawLinks=list(bundle.links,MAX_LINKS);if(rawLinks.length!==(Array.isArray(bundle.links)?bundle.links.length:0))warn("links",-1,"link-limit-truncated");
 for(let i=0;i<rawLinks.length;i++){
  const r=plain(rawLinks[i]),from=idOf(r.from??r.source_id),to=idOf(r.to??r.target_id);
  if(!from||!to||from===to||!ids.has("mnp:"+from)||!ids.has("mnp:"+to)){warn("link",i,"invalid-or-unknown-endpoint");continue;}
  const reportedObservedAt=msToSeconds(r.observed_at_ms,nowMs),reportedLastRoundTripAt=msToSeconds(r.last_round_trip_ms,nowMs);
  const rt=finite(r.round_trip_ms);
  links.push({id:"mnp-link:"+(idOf(r.id)||String(from)+":"+String(to)+":"+i),from:"mnp:"+from,to:"mnp:"+to,directed:r.directed!==false,kind:text(r.kind,48)||"mnp-relationship",source,evidence:"declared",observedAt:null,lastSeen:null,state:"discovered",transport:enumOf(r.transport,TRANSPORTS,"unknown"),deliveryMode:enumOf(r.delivery_mode,DELIVERY,"unknown"),lastRoundTripAt:null,roundTripMs:null,capacity:plain(r.capacity),reliability:finite(r.reliability),provenance:text(r.provenance,256)||source,authorization:"not-authorized",metadata:{...plain(r.metadata),reportedEvidence:enumOf(r.evidence,EVIDENCE,"declared"),reportedObservedAtMs:reportedObservedAt===null?null:reportedObservedAt*1000,reportedLastRoundTripMs:reportedLastRoundTripAt===null?null:reportedLastRoundTripAt*1000,reportedRoundTripMs:rt}});
 }
 const rawObs=list(bundle.observations,MAX_OBSERVATIONS);if(rawObs.length!==(Array.isArray(bundle.observations)?bundle.observations.length:0))warn("observations",-1,"observation-limit-truncated");
 for(let i=0;i<rawObs.length;i++){
  const r=plain(rawObs[i]),sid=idOf(r.subject??r.node_id),oid=idOf(r.id),kind=text(r.kind,64);
  if(!sid||!ids.has("mnp:"+sid)||!oid||!kind){warn("observation",i,"invalid-or-unknown-subject");continue;}
  observations.push({id:"mnp-observation:"+oid,subject:"mnp:"+sid,kind,source,observedAt:msToSeconds(r.observed_at_ms,nowMs),evidence:enumOf(r.evidence,EVIDENCE,"declared"),memory:enumOf(r.memory,MEMORY,"encounter"),detail:text(r.detail,512)});
 }
 return{nodes,links,observations,diagnostics,accepted:true,counts:{nodes:nodes.length,links:links.length,observations:observations.length,rejected:diagnostics.length}};
}
