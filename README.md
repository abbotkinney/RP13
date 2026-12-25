# RP-13 / LWeb13 — Reverse-Pointer Mesh

**Wire format:** RP-13 v1 frames use byte 0 = version[7:6] | opcode[5:0], exactly 13 bytes, big-endian. The implementation and conformance vectors in this repository define the current behavior.

RP-13 is not a chat or text-message protocol. Nodes exchange compact reverse pointers, state identifiers, and binary deltas. Receivers resolve them against matching local tables and cached UI. Node IDs are 16-bit fields in discovery/keyframe payloads; they are not encoded in the header.

## Quick start

```sh
python3 gen_anchors.py
python3 test_conformance.py
python3 -m unittest discover -s tests -v
python3 -m pip install websockets
python3 live_bridge.py --simulate --node 1
```

Open `index.html` for the RP-13 spatial/scanline viewer or `lora_web.html` for the LWeb13 cached-template browser. The local bridge exposes WebSocket port 8765 and UDP broadcast port 9150. A browser uses WebSocket; browsers do not directly open arbitrary UDP sockets.

## Canonical files

- `PROJECT_PHILOSOPHY.md` — non-normative project principles and adoption guide.
- `docs/LWEB-PHYSICAL-TRANSPORT-ARCHITECTURE.md` — cross-transport architecture and current implementation boundaries for audio modem, fax/PSTN, BLE, LoRa, WebRTC, and MNP.
- `rp13.h` — C/C++ packed byte-array layouts and opcode constants.
- `rp13_codec.py` — canonical Python codec and anchor CRC helper.
- `rp13_rpj.py`, `rp13_rpj_server.py` — RPJ JSON envelope validation and HTTP gateway over the existing StateEngine.
- `rlink/` — vendored R-LINK link subsystem, deterministic Rust policy core, gateway modules, Reticulum adapter, collector API, transport tables, and conformance tests. Reticulum is the first selected Phase 2 carrier; no physical-link success is claimed.
- `mnp/` — vendored MNP overlay wire-v3 UDP transport and optional WireGuard direct NAT-punch link. MNPO v3 is opaque-frame transport, not the MNP semantic registry; both daemons are off by default. WireGuard requires a dedicated uplink NIC.
- `docs/RPJ-RP13-INTEGRATION.md` — RPJ security profile, run instructions, and compatibility boundaries.
- `deploy/README.md` and `deploy/*.service` — Linux systemd units, secret/config provisioning, listener boundaries, and daemon operations.
- `rp13_receiver.py` — receiver-side anchor, framebuffer, template, peer, and `(node_id, page_id)` directory resolver.
- `RECEIVER_RUNTIME.md` — receiver state model, safety rules, and API.
- `vectors.json` — golden byte vectors.
- `test_conformance.py` — golden-vector validator and deterministic Postel-style fuzz test.
- `tests/test_receiver_state.py` — receiver directory, lease, anchor, FAX, and template lookup tests.
- `gen_anchors.py` — emits shared tables, anchors.bin, and CRC-32 hash metadata.
- `live_bridge.py` — HELLO, TABLE_PTR and FAX_DELTA generator/bridge.
- `audio_fsk_transport.py`, `audio_fsk_bridge.py`, `generate_wav_fixtures.py` — CRC-checked 48 kHz audio-FSK framing, WAV-to-UDP ingress, and reproducible self-hydrating FAX fixtures.
- `lweb/scene96.py`, `lweb/scene96.js`, `lweb/scene96_resource.py` — deterministic 96-frame CPU/browser rendering and local Resource Engine manifests; `lweb/scene96-demo.html` is the browser demo.
- `index.html` — RP-13 viewer; `lora_web.html` / `lweb13.html` — LWeb13 UI.
- `rp13_lora_bridge.ino` — SX1262 serial/radio relay starter.
- `esp32_portal.ino` — ESP32 AP/captive-portal + WebSocket/UDP + host-attributed LWeb directory and queued CAD/TX starter.

## Interoperability rules

