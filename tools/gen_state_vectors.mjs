// Generates vectors.json, the fixture tests-js/state_engine.test.mjs requires.
//
// Why this exists: the JS suite was committed without its fixture, so the run
// failed at import time (ENOENT: vectors.json) instead of testing anything.
//
// Expected admission outcomes below are written from the protocol rules, not
// read back from the engine. The state_digest_vectors expected_state values are
// recorded from the reference engine at generation time and locked as a
// regression baseline; regenerate deliberately, and treat any diff as a
// behavioral change that needs review.
//
// Usage: node tools/gen_state_vectors.mjs > vectors.json

import {StateEngine, OP, crc32} from "../rp13_state_engine.js";

const enc = new TextEncoder();
const anchor = (lat, lon) => {
  const b = new Uint8Array(8), v = new DataView(b.buffer);
  v.setInt32(0, lat, false); v.setInt32(4, lon, false);
  return b;
};
const cat = (...xs) => { const b = new Uint8Array(xs.reduce((n, x) => n + x.length, 0)); let o = 0; for (const x of xs) { b.set(x, o); o += x.length; } return b; };
const u16 = n => new Uint8Array([n >> 8, n & 255]);
const frame = (op, body) => cat(new Uint8Array([op]), body);
const hello = (id, hash) => frame(OP.HELLO, cat(u16(id), u16(0), new Uint8Array([hash >>> 24, (hash >>> 16) & 255, (hash >>> 8) & 255, hash & 255]), new Uint8Array(4)));
const open = (page, tpl, node) => frame(OP.WEB_OPEN, cat(new Uint8Array([page, tpl]), u16(node), new Uint8Array([0, 0, 110, 111, 100, 101, 0, 0])));
const ptr = () => frame(OP.TABLE_PTR, new Uint8Array(12));
const toHex = b => Array.from(b, x => x.toString(16).padStart(2, "0")).join("");

const anchors = anchor(340000000, -1184000000);
const localHash = crc32(anchors);

const admission_vectors = [
  {
    name: "hello with matching table hash is admitted",
    initial_now_ms: 1000,
    setup: [],
    frame: {op: "HELLO", node_id: 7, table_hash: "$LOCAL_CRC32"},
    expected: "APPLIED"
  },
  {
    // HELLO is admitted even with a wrong table hash; the engine records
    // table_match:false and enforces the mismatch on first use. This vector
    // pins that deferred check, which is the contract, not an immediate refusal.
    name: "one-bit table hash difference is refused on first pointer use",
    initial_now_ms: 1000,
    setup: [{op: "HELLO", node_id: 7, table_hash: "$LOCAL_CRC32_XOR_1", at_ms: 1000}],
    frame: {op: "TABLE_PTR", anchor_idx: 5, peer_id: 7},
    expected: "DROP_PREREQ_MISMATCH"
  },
  {
    name: "identityless pointer without peer context is ambiguous",
    initial_now_ms: 1000,
    setup: [],
    frame: {op: "TABLE_PTR", anchor_idx: 5},
    expected: "DROP_AMBIGUOUS_HOST"
  },
  {
    name: "pointer inside the peer lease is admitted",
    peer_lease_ms: 100,
    initial_now_ms: 1000,
    setup: [{op: "HELLO", node_id: 7, table_hash: "$LOCAL_CRC32", at_ms: 1000}],
    advance_ms: 50,
    frame: {op: "TABLE_PTR", anchor_idx: 0, peer_id: 7},
    expected: "APPLIED"
  },
  {
    name: "pointer exactly at lease expiry is dropped",
    peer_lease_ms: 100,
    initial_now_ms: 1000,
    setup: [{op: "HELLO", node_id: 7, table_hash: "$LOCAL_CRC32", at_ms: 1000}],
    advance_ms: 100,
    frame: {op: "TABLE_PTR", anchor_idx: 0, peer_id: 7},
    expected: "DROP_EXPIRED_LEASE"
  },
  {
    name: "pointer beyond the anchor table is out of bounds",
    initial_now_ms: 1000,
    setup: [{op: "HELLO", node_id: 7, table_hash: "$LOCAL_CRC32", at_ms: 1000}],
    frame: {op: "TABLE_PTR", anchor_idx: 5, peer_id: 7},
    expected: "DROP_OUT_OF_BOUNDS"
  },
  {
    name: "web open on a registered template is admitted",
    initial_now_ms: 1000,
    setup: [],
    frame: {op: "WEB_OPEN", page_id: 1, template_id: 1, node_id: 7},
    expected: "APPLIED"
  }
];

// Atom payloads: dictionary entries are RAIN / ING / TODAY, version 1.
// 0xFF sentinel, version byte, then three u16 atom ids.
const atom_payload_vectors = [
  {
    name: "three-atom sentinel payload decodes",
    dictionary: ["RAIN", "ING", "TODAY"],
    dictionary_version: 1,
    payload_hex: "ff01000100020003",
    expected: "APPLIED",
    expected_text: "RAIN ING TODAY"
  },
  {
    name: "dictionary version mismatch is rejected",
    dictionary: ["RAIN", "ING", "TODAY"],
    dictionary_version: 1,
    payload_hex: "ff02000100000000",
    expected: "throws"
  }
];

// Golden baseline: recorded from the engine after the frames were admitted.
const digestEngine = new StateEngine(anchors, {peerLeaseMs: 45000, pageLeaseMs: 60000});
digestEngine.registerTemplate(1, [1, 2], [1]);
const digestFrames = [{hex: toHex(open(1, 1, 7)), at_ms: 1000, expected: "APPLIED"}];
for (const f of digestFrames) {
  const r = digestEngine.apply(Uint8Array.from(Buffer.from(f.hex, "hex")), f.at_ms);
  if (r.reason !== f.expected) throw Error(`${f.hex}: expected ${f.expected}, got ${r.reason}`);
}

const state_digest_vectors = [
  {
    name: "single page after one admitted WEB_OPEN",
    anchors_hex: toHex(anchors),
    peer_lease_ms: 45000,
    page_lease_ms: 60000,
    templates: [{template_id: 1, slots: [1, 2], actions: [1]}],
    frames: digestFrames,
    expected_state: digestEngine.stateDigest()
  }
];

process.stdout.write(JSON.stringify({
  schema: "rp13-state-vectors/v1",
  generated_by: "tools/gen_state_vectors.mjs",
  admission_vectors,
  atom_payload_vectors,
  state_digest_vectors
}, null, 2) + "\n");
