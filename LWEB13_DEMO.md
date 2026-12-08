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