Use identical canonical anchor bytes/order. HELLO advertises CRC-32/IEEE over anchors.bin. Reject TABLE_PTR from peers with a mismatched hash. A CRC detects accidental mismatch; it is not a security feature. v1 is plaintext and unauthenticated. Do not send secrets or sensitive coordinates. Identity, security, transport, and regional RF caveats are documented in the relevant subsystem guides.

The LoRa sketch is a hardware starter, not a verified RF deployment. Check board pinout, antenna, channel plan, transmit power, airtime, and regional rules before transmitting.

## ESP32 portal bring-up

The portal sketch targets the Heltec WiFi LoRa 32 V3 pin mapping shown in the source. Install Arduino-ESP32, RadioLib, ESPAsyncWebServer, AsyncTCP, and the ESP32 DNSServer/WiFiUDP libraries. Select the exact board and verify its pinout, SX1262 TCXO/RF-switch configuration, antenna, regional operating limits, and the installed library versions before powering the transmitter. The sketch is an integration skeleton and has not yet been compiled or hardware-tested. Its PHY constants are experimental examples, not a regulatory profile.


## Multi-board ESP32 portal builds

The root-level `esp32_portal.ino` is compiled by PlatformIO through `src/portal.cpp`.
Two environments are configured:

- `heltec_v3`: Heltec WiFi LoRa 32 V3, SX1262 SPI on GPIO 9/11/10 with NSS 8, DIO1 14, reset 12, and BUSY 13. The integrated RF switch is configured through SX1262 DIO2.
- `xiao_esp32s3_b2b`: Seeed XIAO ESP32-S3 with the Wio-SX1262 B2B module. SPI uses SCK 7, MISO 8, MOSI 9, NSS 41; DIO1 39, reset 42, BUSY 40; RF_SW GPIO 38 is configured HIGH for RX and LOW for TX.

Build locally with PlatformIO:

```sh
pio run -e heltec_v3
pio run -e xiao_esp32s3_b2b
```

GitHub Actions runs `test_conformance.py` and compiles both environments on pushes to `main` / `lweb13-v1-open-join` and on pull requests. A successful compile is not a substitute for testing the exact board revision, antenna path, RF switch, and regional RF configuration on hardware.


## Serial hello-world transport demo

This demonstration keeps RP-13 frames at exactly 13 bytes and wraps each frame in SLIP delimiters for byte-stream framing. It opens a local page and changes one registered slot to READY.

Install the optional serial dependency:

```sh
python -m pip install pyserial
```

Connect two serial adapters (TX to RX, RX to TX, and GND to GND), then run a receiver on one end and a sender on the other:

```sh
python serial_hello_world.py receive --port /dev/ttyUSB0
python serial_hello_world.py send --port /dev/ttyUSB1
```

On Windows, use the corresponding COM port. The script is a reference demo, not a production serial driver. It has no authentication, encryption, retransmission, or end-to-end integrity beyond the serial link. Run the offline tests with:

```sh
python -m unittest discover -s tests -p 'test_serial_hello_world.py' -v
```


## LWeb 96-frame scenes and audio transport

See [SCENE96.md](SCENE96.md) for the deterministic local 96-frame renderer, FAX-capability self-hydration, and the validated WAV-to-UDP audio bridge. The renderer creates animation locally; it does not add RP13 opcodes or transmit 96 full images.

## RP-13 three-tier architecture and Game Profile

The architecture and Game Mode artifacts are application-layer references; use the codec, headers, and conformance vectors as the implementation references for the current wire behavior.

- `ARCHITECTURE.md` — Ether-13 frame tier, Local Expansion Model, and Gateway + 3-Gate Admission.
- `GAME_PROFILE.md` — versioned game/geocache manifest contract, unknown-atom behavior, and atomic state bundles.
- `game_profile_v1.json` — two-player location game with a geocache overlay.
- `game_state_engine.py` — deterministic integer fixed-step simulation, authoritative corrections, and atomic local bundles.
- `tests/test_game_profile.py` — profile compatibility, unknown optional/required atoms, atomicity, cache events, and prediction bounds.
- `game_benchmark.py` — software loopback throughput harness; it explicitly does not claim serial, UDP, audio-FSK, or LoRa measurements.

