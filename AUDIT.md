# RP13 / LWeb implementation audit

**Scope:** canonical `main` branch, plus the separate `abbotkinney/rp13e` repository where RP13E work lives.
**Purpose:** one simple engine, with honest implementation and hardware boundaries.

## Canonical shape

```text
RF / LoRa / serial / UDP / audio-FSK / Reticulum / satellite capture
                         |
                  transport adapters
                         |
                UnifiedRP13Engine
             RP13 v1 frame + admission
             RP13E only when a real
             protected profile is installed
                         |
              admitted semantic events
                         |
                LWebResourceEngine
           names / manifests / content IDs
             local cache and persistence
                         |
                 LWebMapRuntime
            one host-owned topology snapshot
                         |
             topology graph + route logic
                    /          \
               machine API    map / Canoe
```

RP13 owns the 13-byte protocol and state admission. LWeb owns resource identity, resolution and storage. The topology graph projects admitted state and external observations; it is not another protocol engine. The map is a client of that graph, not its authority.

## Findings

### 1. Unified RP13 engine

**Implemented on main**
- `rp13_codec.py`: canonical 13-byte v1 codec; big-endian fields.
- `rp13_engine.py` + `rp13_state_engine.py`: one v1 state/admission runtime and strict profile dispatch.
- C and JavaScript reference paths and conformance vectors are present.

**Not implemented**
- RP13 v1 is plaintext and unauthenticated.
- RP13E is not a completed cryptographic runtime. Main exposes a fail-closed `ProtectedProfileAdapter` slot; it does not ship an RP13E envelope, key exchange, replay window, revocation, durable anti-downgrade or a verified authenticated receiver.
- The separate `abbotkinney/rp13e` main branch describes its R-LINK foundation as software-side transport/routing work and explicitly lists the full RP13E receiver, authentication/replay policy, cross-runtime conformance and ESP32 runtime as incomplete. Experimental crypto branches are not interchangeable profiles.

**Decision:** keep one facade and one state engine. Do not guess a profile from frame length, do not silently downgrade, and do not call RP13E integrated until the protected profile is specified, implemented and tested end-to-end.

### 2. LWeb Resource Engine

**Implemented**
- Canonical `lweb://authority/path` names, SHA-256 resource IDs and content IDs.
- Versioned manifests, namespace policy, schema checks, expiry/freshness, size limits, dependency bounds and explicit RP13 slot bindings.
- Optional SQLite manifest catalog and content-addressed object store.

**Previously disconnected in the live host**
- `lweb13_bus.py` constructed the Resource Engine without its persistent library. Host-published resources therefore lived only in process memory.
- Fixed on main: the canonical host now creates `LWebResourceLibrary` by default under `.lweb-resource-store`. Override with `--resource-store PATH`.

**Still not implemented**
- Peer and gateway resource fetch adapters. The resolver returns `OFFLINE` rather than pretending a peer/gateway fetch occurred.
- A production manifest signature/key verifier configured by the host. Unsigned mode is suitable only for isolated development.
- Replication, remote cache invalidation and resource synchronization between nodes.

### 3. Topology and map

**Implemented**
- `LWebMapRuntime` accepts semantic events from the RP13 engine and only records admitted/applied events.
- The browser map uses `topology-core.js` for both graph presentation and Dijkstra path selection.
- R-LINK, CMOM, APRS and third-party discovery adapters exist as explicit data-source boundaries.
- The host exposes a read-only topology snapshot WebSocket. The optional relay forwards validated snapshots to viewers.

**Audit defect fixed on main**
- Missing link timestamps were previously replaced with the current time in the map adapter. That made undated evidence look fresh and could allow it into route selection.
- Missing timestamps now remain unknown, receive zero confidence and are excluded from routes. Regression tests cover both the graph core and map adapter.

**Still not implemented**
- The Python host does not automatically poll live R-LINK/CMOM sources. Import adapters are not live source connections.
- External SoCal/APRS/mesh observations are discovery evidence, not LWeb membership, authenticated identity, relay permission or proof of an end-to-end route.
- A route in the graph is only as real as its timestamped, attributed link evidence. It does not itself create a radio path.

