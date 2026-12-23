// L-Web codex v1 (JavaScript). Same table, same bytes, same errors as codex.py.
// Batch: [codex_version u8] then items: [profile u8][payload] (fixed) or
// [profile u8][len u16 BE][payload] (variable), ending at the end or a PAD (0x00).
export function makeCodex(table) {
  const PROFILES = new Map(table.profiles.map(p => [p.byte, p]));
  const BY_ID = new Map(table.profiles.map(p => [p.id, p]));
  const VERSION = table.version;

  function encode(items, { padTo = null } = {}) {
    const out = [VERSION];
    for (const [id, payload] of items) {
      const p = BY_ID.get(id);
      if (!p || p.kind === "pad" || p.kind === "reserved") throw Error(`not an item profile: ${id}`);
      out.push(p.byte);
      if (p.kind === "fixed") { if (payload.length !== p.length) throw Error(`${id} payload must be ${p.length} bytes`); }
      else { const min = p.min_length ?? 1; if (!(payload.length >= min && payload.length <= p.max_length)) throw Error(`${id} payload must be ${min}..${p.max_length} bytes`); out.push(payload.length >> 8, payload.length & 255); }
      out.push(...payload);
    }
    if (padTo !== null) { if (out.length > padTo) throw Error("batch is larger than padTo"); while (out.length < padTo) out.push(0); }
    return Uint8Array.from(out);
  }

  function decode(batch) {
    const b = batch instanceof Uint8Array ? batch : Uint8Array.from(batch);
    if (!b.length) return { version: null, items: [], error: "EMPTY", offset: 0 };
    if (b[0] !== VERSION) return { version: b[0], items: [], error: "UNSUPPORTED_CODEX_VERSION", offset: 0 };
    const d = { version: VERSION, items: [], error: null, offset: null };
    let i = 1;
    while (i < b.length) {
      const p = PROFILES.get(b[i]);
      if (!p || p.kind === "reserved") return Object.assign(d, { error: "UNKNOWN_PROFILE", offset: i });
      if (p.kind === "pad") { if (b.subarray(i).some(x => x)) Object.assign(d, { error: "NONZERO_AFTER_PAD", offset: i }); return d; }
      let n, start;
      if (p.kind === "fixed") { n = p.length; start = i + 1; }
      else {
        if (i + 3 > b.length) return Object.assign(d, { error: "TRUNCATED", offset: i });
        n = (b[i + 1] << 8) | b[i + 2]; start = i + 3;
        const min = p.min_length ?? 1;
        if (!(n >= min && n <= p.max_length)) return Object.assign(d, { error: "BAD_LENGTH", offset: i });
      }
      if (start + n > b.length) return Object.assign(d, { error: "TRUNCATED", offset: i });
      d.items.push({ profile: p.id, payload: b.slice(start, start + n) });
      i = start + n;
    }
    return d;
  }

  async function digest() {
    const canon = JSON.stringify(sortKeys(table));
    const h = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(canon));
    return [...new Uint8Array(h)].map(x => x.toString(16).padStart(2, "0")).join("").slice(0, 8);
  }

  return { VERSION, PROFILES, BY_ID, encode, decode, digest };
}

function sortKeys(v) {
  if (Array.isArray(v)) return v.map(sortKeys);
  if (v && typeof v === "object") return Object.fromEntries(Object.keys(v).sort().map(k => [k, sortKeys(v[k])]));
  return v;
}
