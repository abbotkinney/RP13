# LWeb Android Node — private resource + RP13 map milestone

The Android app embeds the repository's Resource Engine, persistent Resource
Library, canonical RP13 engine, and LWeb Map Runtime using Chaquopy 16.1.0
(Python 3.11). It requires no Termux or Android Studio. The host binds read-only
APIs to the phone's Tailscale IPv4 address (100.64.0.0/10) and also opens a
loopback listener on the same port for local native transport ingress.

## Build and install

GitHub Actions builds the APK in \`.github/workflows/android.yml\`. Download the
APK artifact from a successful workflow run and install the same APK on both
phones. Keep Tailscale connected.

## First connection

1. Open LWeb Node and note the displayed Tailscale IP.
2. Tap **Start LWeb Host on This Phone**.
3. From Canoe on the other phone, open \`http://TAILSCALE-IP:8765/map\`.
4. The map refreshes every three seconds and shows only nodes admitted by the
   canonical RP13 engine. Nodes with accepted GPS keyframes are plotted; nodes
   without GPS remain in the details list.

## API v1

- \`GET /v1/health\`: node status, Resource Library stats, RP13 engine/map status.
- \`GET /v1/catalog\`: local resource manifest summaries.
- \`GET /v1/resource?name=lweb%3A%2F%2Fvenice%2Fpath%2Fname\`: locally resolved body.
- \`GET /v1/map\`: current LWeb Map Runtime snapshot.
- \`GET /map\`: self-contained local map UI (no external tile or CDN dependency).
- \`POST http://127.0.0.1:8765/v1/rp13/frame\`: exactly one 13-byte canonical RP13
  frame, accepted only from loopback. This is the ingress point for a native
  BLE/UDP/serial transport adapter running on the same phone.
- Tailnet POSTs and all PUT/DELETE requests are rejected.

The map is a projection of admitted RP13 engine state, not an authority or
transport. \`X-LWeb-Transport-Peer\` is attribution only, not authentication.
The current Android app still does not include the native BLE adapter; the
loopback ingress is the interface it will use.

## Trust boundary

This is a private-network development build, not a production security release.
The prototype registers the \`venice\` namespace as unsigned test content.
Tailscale encrypts transport and limits reachability to the tailnet, but the app
does not independently authenticate tailnet peers or verify production
publishers. Do not store sensitive resources in this prototype.

MNP remains a separate protocol and is not parsed by the canonical RP13 engine.
The 13-byte RP13 wire format is unchanged. Physical BLE, Wi-Fi Aware, LoRa, and
multi-hop relay are not claimed by this milestone.
