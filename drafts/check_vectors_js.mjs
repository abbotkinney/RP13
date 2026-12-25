
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { createHash } from "node:crypto";

const here = path.dirname(fileURLToPath(import.meta.url));
const enginePath = path.resolve(process.argv[2] || path.join(here, "../rp13_state_engine.js"));
const { StateEngine, decodeFrame } = await import(pathToFileURL(enginePath).href);
const vectors = JSON.parse(readFileSync(path.join(here, "vectors.json"), "utf8"));
const hexBytes = value => value instanceof Uint8Array
  ? Buffer.from(value).toString("hex")
  : value;
const fromHex = value => Uint8Array.from(value.match(/../g).map(part => Number.parseInt(part, 16)));
const anchors = new Uint8Array(8);
const anchorView = new DataView(anchors.buffer);
anchorView.setInt32(0, 339850000);
anchorView.setInt32(4, -1184695000);

const engine = new StateEngine(anchors);
engine.registerTemplate(0xB1, [1], [1]);
let passed = 0;
const failures = [];

for (const vector of vectors.encode) {
  const decoded = decodeFrame(fromHex(vector.frame));
  if (!decoded) {
    failures.push(["encode", vector.opcode, "decoder rejected valid frame"]);
    continue;
  }
  const mismatches = [];
  for (const [key, expected] of Object.entries(vector.decoded)) {
    if (hexBytes(decoded[key]) !== expected) mismatches.push(key);
  }
  if (mismatches.length) failures.push(["encode", vector.opcode, "field mismatch", mismatches]);
  else passed++;
}

for (const vector of vectors.reject) {
  const rejected = decodeFrame(fromHex(vector.frame)) === null;
  if (rejected === (vector.decodes === false)) passed++;
  else failures.push(["reject", vector.label]);
}

for (const vector of vectors.admission) {
  const result = engine.apply(fromHex(vector.frame), vector.t_ms, vector.peer);
  if (result.reason === vector.result) passed++;
  else failures.push(["admission", vector.label, result.reason, vector.result]);
}

const alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";
const sigilVector = vectors.sigil;
const digest = createHash("sha256").update(sigilVector.content_utf8, "utf8").digest();
const sigilValue = digest.readUInt32BE(0) >>> 2;
let sigil = "";
for (let i = 5; i >= 0; i--) sigil += alphabet[(sigilValue >>> (5 * i)) & 31];
if (sigil === sigilVector.sigil) passed++;
else failures.push(["sigil", sigil, sigilVector.sigil]);

console.log(`JavaScript engine: ${passed} of ${passed + failures.length} vectors agree`);
if (failures.length) {
  console.error(JSON.stringify(failures, null, 2));
  process.exitCode = 1;
}