Run the Game Profile tests and software-only benchmark:

```sh
python -m unittest discover -s tests -p 'test_game_profile.py' -v
python game_benchmark.py --events 10000
```

The game engine is an application layer and does not parse frames or bypass the RP-13 receiver. Only already-admitted state may be handed to it. The benchmark's loopback result is not a physical transport or radio result.


### Two-player + geocache protocol demonstration

The protocol-level Game Mode demo uses the existing `WEB_OPEN`, `WEB_ACTION`, and `WEB_PATCH_EX` frames. Each frame is exactly 13 bytes and independently passes a simulated transport Identity Gate followed by the existing receiver's prerequisite and lease checks. The demo then applies the decoded atom to the local game state.

```sh
python game_protocol_demo.py
python -m unittest discover -s tests -p 'test_game_protocol_demo.py' -v
```

This is an in-process frame exchange, not a physical transport test. Its transport identity assertions are simulated; production adapters must supply trusted peer/role evidence from the actual transport or gateway. The demo does not add opcodes, sequence numbers, fragmentation, or reassembly.


## LoraBell acoustic and audio adapter

`lorabell.py` adds the LoraBell host CLI for the local 2600+1850 Hz supervisory wake pattern, a voice-plus-RP13 audio-FSK telemetry demonstration, and offline frame/80x60 diagnostic preview. It reuses `rp13_codec.py` and `audio_fsk_transport.py`; it does not change the RP13 13-byte wire format or implement the RP13E protected profile. See [LORABELL.md](LORABELL.md) for the transport profile, usage, limitations, safety boundary and tests. The current decoder handles intentionally separated WAV bursts; live microphone acquisition and physical acoustic/RF validation are not yet implemented.


### Transactional fax-to-resource bridge

`stateless_fax_bridge.py` converts a WEFAX grayscale image into the canonical 80×60 / 600-byte RP13 framebuffer, emits the existing 13-byte `HELLO` + `FAX_DELTA` frames, and publishes only after isolated reconstruction verifies all 60 rows and the final image digest. It uses the existing audio-FSK transport through a frame callback; it adds no RP13 opcode or packet codec. The receiver stages in a temporary engine so incomplete transfers cannot mutate live peer state. See [STATELESS_FAX_BRIDGE.md](STATELESS_FAX_BRIDGE.md) for the contract and limits.


LoraBell also includes a separate continuous HF WEFAX image receiver (`wefax_modem.py`) with `lorabell.py wefax-decode`; it is distinct from RP13 audio-FSK packet transport. See [LORABELL.md](LORABELL.md) for its initial profile and explicit validation limits.


### Satellite reception

A receive-only continuous WEFAX-to-LWeb adapter is available in `satellite_wefax_adapter.py`. It consumes precomputed LEO pass windows, applies first-order Doppler correction as an RF tuning target, requires a complete WEFAX capture by default, and publishes the decoded PGM through the LWeb Resource Engine. It does not transmit, predict SGP4 passes, power-control an SDR, or decode GOES HRIT/EMWIN. See [SATELLITE_WEFAX.md](SATELLITE_WEFAX.md).

A receive-only terrestrial HF WEFAX adapter is available in `terrestrial_wefax_adapter.py`. It accepts an already captured WAV, validates phasing and (by default) the stop-tone sequence, decodes with the same `wefax_modem.py`, and publishes a versioned PGM resource through the LWeb Resource Engine. It has no satellite-pass assumptions, SDR control, network capture, or transmit path. See [TERRESTRIAL_WEFAX.md](TERRESTRIAL_WEFAX.md), [WEFAX_CAPTURE_RUNBOOK.md](WEFAX_CAPTURE_RUNBOOK.md), and `tests/test_terrestrial_wefax_adapter.py`.


## Chirp Data Frame (CDF) v1 — independent stateless packet transport

