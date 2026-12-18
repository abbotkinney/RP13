# LWeb Android Node — private resource + RP13 map + BLE one-hop milestone

The Android app embeds the repository's Resource Engine, persistent Resource
Library, canonical RP13 engine, and LWeb Map Runtime using Chaquopy 16.1.0
(Python 3.11). The host binds read-only APIs to the phone's Tailscale IPv4
address (100.64.0.0/10) and also opens a loopback listener on the same port for
local native transport ingress.

## Build and install

GitHub Actions builds the APK in \`.github/workflows/android.yml\`. Download the
APK artifact from a successful workflow run and install the same APK on both
phones. Keep Tailscale connected.

## First connection

1. Open LWeb Node on both phones and grant the requested Bluetooth permissions.
2. Tap **Start LWeb Node + BLE** on both phones.
3. Each phone advertises the LWeb-owned 128-bit BLE service UUID and scans for
   the other phone. On connection, each writes one canonical 13-byte RP13
   HELLO frame through the GATT characteristic. HELLO is refreshed every
   30 seconds so the peer lease remains active.
4. On either phone, tap **Copy Canoe map address** and open that URL in Canoe
   on the other phone.
5. The map refreshes every three seconds. It shows the local node and remote
   nodes admitted by the canonical RP13 engine. GPS keyframes are not sent by
   this first BLE slice, so nodes appear in a relative topology graph without a plotted
   geographic coordinate until a permitted GPS/keyframe source is added.

## BLE frame contract

- LWeb service UUID: \`7e1a9c6b-5d43-4f80-9b2c-13a7e4c8d501\`
- Frame characteristic UUID: \`7e1a9c6b-5d43-4f80-9b2c-13a7e4c8d502\`
- Application payload: exactly one canonical 13-byte RP13 v1 frame.
- The advertisement carries only the LWeb service UUID. The RP13 frame is
  written as binary GATT characteristic data.
- No Apple Find My or Google Find Hub company/service identifiers are used.
- This initial Android transport sends HELLO frames only. It does not yet
  implement arbitrary RP13 application frame publication, RP13E, BLE
  advertisement payload transport, or multi-hop relay.

## API v1

- \`GET /v1/health\`: node status, Resource Library stats, RP13 engine/map status.
- \`GET /v1/hello\`: local node ID and its canonical 13-byte RP13 HELLO frame in
  hex for the native BLE client.
- \`GET /v1/catalog\`: local resource manifest summaries.
- \`GET /v1/resource?name=lweb%3A%2F%2Fvenice%2Fpath%2Fname\`: locally resolved body.
- \`GET /v1/map\`: current LWeb Map Runtime snapshot.
- \`GET /map\`: self-contained local map UI (no external tile or CDN dependency).
- \`POST http://127.0.0.1:8765/v1/rp13/frame\`: exactly one 13-byte canonical RP13
  frame, accepted only from loopback. The native BLE GATT server uses this
  ingress point.
- Tailnet POSTs and all PUT/DELETE requests are rejected.

The map is a projection of admitted RP13 engine state, not an authority or
transport. The 16-bit node ID is a persistent local label, not cryptographic
identity. The optional \`X-LWeb-Transport-Peer\` value is attribution only, not
authentication. The map marks nodes as not authorized by default.

## Trust and platform boundaries

This is a private-network development build, not a production security release.
The prototype registers the \`venice\` namespace as unsigned test content.
Tailscale encrypts transport and limits reachability to the tailnet, but the app
does not independently authenticate tailnet peers or verify production
publishers. Do not store sensitive resources in this prototype.

On Android 10/11, BLE scanning may require Location permission and the system
Location toggle; enabling it does not broadcast GPS coordinates. On Android 12+
the app requests the documented Bluetooth scan/advertise/connect permissions.
The app does not request or transmit GPS coordinates in this first BLE slice.

MNP remains a separate protocol and is not parsed by the canonical RP13 engine.
The canonical RP13 13-byte wire format is unchanged. This code has not been
verified on physical phones; CI can verify the software build, not real RF
behavior. BLE one-hop discovery and GATT transfer are not multi-hop relay.
