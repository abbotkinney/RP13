# LWeb Physical Transport Architecture

**Status:** integration/design document; non-normative.
**Canonical wire authority:** `RFC0001-DRAFT.md`.
**Purpose:** describe how RP13/LWeb frames move across browser, audio, fax/PSTN, serial, BLE, UDP, and radio transports without creating competing wire protocols.

## 1. The engine is layered

RP13/LWeb is one engine with separate contracts:

1. **RP13 wire contract** — the canonical 13-octet frame, opcodes, field layouts, and byte order in `RFC0001-DRAFT.md`.
2. **RP13 state and admission** — `rp13_codec.py`, `rp13_state_engine.py`, and `rp13_engine.py`. Frames are decoded and admitted before state changes.
3. **LWeb resource layer** — `lweb_resource_engine.py` resolves local-first `lweb://` resources and manifests.
4. **Topology and route projection** — `lweb_map_runtime.py` and `lweb/map/` project RP13 state and external observations into a shared graph.
5. **Transport adapters** — move unchanged RP13 frames or bounded LWeb application messages over a specific link.
6. **Applications and clients** — Canoe, Oscar, map views, and other clients consume the engine; they do not redefine the RP13 wire contract.

A transport adapter MUST NOT silently change the 13-byte RP13 frame or imply that transport reachability authenticates a node.

## 2. Existing transport and signal work

| Area | Existing artifact | Current boundary |
|---|---|---|
| Canonical RP13 | `RFC0001-DRAFT.md`, `rp13_codec.py` | Normative v1 frame is exactly 13 bytes. |
| Audio packet modem | `audio_fsk_transport.py` | Experimental BFSK; one RP13 frame per burst; 48 kHz PCM; 1,200 baud; 1,200 Hz mark and 2,200 Hz space; 8-byte 0x55 preamble; 0xD391 sync; CRC-16/CCITT-FALSE. Decoder assumes known symbol timing and burst alignment; it does not yet provide robust acoustic clock recovery. |
| Audio bridge | `audio_fsk_bridge.py`, `generate_wav_fixtures.py` | WAV/UDP fixture and bridge path; not proof of live acoustic interoperability. |
| Continuous WEFAX | `wefax_modem.py`, `satellite_wefax_adapter.py`, `terrestrial_wefax_adapter.py` | Separate continuous image waveform decoding; not the packet BFSK modem. |
| Fax-to-resource | `stateless_fax_bridge.py` | Reconstructs an 80x60, 600-byte image from HELLO plus 60 FAX_DELTA rows and publishes a complete resource snapshot. |
| PSTN/T.30 ingress | `lweb_pstn_bridge.py`, `docs/LWEB-PSTN-BRIDGE-V1-AUDIT.md` | Host-side adapter for already-decoded frames. It does not implement a modem, T.30 state machine, ring-voltage hardware, SIP trunk, or provider integration. |
| BLE app messages | `docs/LWEB-APP-MESSAGE-PHY-V1.md` and Android node service | Separate bounded app-message characteristic and fragment envelope; this is not the generic browser transport. |
| LoRa / SX1262 | `rp13_lora_bridge.ino`, `src/rp13_lora_link.cpp`, `esp32_portal.ino` | Hardware starter/reference code. Repository documentation explicitly says hardware and regional RF behavior still require validation. |
| Serial / UDP / WebSocket | RFC transport section, `serial_hello_world.py`, bridges | Existing transport examples; each must preserve RP13 frame bytes and provide its own framing/integrity as required. |

The audio BFSK values above are the repository's existing experimental profile, not a finalized universal LWeb modem standard and not a promise that an arbitrary fax machine will pass it transparently.

## 3. MNP boundary: semantic map adapter and federation daemon

There are at least two distinct MNP-related artifacts; do not collapse them:

### 3.1 MNP semantic topology adapter in RP13

The RP13 repository contains the `lweb.mnp/1` semantic import adapter:

- JavaScript: `lweb/map/adapters/mnp.js`.
- Contract: `lweb/map/MNP-ADAPTER.md`.
- Python integration: `LWebMapRuntime.import_mnp()`.

It imports namespaced nodes, links, and observations into the shared topology. Imported claims remain `mnp-reported`, discovery-only, and `authorization: not-authorized`. It is not a tunnel implementation.

### 3.2 MNP + RP-13 federation daemon found in Box

