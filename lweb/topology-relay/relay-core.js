import { timingSafeEqual } from "node:crypto";

export function equalSecret(candidate, expected) {
  if (typeof candidate !== "string" || typeof expected !== "string") return false;
  const a = Buffer.from(candidate, "utf8");
  const b = Buffer.from(expected, "utf8");
  return a.length === b.length && timingSafeEqual(a, b);
}

export function parseSnapshot(raw) {
  if (typeof raw !== "string" || Buffer.byteLength(raw, "utf8") > 2 * 1024 * 1024) {
    throw new Error("snapshot exceeds 2 MiB or is not text");
  }
  const snapshot = JSON.parse(raw);
  if (!snapshot || typeof snapshot !== "object" || Array.isArray(snapshot)) {
    throw new Error("snapshot must be an object");
  }
  if (snapshot.schema_version !== 1 ||
      !Number.isSafeInteger(snapshot.revision) || snapshot.revision < 0 ||
      !Array.isArray(snapshot.nodes) ||
      !Array.isArray(snapshot.links) ||
      !Array.isArray(snapshot.observations)) {
    throw new Error("unsupported LWeb topology snapshot schema");
  }
  if (snapshot.nodes.length > 10000 ||
      snapshot.links.length > 50000 ||
      snapshot.observations.length > 100000) {
    throw new Error("snapshot record limit exceeded");
  }
  return snapshot;
}