CDF v1 is a separate one-way-capable binary packet envelope for transporting opaque data over packet transports. It is not an RP13 opcode, does not alter RP13's fixed 13-byte frame, and does not require HELLO, discovery, a session, or an acknowledgement. Its sender/receiver and bounded fragment reassembler are in `chirp_data_runtime.py`; packet encoding is in `chirp_data_codec.py`; UDP and USB CDC/UART adapters are in `chirp_data_udp.py` and `chirp_data_serial.py`. The SX1262 serial bridge is `chirp_data_sx1262_bridge.ino`, with board pins and PHY profile supplied explicitly rather than guessed.

CDF can carry complete files or resource objects; an LWeb adapter can bind a successfully reassembled object to a versioned LWeb resource. Keep CDF transport framing separate from RP13 state/pointer semantics.

See `CHIRP-ALPHABET.md`, `CHIRP-DATA-FRAME.md`, and `CHIRP-SX1262-BRIDGE.md`. Tests are in `tests/test_chirp_data_*.py`.

## Phone-friendly local access

The free local HTTPS/WSS deployment is documented in `docs/PHONE-LOCAL-HTTPS.md` and `deploy/Caddyfile`. The browser can connect through a same-origin secure WebSocket without a hosted relay service. This is a LAN deployment path, not public hosting.


### Stateless CDF-to-resource binding

`chirp_data_resource_bridge.py` binds a fully reassembled CDF `KIND_OBJECT` to a versioned LWeb resource. It keeps CDF fragmentation/reassembly separate from RP13 state admission, rejects anonymous sources and wrong destinations, and publishes nothing until the complete object is present. Its receipt records the CDF source ID and sequence, while the resource engine supplies the content hash and monotonic revision. The CDF source ID is provenance metadata, not authenticated identity; the receipt explicitly says `transport-unverified`. The receiver's assembler is bounded and expiring.

Run its tests with the full Python suite: `python -m unittest discover -s tests -v`.

## LWeb Resource Library

The persistent [LWeb Resource Library](LWEB-RESOURCE-LIBRARY.md) adds a local SQLite manifest catalog and SHA-256 content-addressed object store behind the existing Resource Engine. It is optional and uses only the Python standard library. The Resource Engine remains responsible for namespace policy, publisher verification, schemas, revisions and resolution; transports such as Reticulum and CDF move complete resources but do not become storage authorities. Without a library, the existing in-memory behavior is unchanged.

## R-LINK compatibility boundary

`RLINK-COMPATIBILITY-BOUNDARY.md` records the protocol boundary: RP13 remains the unchanged 13-byte legacy frame; R-LINK may normalize and carry it but must not reinterpret or silently expand it; RP13E is the protected security profile within UnifiedRP13Engine; the 13-byte RP13 core remains unchanged. Carrying raw RP13 through R-LINK does not make the frame authenticated.


The West LA map directory also includes the public APRS-IS listing for KF6YQV-10, a 433.775 MHz LoRa APRS iGate near Chatsworth. Its last published position is 2026-10-24 and last directly-heard record is 2026-06-09 (per APRS-IS station page); it is explicitly marked stale and is not represented as a live or authorized LWeb peer. See `lweb/map/radio-directory.js`.


The map's LA amateur-radio directory includes ARRL-listed Westside Amateur Radio Club (WA6RC), Los Angeles Amateur Radio Club (W6PCH), and W6TRW, plus the veteran-centered Long Beach VA club VALBARC (AC6VA). Published membership counts are tagged with their report dates or marked approximate; they are not live member counts. These are community discovery records, not active LWeb nodes or authorization.


The SX1262 CDF sketch is receive-only by default. Host-to-radio transmission is fail-closed at compile time until a compliant on-air callsign identification scheduler and board-specific RF profile are implemented and reviewed. No RF transmission is enabled by this consolidation.


### APRS-IS receive-to-resource bridge

`aprs_is_resource_adapter.py` accepts bounded APRS-IS TNC2 lines, validates uncompressed `!` / `=` position reports, and publishes each station's latest position as a canonical `application/json` LWeb resource. It preserves the original packet, path, symbol and feed receive time; resources receive monotonic revisions and a 24-hour default expiry. It does not open a network socket, transmit RF, decode Mic-E/compressed positions, or treat a callsign as authenticated identity. See `APRS-IS-LWEB.md`.

