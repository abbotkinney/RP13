# RPJ / RP-13 integration

**Status:** initial executable HTTP binding on `feature/rpj-binding`; L0 lab mode and L1 signed mode. This document is an integration profile for the current RP-13 repository, not a claim that every item in the uploaded RPJ proposal is implemented.

## What is implemented

- `rp13_rpj.py` validates RPJ v1 JSON envelopes containing 1–16 Base64-encoded, unchanged 13-byte RP-13 frames.
- Frame decoding and semantic admission remain owned by `rp13_codec.py` and `rp13_state_engine.py`.
- Optional `n` is checked against each frame's existing origin field. Frames without an origin field cannot be assigned a declared `n`.
- `id` is SHA-256 over the deterministic RPJ signing input. A bounded 300-second cache suppresses duplicate submissions.
- L1 signatures use HMAC-SHA256 with a per-node key of at least 32 bytes. The signed input is ASCII:
  `RPJ1|ts|node-or-0|exp-or-0|base64(frame1).base64(frame2)...`
  Including `exp` prevents a relay from extending an envelope's lifetime without invalidating the signature.
- `rp13_rpj_server.py` exposes `POST /v1/frames`, `GET /v1/health`, and `GET /v1/tables/{crc32}`. The table endpoint currently serves the configured anchors table only.
- The HTTP gateway calls the existing StateEngine. It does not introduce new opcodes, mutate frame layouts, or bypass the existing admission rules.

## Run it

Create an anchors file containing one or more existing 8-byte anchor records, then configure per-node keys as hex in the process environment:

```sh
export RPJ_KEYS_JSON='{"7":"<64-or-more-hex-characters>"}'
python3 rp13_rpj_server.py --anchors anchors.bin --host 127.0.0.1 --port 8099
```

For a trusted local bench only, unsigned L0 can be explicitly enabled:

```sh
python3 rp13_rpj_server.py --anchors anchors.bin --allow-unsigned-l0
```

Do not expose unsigned L0 to the public internet. Production deployments should terminate TLS at a trusted reverse proxy, protect the key configuration, and restrict network access. HMAC keys are provisioned out of band; they are never placed in radio frames.

## Compatibility boundaries

1. The current `0x22 WEB_ACTION` frame contains page ID, button ID, sender ID, and eight argument bytes. It does **not** contain the service ID described by an earlier RPJ draft. The gateway rejects an `s` field rather than reinterpret those bytes. Service-anycast needs a separately specified wire representation and conformance vectors.
2. The current RP-13 v1 frame itself has no cryptographic identity. L1 HMAC authenticates the RPJ submission to this gateway, not a radio transmission end-to-end. A downstream radio gateway must preserve the authenticated peer context if that trust is to cross the bridge.
3. The HMAC profile here is a concrete integration choice; it is not wire-compatible with an unspecified signature algorithm in the proposal. Key rotation, revocation, and persistent replay storage remain deployment work. The included idempotency cache is in-memory and resets on restart.
4. SSE/WebSocket subscriptions (RPJ L2), Nostr events, and LXMF/Reticulum adapters are not implemented by this initial HTTP gateway. They remain carriers to add behind the same validated envelope, not separate frame formats.
5. The table endpoint serves only the active anchors table. Atom dictionaries and RPEX/application manifests need explicit authenticated table registration before being exposed through this endpoint.

## Security and operational posture

- JSON is an edge envelope only; frames are decoded as Base64 and passed to the canonical codec without rebuilding their bytes.
- Body size is capped, frame count is capped at 16, Base64 is strict, and timestamps are checked against a five-minute clock window.
- Optional envelope expiry is signed and limited to a 24-hour horizon.
- Unsigned mode is opt-in and intended for an isolated bench.
- A successful HTTP response means the existing StateEngine accepted/staged the frame. It does not prove RF delivery, remote application, or end-to-end acknowledgement.
