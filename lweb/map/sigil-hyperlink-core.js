/* Native sigil hyperlink and pre-compounded transition primitives.
 *
 * This is semantic engine code, not a new RP13 wire opcode. It uses the
 * authoritative LWeb topology store. Physical transport supplies the actual
 * challenge exchange and evidence; this module records and validates the
 * resulting state transition but does not claim cryptographic identity.
 */

const u16 = (n, label) => {
  if (!Number.isInteger(n) || n < 0 || n > 0xffff) throw new RangeError(label + " must be uint16");
  return n;
};
const nonempty = (v, label) => {
  if (typeof v !== "string" || !v.trim() || v.length > 256) throw new TypeError(label + " must be a non-empty string");
  return v;
};
const hash32 = v => {
  if (typeof v !== "string" || !/^[0-9a-f]{8}$/i.test(v)) throw new TypeError("tableHash must be eight hex digits");
  return v.toLowerCase();
};

/** One reversible edge: applying the token at either endpoint reaches the other. */
export function encodeReversePointer(parentSigil, childSigil) {
  return u16(parentSigil, "parentSigil") ^ u16(childSigil, "childSigil");
}
export function reversePointerHop(currentSigil, edgeToken) {
  return u16(currentSigil, "currentSigil") ^ u16(edgeToken, "edgeToken");
}

/** Five-bit parent/child PHY pointer used by constrained node discovery. */
export function encodeFiveBitParentChildPointer(parentSigil, childSigil) {
  for (const [value, label] of [[parentSigil, "parentSigil"], [childSigil, "childSigil"]]) {
    if (!Number.isInteger(value) || value < 0 || value > 31) throw new RangeError(label + " must be 0..31");
  }
  if (parentSigil === childSigil) throw new RangeError("five-bit parent and child sigils must differ");
  return parentSigil ^ childSigil;
}
export function reverseFiveBitParentChildHop(currentSigil, edgeToken) {
  if (!Number.isInteger(currentSigil) || currentSigil < 0 || currentSigil > 31 ||
      !Number.isInteger(edgeToken) || edgeToken < 0 || edgeToken > 31) {
    throw new RangeError("five-bit sigil and edge token must be 0..31");
  }
  return currentSigil ^ edgeToken;
}

function xorBytes(a, b) {
  if (!(a instanceof Uint8Array) || !(b instanceof Uint8Array) || a.length !== b.length) {
    throw new TypeError("XOR states must be equal-length Uint8Arrays");
  }
  return Uint8Array.from(a, (v, i) => v ^ b[i]);
}
function transitionRecord(r) {
  if (!r || typeof r !== "object") throw new TypeError("transition record required");
  nonempty(r.streamId, "streamId");
  u16(r.epoch, "epoch");
  if (!Number.isInteger(r.sequence) || r.sequence < 0 || r.sequence > 0xffffffff) throw new RangeError("sequence must be uint32");
  if (!(r.payload instanceof Uint8Array) || r.payload.length === 0) throw new TypeError("transition payload must be non-empty Uint8Array");
  if (r.kind !== "checkpoint" && r.kind !== "xor-delta") throw new TypeError("unknown transition kind");
}

/** Sender-side pre-compounding. Checkpoints are explicit resynchronization points. */
export class SigilTransitionEncoder {
  constructor({streamId, epoch = 1, initialState}) {
    this.streamId = nonempty(streamId, "streamId");
    this.epoch = u16(epoch, "epoch");
    if (!(initialState instanceof Uint8Array) || initialState.length === 0) throw new TypeError("initialState must be non-empty Uint8Array");
    this.state = Uint8Array.from(initialState);
    this.sequence = 0;
  }
  checkpoint() {
    return {streamId:this.streamId, epoch:this.epoch, sequence:this.sequence,
      kind:"checkpoint", payload:Uint8Array.from(this.state)};
  }
  encode(nextState) {
    if (!(nextState instanceof Uint8Array) || nextState.length !== this.state.length) throw new TypeError("nextState length mismatch");
    if (this.sequence === 0xffffffff) throw new RangeError("sequence exhausted; start a new epoch");
    const payload = xorBytes(this.state, nextState);
    this.state = Uint8Array.from(nextState);
    this.sequence += 1;
    return {streamId:this.streamId, epoch:this.epoch, sequence:this.sequence, kind:"xor-delta", payload};
  }
}

/** Receiver-side strict ordering and checkpoint recovery. No silent gap application. */
export class SigilTransitionReceiver {
  constructor() { this.streamId = null; this.epoch = null; this.sequence = null; this.state = null; }
  apply(record) {
    try { transitionRecord(record); } catch (error) { return {accepted:false, reason:"MALFORMED", detail:error.message}; }
    if (record.kind === "checkpoint") {
      if (this.streamId === record.streamId && this.epoch === record.epoch &&
          this.sequence !== null && record.sequence < this.sequence) {
        return {accepted:false, reason:"STALE_CHECKPOINT"};
      }
      if (this.streamId === record.streamId && this.epoch !== null && record.epoch < this.epoch) {
        return {accepted:false, reason:"STALE_EPOCH"};
      }
      this.streamId = record.streamId;
      this.epoch = record.epoch;
      this.sequence = record.sequence;
      this.state = Uint8Array.from(record.payload);
      return {accepted:true, reason:"CHECKPOINT_APPLIED", state:Uint8Array.from(this.state), sequence:this.sequence};
    }
    if (this.streamId !== record.streamId || this.epoch !== record.epoch || this.state === null) {
      return {accepted:false, reason:"NEED_CHECKPOINT"};
    }
    if (record.payload.length !== this.state.length) return {accepted:false, reason:"STATE_LENGTH_MISMATCH"};
    if (record.sequence !== this.sequence + 1) {
      return {accepted:false, reason:record.sequence <= this.sequence ? "REPLAY_OR_DUPLICATE" : "SEQUENCE_GAP"};
    }
    this.state = xorBytes(this.state, record.payload);
    this.sequence = record.sequence;
    return {accepted:true, reason:"DELTA_APPLIED", state:Uint8Array.from(this.state), sequence:this.sequence};
  }
}

