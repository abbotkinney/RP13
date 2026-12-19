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

## 3. MNP boundary: v1 semantic adapter versus MNP 1.1 networking

The RP13 repository snapshot inspected for this document contains the **MNP v1 semantic topology adapter**:

- Schema: `lweb.mnp/1`, version 1.
- JavaScript adapter: `lweb/map/adapters/mnp.js`.
- Contract: `lweb/map/MNP-ADAPTER.md`.
- Python integration: `LWebMapRuntime.import_mnp()`.

That adapter imports namespaced nodes, links, and observations into the shared topology. Imported claims remain `mnp-reported`, discovery-only, and `authorization: not-authorized`. It does not, by itself, implement a tunnel or NAT traversal.

**MNP 1.1 is a separate, higher-capability networking layer described by the project owner as a smart-WireGuard-style system**, including peer connectivity and NAT traversal / hole punching. That functionality must not be collapsed into, or judged by, the narrower v1 semantic importer.

The MNP 1.1 implementation and specification were not present in the RP13 `main` tree inspected for this document. Its exact handshake, cryptographic tunnel, rendezvous/signaling, NAT traversal, relay fallback, peer identity, and transport APIs therefore remain to be verified against the MNP 1.1 source of truth.

**Architecture implication:** if MNP 1.1 provides authenticated peer tunnels, LWeb should integrate it as a network/secure-overlay transport beneath the RP13 frame and LWeb application layers. Its authenticated peer/session metadata can feed the topology engine under explicit trust rules. The MNP v1 semantic importer remains a separate data-ingestion adapter; it is not a substitute for MNP 1.1.

Before implementation, map the actual MNP 1.1 APIs and invariants: peer identity and key ownership; rendezvous; ICE/STUN-style candidate gathering or custom NAT punching; direct-path verification; relay fallback; tunnel encryption/integrity; keepalives and rekeying; multi-interface behavior; and how a tunnel is bound to an RP13 node ID. Do not duplicate MNP's tunnel, hole-punching, or key-management functions inside a new LWeb WebRTC layer. Prefer MNP 1.1 for the secure network path if its supported API can carry RP13 frames.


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
