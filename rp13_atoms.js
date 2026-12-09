export const ApplyResult = Object.freeze({
  APPLIED: "APPLIED",
  DROP_MALFORMED: "DROP_MALFORMED",
  DROP_PREREQ_MISMATCH: "DROP_PREREQ_MISMATCH",
});

export const SlotProfile = Object.freeze({
  UTF8_LITERAL: "utf8-literal",
  ATOM_SENTINEL_V1: "atom-sentinel-v1",
  ATOM_BUNDLE_64X_V1: "atom-bundle-64x-v1",
});

const SENTINEL = 0xff;
const MAX_ATOM_14 = 0x3fff;
const decoder = new TextDecoder("utf-8", { fatal: true });

export class RP13AtomRuntime {
  constructor(dictVersion, entries) {
    if (!Number.isInteger(dictVersion) || dictVersion < 1 || dictVersion > 255) {
      throw new RangeError("dictVersion must be 1..255");
    }
    if (!Array.isArray(entries) || entries.length > 0xffff) {
      throw new TypeError("entries must be an array of at most 65535 strings");
    }
    this.dictVersion = dictVersion;
    this.idToText = new Map();
    entries.forEach((text, index) => {
      if (typeof text !== "string" || text.length === 0) {
        throw new TypeError("dictionary entries must be nonempty strings");
      }
      this.idToText.set(index + 1, text);
    });
  }

  decode64x(payload, minDictVersion = 2) {
    if (!(payload instanceof Uint8Array) || payload.length !== 8 ||
        payload[0] !== SENTINEL) {
      throw new TypeError("invalid 64x payload");
    }
    if (!Number.isInteger(minDictVersion) || minDictVersion < 2 ||
        minDictVersion > 255 || this.dictVersion < 2 ||
        payload[1] !== this.dictVersion || payload[1] < minDictVersion ||
        this.idToText.size > MAX_ATOM_14) {
      throw new RangeError("64x dictionary/profile version mismatch");
    }
    let packed = 0n;
    for (let i = 2; i < 8; i++) packed = (packed << 8n) | BigInt(payload[i]);
    const variant64 = Number((packed >> 42n) & 0x3fn);
    const ids = [
      Number((packed >> 28n) & 0x3fffn),
      Number((packed >> 14n) & 0x3fffn),
      Number(packed & 0x3fffn),
    ];
    if (ids[0] === 0) throw new RangeError("atom_0 must be nonzero");
    let padding = false;
    const tokens = [];
    for (const id of ids) {
      if (id === 0) { padding = true; continue; }
      if (padding || !this.idToText.has(id)) {
        throw new RangeError("noncanonical padding or unknown atom ID");
      }
      tokens.push(this.idToText.get(id));
    }
    return { variant64, tokens };
  }

  applyPatchExPayload({
    payload, slotId, slotProfile, minDictVersion = 2,
    allowedSlots, pageSlots, expand64xFn,
  }) {
    if (!(payload instanceof Uint8Array) || payload.length !== 8 ||
        !(allowedSlots instanceof Set) || !(pageSlots instanceof Map) ||
        !Number.isInteger(slotId) || slotId < 0 || slotId > 255) {
      return ApplyResult.DROP_MALFORMED;
    }
    if (!allowedSlots.has(slotId)) return ApplyResult.DROP_PREREQ_MISMATCH;

    if (slotProfile === SlotProfile.UTF8_LITERAL) {
      if (payload[0] === SENTINEL) return ApplyResult.DROP_MALFORMED;
      const zero = payload.indexOf(0);
      try {
        const value = decoder.decode(zero < 0 ? payload : payload.subarray(0, zero));
        pageSlots.set(slotId, value);
        return ApplyResult.APPLIED;
      } catch {
        return ApplyResult.DROP_MALFORMED;
      }
    }

    if (slotProfile === SlotProfile.ATOM_SENTINEL_V1) {
      if (payload[0] !== SENTINEL || payload[1] === 0 ||
          payload[1] !== this.dictVersion) return ApplyResult.DROP_PREREQ_MISMATCH;
      const view = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
      const ids = [view.getUint16(2, false), view.getUint16(4, false), view.getUint16(6, false)];
      if (ids[0] === 0) return ApplyResult.DROP_PREREQ_MISMATCH;
      let padding = false;
      const parts = [];
      for (const id of ids) {
        if (id === 0) { padding = true; continue; }
        if (padding || !this.idToText.has(id)) return ApplyResult.DROP_PREREQ_MISMATCH;
        parts.push(this.idToText.get(id));
      }
      pageSlots.set(slotId, parts.join(" "));
      return ApplyResult.APPLIED;
    }

    if (slotProfile !== SlotProfile.ATOM_BUNDLE_64X_V1) {
      return ApplyResult.DROP_PREREQ_MISMATCH;
    }
    if (typeof expand64xFn !== "function") return ApplyResult.DROP_PREREQ_MISMATCH;

    let decoded;
    let staged;
    try {
      decoded = this.decode64x(payload, minDictVersion);
      staged = expand64xFn(decoded.variant64, [...decoded.tokens]);
      if (staged === null || typeof staged !== "object" || Array.isArray(staged)) {
        return ApplyResult.DROP_PREREQ_MISMATCH;
      }
      const entries = Object.entries(staged);
      if (entries.length === 0 || entries.length > 16) return ApplyResult.DROP_PREREQ_MISMATCH;
      const validated = [];
      const seen = new Set();
      for (const [key, value] of entries) {
        const target = Number(key);
        if (!Number.isInteger(target) || target < 0 || target > 255 ||
            !allowedSlots.has(target) || seen.has(target) || typeof value !== "string") {
          return ApplyResult.DROP_PREREQ_MISMATCH;
        }
        // Reject unpaired surrogates before any page state is changed.
        const encoded = new TextEncoder().encode(value);
        if (encoded.length > 63 || decoder.decode(encoded) !== value) {
          return ApplyResult.DROP_PREREQ_MISMATCH;
        }
        seen.add(target);
        validated.push([target, value]);
      }
      // Commit only after the entire expansion and every destination is validated.
      for (const [target, value] of validated) pageSlots.set(target, value);
      return ApplyResult.APPLIED;
    } catch {
      return ApplyResult.DROP_PREREQ_MISMATCH;
    }
  }
}