/**
 * Native semantic core for sigil-backed physical hyperlinks. A discovered edge
 * is directional until the transport reports a matching challenge round trip.
 * "verified" means observed round-trip, not cryptographic identity or permission.
 */
export class SigilHyperlinkCore {
  constructor(store) {
    if (!store || typeof store.upsertLink !== "function" || typeof store.snapshot !== "function") {
      throw new TypeError("authoritative topology store required");
    }
    this.store = store;
  }
  discover({id, from, to, tableHash, parentSigil, childSigil, transport="unknown", observedAt, source="sigil"}) {
    id = nonempty(id, "id"); from = nonempty(from, "from"); to = nonempty(to, "to");
    tableHash = hash32(tableHash);
    parentSigil = u16(parentSigil, "parentSigil"); childSigil = u16(childSigil, "childSigil");
    if (parentSigil === childSigil) throw new RangeError("hyperlink endpoints must differ");
    if (!this.store.snapshot().nodes.some(n => n.id === from) || !this.store.snapshot().nodes.some(n => n.id === to)) {
      throw new Error("sigil hyperlink endpoints must already exist in the shared topology");
    }
    if (observedAt !== undefined && (!Number.isFinite(observedAt) || observedAt < 0)) throw new RangeError("observedAt must be a non-negative timestamp");
    return this.store.upsertLink({
      id, from, to, directed:true, kind:"sigil-physical-hyperlink", source,
      observedAt:observedAt ?? null, lastSeen:observedAt ?? null,
      evidence:"observed", evidenceGrade:observedAt == null ? null : "B",
      state:"discovered", transport, availability:"discovered-only",
      metadata:{sigil:{tableHash,parentSigil,childSigil,edgeToken:encodeReversePointer(parentSigil,childSigil)},
        negotiation:{state:"discovered"}, hyperlinkType:"physical"}
    });
  }
  beginNegotiation(linkId, {sessionId, peerId, tableHash, localChallenge, startedAt}) {
    const link = this._link(linkId);
    const sigil = link.metadata?.sigil;
    if (!sigil) throw new Error("link has no sigil directory binding");
    sessionId = nonempty(sessionId, "sessionId"); peerId = nonempty(peerId, "peerId");
    tableHash = hash32(tableHash); localChallenge = nonempty(localChallenge, "localChallenge");
    if (tableHash !== sigil.tableHash) throw new Error("sigil table hash mismatch");
    if (startedAt !== undefined && (!Number.isFinite(startedAt) || startedAt < 0)) throw new RangeError("startedAt must be non-negative");
    return this.store.upsertLink({...link, state:"contacted", metadata:{...link.metadata,
      negotiation:{state:"negotiating",sessionId,peerId,tableHash,localChallenge,startedAt:startedAt ?? null}}});
  }
  acceptPeerChallenge(linkId, {sessionId, peerId, tableHash, peerChallenge}) {
    const link = this._link(linkId), n = link.metadata?.negotiation;
    if (!n || n.state !== "negotiating") throw new Error("no active hyperlink negotiation");
    if (sessionId !== n.sessionId || peerId !== n.peerId) throw new Error("negotiation context mismatch");
    if (hash32(tableHash) !== n.tableHash) throw new Error("sigil table hash mismatch");
    peerChallenge = nonempty(peerChallenge, "peerChallenge");
    return this.store.upsertLink({...link, metadata:{...link.metadata,
      negotiation:{...n,peerChallenge}}});
  }
  completeNegotiation(linkId, {sessionId, peerId, tableHash, localChallengeEcho, peerChallenge, peerChallengeEcho,
    roundTripMs, observedAt, bidirectional=false}) {
    const link = this._link(linkId), n = link.metadata?.negotiation;
    if (!n || n.state !== "negotiating") throw new Error("no active hyperlink negotiation");
    if (sessionId !== n.sessionId || peerId !== n.peerId) throw new Error("negotiation context mismatch");
    if (hash32(tableHash) !== n.tableHash) throw new Error("sigil table hash mismatch");
    if (localChallengeEcho !== n.localChallenge) throw new Error("challenge echo mismatch");
    if (!n.peerChallenge) throw new Error("peer challenge has not been recorded");
    if (peerChallengeEcho !== n.peerChallenge) throw new Error("peer challenge echo mismatch");
    if (bidirectional !== true) throw new Error("bidirectional round-trip evidence is required");
    if (!Number.isFinite(roundTripMs) || roundTripMs < 0) throw new RangeError("roundTripMs must be non-negative");
    if (!Number.isFinite(observedAt) || observedAt < 0) throw new RangeError("observedAt must be non-negative");
    return this.store.upsertLink({...link, directed:false, state:"verified", evidence:"observed",
      evidenceGrade:"A", availability:"reachable-now", lastSeen:observedAt,
      lastRoundTripAt:observedAt, roundTripMs, metadata:{...link.metadata,
        negotiation:{...n,state:"round-trip-observed",peerChallenge,completedAt:observedAt,
          roundTripMs,bidirectional:true,authenticated:false}}});
  }
  _link(id) {
    const link = this.store.snapshot().links.find(l => l.id === id);
    if (!link) throw new Error("unknown sigil hyperlink: " + id);
    return link;
  }
}
