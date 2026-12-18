export const SOCAL_SOURCE="socal-crawl";
export function fromSoCalSnapshot(doc){
 if(!doc||doc.schema!=="bluebox.socal/1"||!Array.isArray(doc.nodes)||!Array.isArray(doc.links))throw new TypeError("unsupported SoCal crawl snapshot");
 const nodes=doc.nodes.map(n=>({id:String(n.id),label:n.name||n.id,kind:n.kind||"external-radio-node",source:SOCAL_SOURCE,
  sourceRecordId:String(n.id),lat:n.lat,lon:n.lon,lastSeen:Number(n.seen)||null,observedAt:Number(n.seen)||null,
  evidence:"observed",evidenceGrade:"B",trust:"third-party-unverified",availability:"discovered-only",
  precisionMeters:n.infra?100:1000,transports:["rf"],provenance:doc.sources?.[n.net]||"public-radio-crawl",
  metadata:{network:n.net,radio:n.radio,radioAssumed:!!n.radio_assumed,hardware:n.detail,thirdParty:true,receiveOnly:true}}));
 const links=doc.links.map((l,i)=>({id:"socal:"+l.a+"~"+l.b+"~"+i,from:String(l.a),to:String(l.b),kind:l.kind==="observed"?"observed-radio-heard":"inferred-radio-range",
  source:SOCAL_SOURCE,directed:l.kind==="observed",observedAt:l.last_seen_ms?l.last_seen_ms/1000:null,lastSeen:l.last_seen_ms?l.last_seen_ms/1000:null,
  evidence:l.kind==="observed"?"observed":"predicted",evidenceGrade:l.evidence_grade||(l.kind==="observed"?"B":"E"),
  transport:"rf",state:"discovered",provenance:doc.sources?.[String(l.a).split(":")[0]]||"regional-radio-crawl",
  metadata:{distanceKm:l.km,thirdParty:true,receiveOnly:true}}));
 return {nodes,links,observations:[]};
}
