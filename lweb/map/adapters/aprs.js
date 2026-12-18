// APRS-IS resource document -> map discovery node.
// A feed position is not proof of transmitter identity or an active RF path.
export const APRS_MAP_SOURCE = Object.freeze({
  id: "aprs-is-resource-feed",
  label: "APRS-IS resource feed",
  policy: "Public feed positions are unverified declarations, not LWeb-authorized peers."
});

export function fromAPRSResource(document) {
  if (!document || typeof document !== "object" ||
      document.schema !== "lweb.aprs.position.v1") {
    throw new TypeError("unsupported APRS resource schema");
  }
  const station = typeof document.station === "string"
    ? document.station.toUpperCase() : "";
  if (!/^[A-Z0-9]{1,6}(?:-[0-9]{1,2})?$/.test(station)) {
    throw new TypeError("invalid APRS station callsign");
  }
  const lat = document.latitude, lon = document.longitude;
  if (typeof lat !== "number" || !Number.isFinite(lat) || lat < -90 || lat > 90 ||
      typeof lon !== "number" || !Number.isFinite(lon) || lon < -180 || lon > 180) {
    throw new RangeError("invalid APRS resource coordinates");
  }
  if (document.source_verification !== "unverified-aprs-is" ||
      document.feed !== "APRS-IS") {
    throw new TypeError("APRS resource trust marker is missing");
  }
  const receivedAt = document.received_at;
  if (!Number.isSafeInteger(receivedAt) || receivedAt < 0) {
    throw new TypeError("invalid APRS feed receive timestamp");
  }
  const raw = typeof document.raw_packet === "string"
    ? document.raw_packet.slice(0, 512) : "";
  return {
    nodes: [{
      id: "external:aprs:" + station,
      label: station + " · APRS-IS",
      kind: "amateur-radio-aprs-station",
      source: APRS_MAP_SOURCE.id,
      sourceRecordId: station,
      lat,
      lon,
      role: "Position reported through APRS-IS; RF reachability not verified",
      observedAt: receivedAt,
      evidence: "declared",
      memory: "encounter",
      trust: "unverified-aprs-is",
      availability: "feed-observation",
      authorization: "not-authorized",
      transports: ["internet"],
      provenance: "APRS-IS feed packet; station identity and RF path are unverified",
      metadata: {
        destination: typeof document.destination === "string" ? document.destination : null,
        path: Array.isArray(document.path) ? document.path.slice(0, 16) : [],
        symbolTable: typeof document.symbol_table === "string" ? document.symbol_table : null,
        symbol: typeof document.symbol === "string" ? document.symbol : null,
        comment: typeof document.comment === "string" ? document.comment.slice(0, 160) : null,
        rawPacket: raw,
        feed: "APRS-IS",
        receivedAt,
        sourceVerification: "unverified-aprs-is"
      }
    }],
    links: [],
    observations: [{
      id: "aprs-is:" + station + ":" + receivedAt,
      subject: "external:aprs:" + station,
      kind: "feed-position-report",
      source: APRS_MAP_SOURCE.id,
      observedAt: receivedAt,
      evidence: "declared",
      memory: "encounter",
      detail: raw.slice(0, 512)
    }]
  };
}
