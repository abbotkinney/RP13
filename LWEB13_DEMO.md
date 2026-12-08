# LWeb13 local reverse-pointer demo

Requirements: Python 3.10+, Node.js 22+ for the JavaScript conformance suite, and `websockets` for the local development bus.

## Run the browser demo

```sh
python -m pip install websockets
python lweb13_bus.py
```

Serve the repository directory over local HTTP (for example, `python -m http.server 8000`) and open `http://127.0.0.1:8000/lweb13.html`. The page connects to the bridge WebSocket at the same host on port 8765. On a phone connected to a bridge Wi-Fi network, serve the same static assets from the bridge and the browser will connect to that bridge host rather than its own localhost.

The browser loads the frozen JavaScript receiver from `rp13_state_engine.js`, the precompiled local anchor table from `anchors.js`, and registers local template 1 with slots 1–3 and actions 1–3. Incoming frames are admitted by the receiver before UI changes are applied. `WEB_PATCH_EX` updates the exact `(node_id,page_id,slot_id)` target; legacy `WEB_PATCH` is accepted only when one active page owner matches. No markup or general-purpose text messages are sent over the protocol.

## Run JavaScript/Python parity tests

```sh
npm run test:js
```

The JavaScript tests consume the same `vectors.json` admission and state-digest fixtures as Python. Python remains authoritative; the JavaScript implementation is a port and must match it.

## UDP development input

For UDP testing, send a single 13-byte datagram to `127.0.0.1:9150`; valid frames are fanned out to browser clients. This is a local development prototype, not a hardened network service.

The current demo is a software receiver and local browser integration. It does not yet implement the production bridge's `/directory.json` HTTP endpoint, radio transport, store-and-forward relay policy, or RF hardware behavior.

## Gateway Translator / internet bridge

The Gateway Translator runs only on a node with upstream connectivity. It fetches remote HTTPS/API content, extracts bounded fields, maps common values to locally precompiled dictionary tokens, and publishes them through local LWeb13 templates. Offline nodes render the cached template and received slot values; they do not fetch or execute remote HTML.

The gateway advertises a local page with `0x20 WEB_OPEN`, receives a locally declared `0x22 WEB_ACTION`, performs the upstream fetch, and returns independent `0x23 WEB_PATCH_EX` updates. Every 0x23 value is at most eight bytes and targets one exact `(node_id,page_id,slot_id)`. There is no chunk index or reassembly: never split one long value across repeated patches to the same slot. Use dictionary tokens or separate independently renderable slots instead.

The RFC is the sole normative authority. `vectors.json` captures RFC-derived conformance cases; Python is the executable reference implementation used to validate those cases; JavaScript and firmware are downstream implementations.