A separate Box folder, `MNP_RP13_Federation_v1.2`, contains `mnp_federation_daemon_v1_3_1.py` (header identifies it as MNP + RP-13 Federation Daemon v1.3.1), plus three local HTTP/WebSocket acoustic bridge variants. This is a materially richer federation implementation than the RP13 semantic importer.

Verified from the daemon source:

- A federation router accepts RP-13-style frames with a 14-byte header, CRC-16, bounded frame size, message types, interface IDs, and destination checks.
- Interface IDs are declared for `WIREGUARD_UDP` (0x01), `AFSK_BT_AUDIO` (0x02), `RAW_LORA_915` (0x03), `RETICULUM_RNS` (0x04), `MESHCORE_REPEATER` (0x05), `TESLA_LOCAL_BLE` (0x06), `MESHTASTIC_SERIAL` (0x07), and `APRS_AX25_KISS` (0x08).
- Message type 0x03 is an authenticated INTENT request. It is checked with HMAC using a shared network secret, validates the requested interface and byte/credit bounds, rejects repeated nonces and duplicate active leases, and grants a bounded lease.
- Message type 0x05 is EXECUTE. It checks the lease/session tag, target interface, HMAC, monotonic sequence, expiry, and byte quota before dispatching.
- Leases expire after 120 seconds; active leases and the peer credit ledger are bounded.
- Reticulum (RNS) integration can announce a bridge destination and receive/send packets. A Reticulum PipeInterface mode is also present.
- MeshCore serial output can be configured.
- The local acoustic bridge binds to loopback and validates bounded RP-13 envelopes before passing them to the federation router.

### 3.3 Important implementation boundary: declared WireGuard interface is not yet proof of a WireGuard tunnel

The daemon declares `WIREGUARD_UDP` as an interface ID, but the inspected `_dispatch_to_ecosystem()` implementation has concrete branches for Reticulum and MeshCore. Other interface IDs fall through to a log saying no adapter is configured and the bytes were not transmitted. In the inspected file there is no WireGuard device configuration, UDP socket peer engine, STUN/ICE candidate exchange, NAT hole-punch scheduler, relay fallback, or dynamic group rendezvous implementation.

The daemon's own security note also says v1.3 uses a shared network secret for INTENT authentication; this proves shared-secret group membership, not per-node cryptographic identity. A holder of that shared secret can claim another `src_id`. The default placeholder secret is refused unless an explicit bench-test override is supplied.

**Interpretation:** the Box source verifies an MNP/RP13 federation and interface-dispatch framework, with lease-based activation and multiple transport slots. It does not, by itself, verify the full smart-WireGuard/NAT-punching/group-discovery behavior remembered by the project owner. That may exist in another MNP 1.1 source or branch not present in this Box folder or RP13 main snapshot.

### 3.4 Integration rule

Treat MNP federation as a candidate network-control / federation layer beneath RP13 applications. Keep the RP13 semantic map importer separate: it can project verified federation observations into LWeb topology, but must not convert an INTENT, imported claim, or lease into authenticated peer identity unless the MNP trust model supports that conclusion.

Before wiring MNP into LWeb, obtain and audit the actual MNP 1.1 networking implementation and map its peer-group discovery, activation triggers, NAT traversal, encrypted tunnel, key identity, relay behavior, and route lifecycle to these interfaces. Do not build a competing LWeb NAT traversal stack if MNP already supplies it.

## 4. WebRTC position

WebRTC is a planned transport adapter, not an implemented RP13 transport in this repository snapshot.

The intended adapter should:
- Use a signaling service only to exchange session descriptions, ICE candidates, and temporary peer presence.
- Use WebRTC DataChannels to carry unchanged 13-byte RP13 frames or a separately versioned bounded LWeb application-message envelope.
- Use WebRTC media tracks for live audio; do not convert live voice into forced file downloads.
- Keep microphone permission optional; data-only browser nodes must work without it.
- Identify the transport as `webrtc`, not BLE or RF.
- Use STUN/TURN configuration for connectivity; TURN relay may be required on restrictive networks.
- Pass received frames through the same RP13 codec, state engine, and admission pipeline.
- Never treat a browser node ID, room code, SDP exchange, or five-bit reachability handshake as cryptographic identity or authorization.

No claim of browser-to-browser connectivity is made until signaling, peer discovery, DataChannel exchange, reconnection, and tests are implemented.

## 5. Proposed transport interface

The common adapter boundary should be transport-neutral and small:

- `start(config, callbacks)` — initialize the adapter.
- `sendFrame(frame13, peer)` — transmit exactly one validated RP13 frame.
- `sendMessage(message, peer)` — optional bounded LWeb app-message path where supported.
- `close(peer?)` — close one peer or the adapter.
- `getStatus()` — report transport, peer, link state, MTU/limits, and measured diagnostics.

The adapter reports delivery/transport facts separately from RP13 admission and application effects. A successful socket write, GATT write response, DataChannel send call, or modem handoff is not proof that the remote application applied the frame.

## 6. Physical-layer profile work

The first acoustic profile to improve should be the existing BFSK implementation, not a second competing waveform.

### Current experimental baseline

- Sample rate: 48,000 samples/second.
- Symbol rate: 1,200 symbols/second.
- Binary FSK tones: 1,200 Hz and 2,200 Hz.
- Framing: 8-byte alternating preamble, 16-bit sync, 13-byte RP13 frame, 16-bit CRC.
- Nominal symbol period: 40 samples at 48 kHz.

### Work required before calling it an interoperable modem

1. Add burst detection and timing recovery; do not require callers to pre-align the exact burst start.
2. Add carrier/frequency offset tolerance and robust tone-energy discrimination.
3. Define ramping/windowing and amplitude limits to reduce clicks and clipping.
4. Define optional interleaving, forward-error correction, and bounded retransmission at the transport layer without changing RP13 frame bytes.
5. Test through speaker-to-microphone, line-level audio, telephone-band filtering, codecs, echo cancellation, and noisy recordings.
6. Publish reproducible WAV fixtures, spectrograms, BER/PER measurements, and decoder diagnostics.
7. Define a separate T.30 fax/modem integration profile only after testing actual compatible modem hardware and call-control behavior.

A telephone/fax connection is not automatically an arbitrary audio tunnel. The selected modem waveform must fit the real channel, call negotiation, codec/filtering path, and equipment capabilities. PSTN access also requires a suitable modem/line interface or provider gateway.

### Diagnostics to expose

For each received burst, record: profile ID, detected mark/space frequencies, estimated symbol rate, burst duration, preamble/sync confidence, signal/noise estimate, CRC result, decoded frame count, and transport error counters. Do not report RF carrier measurements from a browser microphone; RF measurements require an RF receiver/SDR or radio hardware.

## 7. Trust and safety invariants

- RP13 v1 is plaintext and unauthenticated; CRC is error detection, not authentication.
- A five-bit sigil exchange records a reachability/relationship observation only; it does not grant authorization.
- MNP imports are untrusted semantic observations unless independently verified.
- Transport peer identity must come from a trusted transport/gateway integration and a separately specified authentication mechanism.
- Physical RF operation requires hardware validation and region-specific regulatory review. Example frequencies in other documents are not blanket operating permissions.
- External messages must pass the existing RP13 admission and Resource Engine policy; transports must not bypass them.

## 8. Implementation sequence

1. **Document and baseline:** preserve the canonical RFC and existing audio-FSK profile; add shared transport terminology and a capability/status model.
2. **Acoustic modem hardening:** implement burst acquisition/timing recovery and test recorded audio/telephone-band conditions against deterministic fixtures.
3. **WebRTC adapter:** implement signaling, DataChannels, peer status, and browser-to-browser tests; carry existing RP13 frames unchanged.
4. **Fax/PSTN integration:** connect a real modem/T.30 driver to the existing host ingress adapter and test the full call/receive path.
5. **MNP transport (only if needed):** define authenticated bundle delivery and lifecycle semantics separately; keep the current semantic importer as the shared topology boundary.
6. **Hardware certification/field tests:** validate BLE, serial, LoRa, and modem adapters on their actual hardware and regional configurations.

## 9. Canonical references

- `RFC0001-DRAFT.md` — sole normative RP13 v1 wire contract.
- `ENGINE.md` — canonical unified-engine component boundaries and verification limits.
- `ARCHITECTURE.md` — three-tier RP13 architecture and admission model.
- `docs/LWEB-APP-MESSAGE-PHY-V1.md` — BLE application-message envelope and five-bit reachability handshake.
- `docs/LWEB-PSTN-BRIDGE-V1-AUDIT.md` — PSTN adapter implementation boundary.
- `lweb/map/MNP-ADAPTER.md` — MNP semantic import contract.
- `STATELESS_FAX_BRIDGE.md` — fax image to RP13/LWeb resource path.
