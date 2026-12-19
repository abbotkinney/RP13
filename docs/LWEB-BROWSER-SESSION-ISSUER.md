# LWeb browser session issuer and rendezvous gateway

## Purpose

A stateless Canoe page must not contain a reusable RPJ HMAC key or a long-lived gateway password. The browser redeems a one-use operator join code for a short-lived session. The RPJ HMAC key remains on the RP13 host.

## Host configuration

Set the following on the RP13 HTTP gateway and WebSocket gateway. The two services must use the same secret and session database.

- `RPJ_KEYS_JSON`: JSON object mapping RP-13 node IDs to 32-byte-or-longer HMAC keys encoded as hex.
- `RPJ_SESSION_SECRET`: at least 32 random bytes encoded as hex; signs session tokens.
- `RPJ_JOIN_TOKENS_JSON`: JSON object mapping one-use random join codes to `{"node_id":7,"gateway_id":4097}` identity bindings.
- `RPJ_SESSION_DB`: shared persistent SQLite path used to record redeemed join codes. The path must be on durable storage and writable by both services.
- `RPJ_BROWSER_ORIGINS`: comma-separated exact HTTPS origins permitted to call the HTTP session/signing endpoints and open the WebSocket (for example `https://canoe-stateless.onrender.com`). No wildcard origins are used when browser sessions are enabled.
- `RPJ_STREAM_READ_TOKEN`: optional legacy read-only token. It cannot publish or rendezvous.

Example shape (replace every example value with fresh secrets):

```sh
export RPJ_KEYS_JSON='{"7":"<64-or-more-hex-characters>"}'
export RPJ_SESSION_SECRET="<64-or-more-hex-characters>"
export RPJ_JOIN_TOKENS_JSON='{"<one-use-random-code>":{"node_id":7,"gateway_id":4097}}'
export RPJ_SESSION_DB="/var/lib/rpj/sessions.sqlite3"
export RPJ_BROWSER_ORIGINS="https://canoe-stateless.onrender.com"
```

Do not commit these values. Put the HTTP gateway behind HTTPS and the WebSocket gateway behind WSS. The join code is delivered out of band to the operator/tester and is redeemed once.

## HTTP endpoints

### POST /v1/session

Request:

```json
{"join_code":"<one-use-code>","gateway_id":4097}
```

The issuer checks the configured gateway-to-node binding, consumes the join code in SQLite, and returns a 10-minute bearer token with `read`, `publish`, and `signal` scopes.

### POST /v1/sign

Requires `Authorization: Bearer <session-token>`.

Request:

```json
{"frame":"<base64-encoded-13-byte-RP13-frame>"}
```

The host checks the token scope, frame origin, and node binding, then signs the unchanged RP-13 frame using the host-held per-node RPJ HMAC key. The browser never receives that key. RPJ v1 currently accepts the 13-byte RP-13 frame; do not assume the endpoint signs 19-byte RP13E frames.

## WebSocket rendezvous

The WebSocket gateway accepts the same scoped session token in its subscribe message. Session claims bind the socket to a gateway ID and RP-13 node ID. Publishing is accepted only for that node ID. Rendezvous messages are relayed only to authenticated online peers and only with the `signal` scope.

- `announce`: relays a signed peer descriptor to other authenticated browser nodes.
- `offer`, `answer`, `ice`, `close`: relays an authenticated peer-to-peer signaling envelope to one target gateway ID.
- The server derives the sender ID from the session; it does not trust the sender field supplied by JavaScript.
- Browser peers verify the pinned Ed25519 identity, announcement expiry, and signature on every signaling envelope.

The rendezvous service is an introduction point, not a mesh authority. It does not grant membership, relay DataChannel payloads, or infer trust from an online socket.

## Operational limits

- Session tokens expire after 10 minutes by default. A new one-use code is required after expiry; automated refresh is not yet implemented.
- Join-code consumption is durable only when `RPJ_SESSION_DB` is configured on persistent storage.
- The SQLite session store must be shared by HTTP and WebSocket processes.
- Use short-lived TURN credentials from an operator-controlled TURN service. Do not bake TURN passwords into the static Canoe page.
- WebRTC direct paths are attempted by ICE; TURN is the fallback relay. TURN bandwidth and abuse limits must be configured operationally.
- The static Render page alone cannot host the session issuer, private keys, Reticulum, or radio hardware. Those remain host services.

## Security boundary

A session proves that a one-use join credential was redeemed for a configured node binding. The Ed25519 device identity is separately pinned and signs peer announcements and signaling. The RPJ HMAC key remains host-side. Discovery, identity, authorization, and physical transmit permission remain separate decisions.