### 4. LoRa / RF

**Implemented**
- `rp13_lora_bridge.ino`: SX1262 RadioLib example for one RP13 v1 frame per LoRa packet.
- `live_bridge.py` and `lweb13_bus.py`: serial-to-host-bus ingress and semantic admission.
- CDF has a separate SX1262 serial bridge and bounded packet/reassembly code.

**Important limits**
- The simple RP13 SX1262 sketch is a raw-frame bridge, not a multi-hop mesh router. It has no cryptographic sender identity, acknowledgement/retry protocol or per-packet source attribution. TABLE_PTR and FAX_DELTA omit node IDs, so a transparent serial radio link is limited to a configured single peer unless a trustworthy source-aware transport is added.
- The CDF SX1262 sketch is deliberately receive-only; RF transmit is compile-time disabled. CDF is a separate packet envelope, not an RP13 opcode.
- The host bus and topology WebSocket are plaintext prototypes. Do not expose them publicly without an authenticated transport/proxy.
- No physical board, antenna, RF range, regulatory certification, multi-node LoRa, or over-the-air interoperability test is established by CI.

**Decision:** first prove a two-node, source-attributed, integrity-checked RF link; then add store-and-forward and multi-hop routing. Do not label a raw SX1262 packet bridge a complete LoRa mesh.

### 5. Fax and satellite

**Implemented**
- Continuous WEFAX decoder produces a grayscale image.
- The transactional fax bridge scales to an 80x60 / 600-byte image and sends one HELLO plus 60 FAX_DELTA rows. The receiver reconstructs in an isolated engine and publishes only a complete image resource.
- Audio-FSK is a separate packet transport that can carry RP13 frames.
- The satellite WEFAX adapter accepts a precomputed pass window and an already captured WAV, checks phasing/stop tone, decodes the image and publishes a PGM resource.

**Not implemented**
- The fax bridge is transport-neutral; it does not itself open an RF/audio device or schedule a radio transfer.
- The satellite adapter does not compute SGP4 passes, control SDR power, tune a physical receiver, or receive a satellite directly.
- GOES HRIT/EMWIN, LRIT, LRPT and other digital satellite formats need their own demodulation/deframing adapters.
- No webhook endpoint or webhook-to-satellite receiver pipeline exists in this repository. A webhook would only be an ingress trigger/delivery mechanism; it would not replace the RF receiver, pass predictor, decoder or resource publisher.
- No real satellite or HF WEFAX capture has been validated end-to-end.

### 6. GPU

C-GPU has a CPU reference implementation and optional browser WebGPU backend. CPU output remains authoritative. GPU acceleration is compute/presentation capability; it does not supply radio connectivity, protocol admission, identity, routing authority or missing hardware adapters. Browser/device WebGPU validation is separate from repository unit tests.

## Current verification

- The map timestamp regression tests are included in the RP13/LWeb13 conformance workflow.
- The host persistence change is included in both RP13/LWeb13 conformance and RP-13 Conformance & Firmware CI.
- CI verifies software behavior and firmware compilation targets only. It does not establish physical RF, satellite, acoustic, SDR, Android-device or production deployment behavior.

## Minimal completion order

1. Keep RP13 v1 + the LWeb Resource Engine as the single canonical runtime.
2. Finish the host integration: persistent resources, explicit namespace/publisher policy, real transport adapters and accurate topology freshness.
3. Make the LoRa link source-attributed and integrity-checked; prove two real nodes before claiming mesh operation.
4. Connect fax over that proven transport and verify complete-image delivery/retry.
5. Add satellite reception by format: first a real capture path for analog WEFAX, then a separate digital GOES/other satellite adapter if required. Add a webhook only where a concrete external service needs one.
6. Integrate RP13E only after one protected profile passes normative vectors, authentication, replay, revocation, anti-downgrade and cross-runtime tests.

**Branch rule:** all accepted work goes to `main`. `race/bluebox` remains the independent competing engine and is not modified or merged into this work.
