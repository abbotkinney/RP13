const ALLOWED_TOP_LEVEL = new Set([
  "schema", "privacy", "gateway_count", "online_gateway_count",
  "observed_node_count", "traffic_1m", "traffic_5m", "traffic_60m",
  "generated_at",
]);
const ALLOWED_TRAFFIC_KEYS = new Set([
  "rx", "tx", "rx_bytes", "tx_bytes", "rx_packets", "tx_packets",
  "bytes", "packets", "messages", "frames",
]);

function nonNegativeInteger(value) {
  return Number.isSafeInteger(value) && value >= 0;
}

function sanitizeTraffic(value) {
  if (nonNegativeInteger(value)) return value;
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new TypeError("traffic fields must be aggregate integers or metric objects");
  }
  const keys = Object.keys(value);
  if (keys.length > ALLOWED_TRAFFIC_KEYS.size ||
      keys.some(key => !ALLOWED_TRAFFIC_KEYS.has(key))) {
    throw new TypeError("traffic field contains an unapproved metric");
  }
  const safe = {};
  for (const key of keys) {
    if (!nonNegativeInteger(value[key])) {
      throw new TypeError("traffic metrics must be non-negative safe integers");
    }
    safe[key] = value[key];
  }
  return safe;
}

export function validatePublicSummary(data) {
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    throw new TypeError("public R-LINK summary must be an object");
  }
  if (Object.keys(data).some(key => !ALLOWED_TOP_LEVEL.has(key))) {
    throw new TypeError("public R-LINK summary contains non-public fields");
  }
  if (data.schema !== "rlink-public-summary/1" || data.privacy !== "aggregate-only") {
    throw new TypeError("expected aggregate-only public R-LINK snapshot");
  }
  if (!nonNegativeInteger(data.gateway_count) ||
      !nonNegativeInteger(data.online_gateway_count) ||
      data.online_gateway_count > data.gateway_count ||
      !nonNegativeInteger(data.observed_node_count)) {
    throw new TypeError("public R-LINK counts are invalid");
  }
  if (typeof data.generated_at !== "string" || data.generated_at.length > 64 ||
      !Number.isFinite(Date.parse(data.generated_at))) {
    throw new TypeError("public R-LINK generation timestamp is invalid");
  }
  return Object.freeze({
    gateway_count: data.gateway_count,
    online_gateway_count: data.online_gateway_count,
    observed_node_count: data.observed_node_count,
    traffic_1m: sanitizeTraffic(data.traffic_1m),
    traffic_5m: sanitizeTraffic(data.traffic_5m),
    traffic_60m: sanitizeTraffic(data.traffic_60m),
    generated_at: data.generated_at,
  });
}

export function resolveRLinkBase(raw, pageUrl) {
  const url = new URL((typeof raw === "string" ? raw.trim() : "") || "/rlink", pageUrl);
  const localHosts = new Set(["localhost", "127.0.0.1", "[::1]", "::1"]);
  if (url.username || url.password || url.search || url.hash) {
    throw new TypeError("R-LINK API base must not contain credentials, query, or fragment");
  }
  if (url.protocol !== "https:" && !(url.protocol === "http:" && localHosts.has(url.hostname))) {
    throw new TypeError("R-LINK API must use HTTPS (or localhost for development)");
  }
  return url.href.replace(/\/+$/, "");
}

function mountPublicPanel() {
  const byId = suffix => document.getElementById("rlink-" + suffix);
  const required = ["api", "connect", "status", "gateways", "observed",
    "enrolled", "supervisor", "authorized", "events", "capacity", "feed"];
  const els = Object.fromEntries(required.map(key => [key, byId(key)]));
  if (required.some(key => !els[key])) return;

  let requestSequence = 0;
  let activeRequest = null;

  async function readSnapshot(base, signal) {
    const response = await fetch(base + "/api/v1/snapshot", {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      signal,
    });
    if (!response.ok) throw new Error("snapshot HTTP " + response.status);
    return validatePublicSummary(await response.json());
  }

  function render(summary) {
    els.gateways.textContent =
      summary.online_gateway_count + " / " + summary.gateway_count;
    els.observed.textContent = String(summary.observed_node_count);
    els.enrolled.textContent = "Private";
    els.supervisor.textContent = "Private";
    els.authorized.textContent = "Private";
    els.events.textContent = "Private";
    els.capacity.textContent = JSON.stringify({
      privacy: "aggregate-only",
      traffic_1m: summary.traffic_1m,
      traffic_5m: summary.traffic_5m,
      traffic_60m: summary.traffic_60m,
    }, null, 2);
    els.feed.textContent =
      "Public aggregate mode does not expose individual events or event streams.";
    els.status.textContent = "Public aggregate snapshot · " + summary.generated_at;
  }

  async function connect() {
    const sequence = ++requestSequence;
    activeRequest?.abort();
    activeRequest = null;
    let base;
    try {
      base = resolveRLinkBase(els.api.value, location.href);
    } catch (error) {
      els.status.textContent = error.message;
      return;
    }
    const controller = new AbortController();
    activeRequest = controller;
    els.status.textContent = "Loading public aggregate snapshot…";
    try {
      const summary = await readSnapshot(base, controller.signal);
      if (sequence !== requestSequence) return;
      render(summary);
      els.status.textContent = "Public aggregate view connected · read only · " + summary.generated_at;
    } catch (error) {
      if (sequence !== requestSequence || error?.name === "AbortError") return;
      els.status.textContent = "Snapshot unavailable: " + error.message;
    }
  }

  els.connect.addEventListener("click", connect);
}

if (typeof document !== "undefined") mountPublicPanel();
