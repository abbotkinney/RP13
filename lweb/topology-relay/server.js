import http from "node:http";
import { WebSocket, WebSocketServer } from "ws";
import { equalSecret, parseSnapshot } from "./relay-core.js";

const port = Number(process.env.PORT || 10000);
const hostToken = process.env.LWEB_TOPOLOGY_HOST_TOKEN;
if (!hostToken || hostToken.length < 32) {
  throw new Error("LWEB_TOPOLOGY_HOST_TOKEN must be configured with at least 32 characters");
}

let hostSocket = null;
let latestSnapshot = null;
let lastUpdateAt = null;
let lastHostActivityAt = null;
const viewers = new Set();

const server = http.createServer((req, res) => {
  if (req.url === "/healthz" && req.method === "OPTIONS") {
    res.writeHead(204, { "access-control-allow-origin": "*", "access-control-allow-methods": "GET, OPTIONS", "access-control-allow-headers": "accept", "cache-control": "no-store" });
    res.end();
    return;
  }
  if (req.url === "/healthz" && req.method === "GET") {
    const body = JSON.stringify({
      ok: true,
      hostConnected: Boolean(hostSocket && hostSocket.readyState === WebSocket.OPEN),
      hasSnapshot: Boolean(latestSnapshot),
      snapshotAgeSeconds: lastUpdateAt === null ? null : Math.max(0, Math.floor((Date.now() - lastUpdateAt) / 1000)),
      hostActivityAgeSeconds: lastHostActivityAt === null ? null : Math.max(0, Math.floor((Date.now() - lastHostActivityAt) / 1000)),
      viewers: viewers.size
    });
    res.writeHead(200, { "content-type": "application/json", "cache-control": "no-store", "access-control-allow-origin": "*" });
    res.end(body);
    return;
  }
  res.writeHead(404, { "content-type": "text/plain" });
  res.end("not found");
});

const wss = new WebSocketServer({ noServer: true, maxPayload: 2 * 1024 * 1024 });
server.on("upgrade", (req, socket, head) => {
  const path = new URL(req.url, "http://localhost").pathname;
  if (path !== "/host" && path !== "/viewer") {
    socket.write("HTTP/1.1 404 Not Found\r\n\r\n");
    socket.destroy();
    return;
  }
  wss.handleUpgrade(req, socket, head, ws => {
    ws.route = path;
    wss.emit("connection", ws, req);
  });
});

function broadcast(snapshot) {
  const payload = JSON.stringify(snapshot);
  for (const viewer of viewers) {
    if (viewer.readyState === WebSocket.OPEN) viewer.send(payload);
  }
}

wss.on("connection", ws => {
  ws.isAlive = true;
  ws.on("pong", () => { ws.isAlive = true; });

  if (ws.route === "/viewer") {
    viewers.add(ws);
    if (latestSnapshot) ws.send(JSON.stringify(latestSnapshot));
    ws.on("message", () => ws.close(1008, "viewer is read-only"));
    ws.on("close", () => viewers.delete(ws));
    return;
  }

  let authenticated = false;
  const authTimer = setTimeout(() => {
    if (!authenticated) ws.close(4001, "authentication timeout");
  }, 10000);

  ws.on("message", raw => {
    if (!authenticated) {
      let message;
      try { message = JSON.parse(raw.toString()); } catch {
        ws.close(4002, "invalid authentication message");
        return;
      }
      if (message.type !== "auth" || !equalSecret(message.token, hostToken)) {
        ws.close(4003, "host authentication failed");
        return;
      }
      authenticated = true;
      clearTimeout(authTimer);
      if (hostSocket && hostSocket !== ws) hostSocket.close(4004, "replaced by a newer host connection");
      hostSocket = ws;
      lastHostActivityAt = Date.now();
      ws.send(JSON.stringify({ type: "ready" }));
      return;
    }

    try {
      const message = JSON.parse(raw.toString());
      if (message && message.type === "heartbeat") {
        lastHostActivityAt = Date.now();
        ws.send(JSON.stringify({ type: "heartbeat_ack" }));
        return;
      }
      const snapshot = parseSnapshot(raw.toString());
      latestSnapshot = snapshot;
      lastUpdateAt = Date.now();
      lastHostActivityAt = lastUpdateAt;
      broadcast(snapshot);
    } catch (error) {
      ws.close(4005, String(error.message || "invalid snapshot").slice(0, 120));
    }
  });

  ws.on("close", () => {
    clearTimeout(authTimer);
    if (hostSocket === ws) hostSocket = null;
  });
  ws.on("error", () => {
    clearTimeout(authTimer);
    if (hostSocket === ws) hostSocket = null;
  });
});

const heartbeat = setInterval(() => {
  for (const ws of wss.clients) {
    if (ws.isAlive === false) {
      ws.terminate();
      continue;
    }
    ws.isAlive = false;
    ws.ping();
  }
}, 30000);

server.listen(port, "0.0.0.0", () => {
  console.log(`LWeb topology relay listening on ${port}`);
});
server.on("close", () => clearInterval(heartbeat));
