/* LWeb topology is the graph used for both visualization and path selection.
 * Evidence grade and age affect both edge appearance and route cost. */
export const EVIDENCE = Object.freeze({
  A: {name:"direct-live", confidence:1.00, halfLifeMs:5*60*1000},
  B: {name:"direct-recent", confidence:0.90, halfLifeMs:60*60*1000},
  C: {name:"peer-reported", confidence:0.70, halfLifeMs:6*60*60*1000},
  D: {name:"inferred-strong", confidence:0.42, halfLifeMs:24*60*60*1000},
  E: {name:"inferred-weak", confidence:0.20, halfLifeMs:6*60*60*1000}
});
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
export function evidenceGrade(link){
  if(link.evidence_grade && EVIDENCE[link.evidence_grade]) return link.evidence_grade;
  if(link.kind==="observed" || link.evidence==="observed") return link.live ? "A" : "B";
  if(link.kind==="reported" || link.evidence==="reported") return "C";
  if(link.kind==="inferred" || link.evidence==="inferred" || link.kind==="prediction") return link.radio_assumed===false ? "D" : "E";
  return "E";
}
export function edgeState(link, nowMs){
  const grade=evidenceGrade(link), rule=EVIDENCE[grade];
  const rawSeen=link.last_seen_ms ?? (link.seen != null ? Number(link.seen)*1000 : null);
  // Missing time is unknown evidence, never evidence observed "right now".
  const hasTimestamp=rawSeen!==null && rawSeen!==undefined && Number.isFinite(Number(rawSeen));
  const age=hasTimestamp ? Math.max(0,nowMs-Number(rawSeen)) : Infinity;
  const decay=hasTimestamp ? Math.pow(0.5,age/rule.halfLifeMs) : 0;
  const confidence=clamp(rule.confidence*decay,0,1);
  return {grade, label:rule.name, age_ms:age, decay, confidence,
    opacity:0.12+0.88*confidence, stale:!hasTimestamp || confidence<0.12,
    route_cost:(Number(link.km)||0)+4+(1-confidence)*40};
}
export function buildTopology(snapshot, nowMs=Date.now()){
  const nodes=new Map((snapshot.nodes||[]).map(n=>[String(n.id),{...n,id:String(n.id)}]));
  const links=(snapshot.links||[]).map((l,i)=>{
    const a=String(l.a ?? l.from), b=String(l.b ?? l.to);
    return {...l,id:String(l.id ?? a+"~"+b+"~"+i),a,b,state:edgeState(l,nowMs)};
  }).filter(l=>nodes.has(l.a)&&nodes.has(l.b)&&l.a!==l.b);
  return {schema:"lweb.topology/1",revision:snapshot.revision??0,built_at_ms:nowMs,
    nodes:[...nodes.values()],links};
}
/* Dijkstra over the exact same edge set used by the map. Low-confidence links
 * remain visible but become expensive; stale links are excluded from routing. */
export function findPath(topology, startId, endId){
  const start=String(startId), end=String(endId);
  const ids=new Set(topology.nodes.map(n=>String(n.id)));
  if(!ids.has(start)||!ids.has(end)) return null;
  const adj=new Map([...ids].map(id=>[id,[]]));
  for(const e of topology.links){
    if(e.state?.stale) continue;
    adj.get(e.a)?.push([e.b,e]); if(!e.directed) adj.get(e.b)?.push([e.a,e]);
  }
  const dist=new Map([[start,0]]), prev=new Map(), done=new Set();
  while(true){
    let u=null,best=Infinity;
    for(const [id,d] of dist) if(!done.has(id)&&d<best){u=id;best=d;}
    if(u===null) break;
    if(u===end) break;
    done.add(u);
    for(const [v,e] of adj.get(u)||[]){
      const w=e.state?.route_cost ?? edgeState(e,topology.built_at_ms).route_cost;
      const nd=best+w;
      if(nd<(dist.get(v)??Infinity)){dist.set(v,nd);prev.set(v,[u,e]);}
    }
  }
  if(!dist.has(end)) return null;
  const path=[], routeNodes=[end];let cur=end;
  while(cur!==start){const p=prev.get(cur);if(!p)return null;path.unshift(p[1]);cur=p[0];routeNodes.unshift(cur);}
  return {nodes:routeNodes,edges:path,cost:dist.get(end),grades:path.map(e=>e.state?.grade)};
}
export function renderOpacity(link){return link.state?.opacity ?? edgeState(link,Date.now()).opacity;}
export function mergeTopologySnapshots(...snapshots){
  const nodes=new Map(), links=new Map(), sources=[];
  for(const snap of snapshots){
    if(!snap) continue;
    for(const n of snap.nodes||[]) nodes.set(String(n.id),{...nodes.get(String(n.id)),...n,id:String(n.id)});
    for(const l of snap.links||[]){
      const a=String(l.a??l.from),b=String(l.b??l.to);
      const id=String(l.id??[a,b,l.transport||l.source||"link"].sort().join("~"));
      links.set(id,{...links.get(id),...l,id,a,b});
    }
    if(snap.source) sources.push(snap.source);
  }
  return {schema:"lweb.topology/1",revision:Math.max(0,...snapshots.filter(Boolean).map(s=>Number(s.revision)||0)),
    sources,nodes:[...nodes.values()],links:[...links.values()]};
}
