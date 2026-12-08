# LWeb13 local reverse-pointer demo

Requirements: Python 3.10+ and `websockets`.

```sh
python -m pip install websockets
python lweb13_bus.py
```

Then open `lweb13.html` in two browser tabs. The page connects to `ws://127.0.0.1:8765`. Both tabs use the same hard-coded local symbol table.

Click a control in one tab. It sends a 13-byte binary reverse-pointer frame to the local bridge. The bridge validates the pointer/state and relays the same frame to the other tab. The browser resolves the pointer locally and updates the cached UI. No text or markup is sent over the protocol.

For UDP testing, send a single 13-byte datagram to `127.0.0.1:9150`; valid frames are fanned out to the browser clients. This is a local development prototype, not a hardened network service.


The bridge also emits periodic binary state pointers for `NETWORK_STATUS`, `NODE_COUNT`, and `SURF_CONDITIONS`. These are enum/value updates resolved through the local symbol table; they are not text messages.
