# RPJ / RP-13 integration

**Status:** executable HTTP L1 gateway and authenticated L2 WebSocket stream on `feature/rpj-binding`. This is an integration profile for the current RP-13 repository, not a claim that every item in the uploaded RPJ proposal is implemented.

## L0/L1 HTTP binding

- `rp13_rpj.py` validates RPJ v1 JSON envelopes containing 1–16 Base64-encoded RP-13 packets: either the unchanged 13-byte base frame or that frame plus the trailing MNP byte (14 bytes total).
- Frame decoding and semantic admission remain owned by `rp13_codec.py` and `rp13_state_engine.py`; the MNP byte is exposed as metadata and the original 13-byte frame is applied to the StateEngine.
- Optional `n` is checked against each frame's existing origin field. Frames without an origin field cannot be assigned a declared `n`.
- `id` is SHA-256 over the deterministic RPJ signing input. A bounded 300-second cache suppresses duplicate submissions.
- L1 signatures use HMAC-SHA256 with a per-node key of at least 32 bytes. The signed input is ASCII:
  `RPJ1|ts|node-or-0|exp-or-0|base64(frame1).base64(frame2)...`
  Including `exp` prevents a relay from extending an envelope's lifetime without invalidating the signature.
- `rp13_rpj_server.py` exposes `POST /v1/frames`, `GET /v1/health`, and `GET /v1/tables/{crc32}`. The table endpoint currently serves the configured anchors table only.
- The HTTP gateway calls the existing StateEngine. It does not introduce new opcodes, mutate frame layouts, or bypass the existing admission rules.

## L2 browser WebSocket stream

`rp13_rpj_ws.py` provides a browser-compatible WebSocket endpoint at `ws://host:8766/v1/stream` (or `wss://` behind a TLS reverse proxy).

1. A client connects and sends a first text message: `{"op":"subscribe","token":"<read token>"}`.
2. The gateway checks the token using constant-time comparison and replies with `rpj.subscribed` plus the active anchor CRC.
3. A publishing client sends a signed RPJ v1 envelope as JSON text. The gateway verifies its HMAC, validates all frame bytes, applies them to the existing StateEngine, and broadcasts a compact `rpj.frames` event to connected subscribers.
4. Duplicate envelope IDs produce `rpj.duplicate`; invalid envelopes produce `rpj.error`. Each event includes the original frame bytes as lowercase hex, the admission result, timestamp, and optional correlation ID.

Configure both the per-node signing keys and a read token:

```sh
export RPJ_KEYS_JSON='{"7":"<64-or-more-hex-characters>"}'
export RPJ_STREAM_READ_TOKEN='<high-entropy-random-token>'
python3 rp13_rpj_ws.py --anchors anchors.bin --host 127.0.0.1 --port 8766
```

A minimal browser subscriber is included at `lweb/rpj-stream.js`:

```js
import { subscribeRPJ } from "./rpj-stream.js";
const stream = subscribeRPJ({
  url: "wss://your-host.example/v1/stream",
  token: await fetch("/session/rpj-read-token").then(r => r.text()),
  onEvent(event) {
    if (event.type === "rpj.frames") {
      // Decode event.frames hex and hand unchanged 13-byte frames to the
      // browser's existing RP-13 presentation/state adapter.
    }
  },
  onError: console.error,
});
// stream.close() when the page no longer needs the feed.
```

Do not embed a shared read token in a public static website: users can extract it. For public browser clients, put the stream behind an authenticated session/token exchange or issue scoped, short-lived subscriber credentials. Terminate TLS at a trusted reverse proxy; do not expose the default plain `ws://` listener to the public internet. The L2 gateway requires signed L1 publishers and a configured read token. A successful broadcast means local StateEngine admission, not RF delivery or remote acknowledgement.

## Run the HTTP gateway

Create an anchors file containing one or more existing 8-byte anchor records, then configure per-node keys as hex in the process environment:

```sh
export RPJ_KEYS_JSON='{"7":"<64-or-more-hex-characters>"}'
python3 rp13_rpj_server.py --anchors anchors.bin --host 127.0.0.1 --port 8099
```

For a trusted local bench only, unsigned L0 can be explicitly enabled:

```sh
python3 rp13_rpj_server.py --anchors anchors.bin --allow-unsigned-l0
```

Do not expose unsigned L0 to the public internet. Production deployments should terminate TLS at a trusted reverse proxy, protect key configuration, and restrict network access. HMAC keys are provisioned out of band; they are never placed in radio frames.

## Compatibility boundaries

1. The current `0x22 WEB_ACTION` frame contains page ID, button ID, sender ID, and eight argument bytes. It does **not** contain the service ID described by an earlier RPJ draft. The gateway rejects an `s` field rather than reinterpret those bytes. Service-anycast needs a separately specified wire representation and conformance vectors.
2. The current RP-13 v1 frame itself has no cryptographic identity. L1 HMAC authenticates the RPJ submission to this gateway, not a radio transmission end-to-end. A downstream radio gateway must preserve authenticated peer context if that trust is to cross the bridge.
3. The HMAC profile here is a concrete integration choice; it is not wire-compatible with an unspecified signature algorithm in the proposal. Key rotation, revocation, and persistent replay storage remain deployment work. Included idempotency caches are in-memory and reset on restart.
4. L2 WebSocket streaming is implemented as a separate process. SSE, Nostr events, and LXMF/Reticulum adapters are not implemented. They remain carriers to add behind the same validated envelope, not separate frame formats.
5. The table endpoint serves only the active anchors table. Atom dictionaries and RPEX/application manifests need explicit authenticated table registration before being exposed through this endpoint.

## Security and operational posture

- JSON is an edge envelope only; frames are decoded as Base64 and passed to the canonical codec without rebuilding their bytes.
- Body size is capped, frame count is capped at 16, Base64 is strict, and timestamps are checked against a five-minute clock window.
- Optional envelope expiry is signed and limited to a 24-hour horizon.
- Unsigned HTTP mode is opt-in and intended for an isolated bench; the WebSocket stream requires signed publishers.
- A successful HTTP response or WebSocket broadcast means the existing StateEngine accepted/staged the frame. It does not prove RF delivery, remote application, or end-to-end acknowledgement.