The map's `lweb/map/adapters/aprs.js` converts that resource document into a declared discovery node through `LWebMapEngine.importAPRSResource()`. The map host exposes the same import as `window.__LWEB_TOPOLOGY__.importAPRSResource(document)`. APRS feed nodes remain unverified and unauthorized; this is a data-import path, not an RF relay.


A saved APRS-IS TNC2 capture can be exported as a portable, canonical JSON bundle with `python aprs_is_export.py --input capture.txt --output aprs-resources.json`. This is a file-ingest workflow; it does not establish a live APRS-IS connection or transmit RF. See `APRS-IS-EXPORT.md`.


The optional live feed client `aprs_is_client.py` connects to APRS-IS over TCP using the documented `pass -1` read-only login and a West LA 50 km range filter. It sends only the login line and exposes no packet-transmit method. Feed lines can be passed to `APRSISResourceAdapter`, then imported into the map with `LWebMapEngine.importAPRSResource(document)`. See `APRS-IS-LIVE.md`.


For a live, read-only five-minute APRS-IS capture, run `python aprs_is_live_capture.py --callsign W6ABC --output aprs-live.json --duration 300` (replace the example with the operator's assigned callsign). The file is atomically refreshed with the latest station resources. See `APRS-IS-LIVE-CAPTURE.md`.


## Optional Reticulum transport

`lweb_reticulum_adapter.py` connects the existing LWeb Resource Engine to Reticulum's encrypted links and reliable Resource transfer API. It uses compact binary MessagePack metadata, verifies the received content hash, and publishes through the existing LWeb namespace policy. Reticulum is optional; RP13's 13-byte wire format, Unified RP13 Engine, Resource Engine, topology model, CDF, and existing transport adapters remain unchanged. See [LWEB-RETICULUM.md](LWEB-RETICULUM.md) for trust boundaries, setup, license notes, and current limitations. Tests: `tests/test_lweb_reticulum_adapter.py`.


## Optional LXMF message carrier

`lweb_lxmf_adapter.py` carries signed RPJ envelopes through the LXMF message router. It keeps RP-13 frames unchanged, checks LXMF message signatures and a pinned LXMF-destination-to-RP13-node binding, then validates the RPJ HMAC before applying frames to the existing StateEngine. This is separate from `lweb_reticulum_adapter.py`, which transfers LWeb resources over Reticulum Links/Resources. See [LWEB-RPJ-LXMF-CARRIER.md](docs/LWEB-RPJ-LXMF-CARRIER.md). Tests use mocked LXMF APIs; live RNS/RNode/propagation testing remains outstanding.


The cross-layer status of node identity, discovery, membership, sigils, RP-13/RPJ, transport convergence, Reticulum resources, LXMF delivery, and remaining integration work is tracked in [LWEB-MESH-LAYER-MATRIX.md](docs/LWEB-MESH-LAYER-MATRIX.md).


## Browser sessions and mesh rendezvous

The host-issued one-use join flow, scoped RPJ sessions, server-side frame signing bridge, and WebSocket peer rendezvous are documented in [LWEB-BROWSER-SESSION-ISSUER.md](docs/LWEB-BROWSER-SESSION-ISSUER.md). The MNP/Sentinel/Crawlway and upgraded sigil integration gate is documented in [LWEB-MNP-SENTINEL-CRAWLWAY-INTEGRATION-GATE.md](docs/LWEB-MNP-SENTINEL-CRAWLWAY-INTEGRATION-GATE.md).


Live two-host Reticulum/LXMF interoperability and physical radio acceptance steps are tracked in [LWEB-LIVE-CARRIER-AND-PHYSICAL-TEST-PLAN.md](docs/LWEB-LIVE-CARRIER-AND-PHYSICAL-TEST-PLAN.md). These tests require two real hosts and radio hardware; mock CI is not a substitute.
