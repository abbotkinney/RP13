// Cross-check: run Appendix A vectors through an independent JavaScript RP-13 engine.
// Usage: node check_vectors_js.mjs [path/to/rp13_state_engine.js]
import fs from "fs";
import path from "path";
const enginePath = path.resolve(process.argv[2] || new URL("../rp13_state_engine.js", import.meta.url).pathname);
const { StateEngine, decodeFrame } = await import("file://" + enginePath);
const v = JSON.parse(fs.readFileSync(new URL("./vectors.json", import.meta.url)));
const hx = s => Uint8Array.from(s.match(/../g).map(x => parseInt(x, 16)));
const a = new Uint8Array(8), dv = new DataView(a.buffer); dv.setInt32(0, 339850000); dv.setInt32(4, -1184695000);
const e = new StateEngine(a); e.registerTemplate(0xB1, [1], [1]);
let ok = 0; const bad = [];
for (const s of v.admission) { const r = e.apply(hx(s.frame), s.t_ms, s.peer);
  if (s.label.startsWith("HELLO node 0x2222")) e.installFaxBaseline(0x2222, new Uint8Array(600));
  r.reason === s.result ? ok++ : bad.push([s.label, r.reason, s.result]); }
for (const s of v.reject) decodeFrame(hx(s.frame)) === null ? ok++ : bad.push(["reject " + s.label]);
for (const s of v.encode) decodeFrame(hx(s.frame)) ? ok++ : bad.push(["encode " + s.opcode]);
console.log(`JavaScript engine: ${ok} of ${ok + bad.length} vectors agree`);
if (bad.length) { console.log(JSON.stringify(bad)); process.exit(1); }
