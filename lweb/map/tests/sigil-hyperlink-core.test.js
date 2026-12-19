import test from "node:test";
import assert from "node:assert/strict";
import {LWebMapEngine} from "../map-engine.js";
import {
  encodeReversePointer, reversePointerHop,
  encodeFiveBitParentChildPointer, reverseFiveBitParentChildHop,
  SigilTransitionEncoder, SigilTransitionReceiver
} from "../sigil-hyperlink-core.js";

test("reverse pointer token is a reversible physical-hyperlink edge", () => {
  const parent = 0xed5d, child = 0x0cbe;
  const token = encodeReversePointer(parent, child);
  assert.equal(reversePointerHop(parent, token), child);
  assert.equal(reversePointerHop(child, token), parent);
});

test("five-bit parent-child pointer is reversible across all 32 sigil values", () => {
  for (let parent = 0; parent < 32; parent++) {
    for (let child = 0; child < 32; child++) {
      if (parent === child) continue;
      const edge = encodeFiveBitParentChildPointer(parent, child);
      assert.ok(edge >= 1 && edge <= 31);
      assert.equal(reverseFiveBitParentChildHop(parent, edge), child);
      assert.equal(reverseFiveBitParentChildHop(child, edge), parent);
    }
  }
  assert.throws(() => encodeFiveBitParentChildPointer(32, 1), /0..31/);
});

test("sigil hyperlink is discovered directionally, then negotiated into a round-trip edge", () => {
  const engine = new LWebMapEngine();
  engine.store.upsertNode({id:"node:a",source:"test",evidence:"observed"});
  engine.store.upsertNode({id:"node:b",source:"test",evidence:"observed"});

  const discovered = engine.discoverSigilHyperlink({
    id:"sigil:ed5de7e1:a-b", from:"node:a", to:"node:b",
    tableHash:"ed5de7e1", parentSigil:0xed5d, childSigil:0x0cbe,
    transport:"rf", observedAt:1000
  });
  assert.equal(discovered.state,"discovered");
  assert.equal(discovered.directed,true);
  assert.equal(discovered.metadata.sigil.edgeToken,0xe1e3);

  const negotiating = engine.beginSigilNegotiation(discovered.id,{
    sessionId:"session-1",peerId:"node:b",tableHash:"ed5de7e1",
    localChallenge:"challenge-a",startedAt:1100
  });
  assert.equal(negotiating.state,"contacted");
  assert.equal(negotiating.metadata.negotiation.state,"negotiating");
  engine.acceptSigilPeerChallenge(discovered.id,{sessionId:"session-1",peerId:"node:b",
    tableHash:"ed5de7e1",peerChallenge:"challenge-b"});

  const verified = engine.completeSigilNegotiation(discovered.id,{
    sessionId:"session-1",peerId:"node:b",tableHash:"ed5de7e1",
    localChallengeEcho:"challenge-a",peerChallengeEcho:"challenge-b",
    roundTripMs:42,observedAt:1200,bidirectional:true
  });
  assert.equal(verified.state,"verified");
  assert.equal(verified.directed,false);
  assert.equal(verified.lastRoundTripAt,1200);
  assert.equal(verified.roundTripMs,42);
  assert.equal(verified.metadata.negotiation.authenticated,false);
  assert.equal(verified.authorization,"not-authorized");
  assert.equal(engine.route("node:a","node:b",1200000).nodes.length,2);
});

test("sigil negotiation fails closed on wrong table, challenge, or one-way evidence", () => {
  const engine = new LWebMapEngine();
  engine.store.upsertNode({id:"a"});
  engine.store.upsertNode({id:"b"});
  engine.discoverSigilHyperlink({id:"h",from:"a",to:"b",tableHash:"ed5de7e1",
    parentSigil:1,childSigil:2,observedAt:10});
  engine.beginSigilNegotiation("h",{sessionId:"s",peerId:"b",tableHash:"ed5de7e1",
    localChallenge:"nonce",startedAt:11});
  engine.acceptSigilPeerChallenge("h",{sessionId:"s",peerId:"b",tableHash:"ed5de7e1",peerChallenge:"peer"});
  assert.throws(()=>engine.completeSigilNegotiation("h",{sessionId:"s",peerId:"b",
    tableHash:"00000000",localChallengeEcho:"nonce",peerChallengeEcho:"peer",roundTripMs:2,
    observedAt:12,bidirectional:true}),/table hash mismatch/);
  assert.throws(()=>engine.completeSigilNegotiation("h",{sessionId:"s",peerId:"b",
    tableHash:"ed5de7e1",localChallengeEcho:"wrong",peerChallenge:"peer",peerChallengeEcho:"peer",roundTripMs:2,
    observedAt:12,bidirectional:true}),/challenge echo mismatch/);
  assert.throws(()=>engine.completeSigilNegotiation("h",{sessionId:"s",peerId:"b",
    tableHash:"ed5de7e1",localChallengeEcho:"nonce",peerChallenge:"peer",peerChallengeEcho:"peer",roundTripMs:2,
    observedAt:12,bidirectional:false}),/bidirectional/);
});

test("pre-compounded XOR stream applies ordered deltas and rejects gaps and duplicates", () => {
  const tx = new SigilTransitionEncoder({streamId:"sigil-map-1",epoch:1,
    initialState:Uint8Array.from([0,0,0,0])});
  const rx = new SigilTransitionReceiver();
  assert.equal(rx.apply(tx.checkpoint()).accepted,true);
  const d1 = tx.encode(Uint8Array.from([1,2,3,4]));
  assert.deepEqual([...d1.payload],[1,2,3,4]);
  assert.deepEqual([...rx.apply(d1).state],[1,2,3,4]);
  assert.equal(rx.apply(d1).reason,"REPLAY_OR_DUPLICATE");
  const d2 = tx.encode(Uint8Array.from([1,2,3,5]));
  const gap = {...d2,sequence:d2.sequence+1};
  assert.equal(rx.apply(gap).reason,"SEQUENCE_GAP");
  assert.deepEqual([...rx.apply(tx.checkpoint()).state],[1,2,3,5]);
});

test("pre-compounded stream requires a checkpoint for a new receiver or epoch", () => {
  const tx = new SigilTransitionEncoder({streamId:"s",epoch:2,initialState:Uint8Array.from([9,8])});
  const delta = tx.encode(Uint8Array.from([8,8]));
  const rx = new SigilTransitionReceiver();
  assert.equal(rx.apply(delta).reason,"NEED_CHECKPOINT");
  assert.equal(rx.apply(tx.checkpoint()).reason,"CHECKPOINT_APPLIED");
  assert.deepEqual([...rx.state],[8,8]);
});
