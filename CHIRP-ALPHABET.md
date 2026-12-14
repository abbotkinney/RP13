# Chirp Alphabet and Data Packet Research

**Status:** research and design proposal; not a finalized wire allocation.
**Home:** RP13 protocol documentation. Radio hardware/runtime integration lives in Ghost-SDR/chirpOS.
**Design intent:** small, inspectable, binary-first packets; one-way data transmission must work without node discovery, negotiation, session setup, acknowledgement, or receiver mode changes.

## Executive conclusion

There is no single universal “Chirp packet protocol.” LoRa chirp spread-spectrum is a physical-layer modulation. It transports bytes. A separate protocol defines packet boundaries, type, addressing, routing, payload semantics, acknowledgements, and security.

The strongest existing examples for our design are:

- **Meshtastic Layer 1:** useful model for an unreliable, zero-hop packet that can be sent without requesting an ACK; raw compact header plus opaque application payload.
- **AX.25 UI frames:** direct precedent for unnumbered information frames that bypass normal acknowledged/flow-controlled exchange.
- **Reticulum DATA/plain destinations:** useful distinction between public one-way data and peer/link-oriented communication, although Reticulum's complete wire format and security model are much heavier than RP13.
- **LoRa PHY:** explicit/implicit header and PHY CRC are radio framing details, not our application alphabet.
- **LoRaWAN / ChirpStack:** useful gateway and interoperability ecosystem, but LoRaWAN is a managed MAC/network architecture, not a generic packet alphabet to copy.

Recommendation: define two independent Chirp protocol families over the same radio transports: (1) node/control messages and (2) one-way data messages. A data packet may optionally carry source, destination, sequence, fragment, integrity, or acknowledgement metadata, but none of these should require a prior HELLO exchange.

## 1. Terminology and layers

Keep these layers separate:

1. **Radio PHY:** frequency, bandwidth, spreading factor, coding rate, sync word, preamble, power, and LoRa CRC. This is what the SX1262 transmits.
2. **Radio/link framing:** how a radio driver presents packet boundaries and receive metadata. A LoRa packet is not automatically an IP packet or a LoRaWAN packet.
3. **Chirp packet envelope:** our compact binary header and packet-class/type fields.
4. **Chirp payload alphabet:** meaning of the bytes: raw data, text, sensor readings, image/audio fragments, pointers, etc.
5. **Optional network services:** node discovery, routing, forwarding, receipts, retransmission, authorization, and identity.

A device must be able to use layer 3 and 4 without first joining layer 5.

## 2. Existing RP13 implementation — verified from the repository

The current main-branch README and SPEC.md define RP13 as **Reverse-Pointer 13**, not a general chat or arbitrary data-message protocol.

### Current wire format

- Exactly 13 bytes.
- Big-endian fields.
- Byte 0: high nibble is mode; low nibble is node ID.
- Bytes 1–2: mode-specific u16 pointer/reserved field.
- Bytes 3–12: ten mode-specific payload bytes.

Current modes in SPEC.md:

| Mode nibble | Current meaning | Data carried |
|---|---|---|
| 0x1 | Absolute location keyframe | latitude i32, longitude i32, tick u16 |
| 0x2 | Reverse-pointer location/state | anchor index u16, dx i16, dy i16, state_id u16, aux[4] |
| 0x3 | XOR scanline | row pointer u16, 80-bit XOR mask |

Current repository files include:
- `SPEC.md`: byte-level draft.
- `rp13_codec.py`: strict 13-byte reverse-pointer encoder/decoder.
- `rp13_lora_bridge.ino`: SX1262/RadioLib serial-to-LoRa bridge starter.
- `index.html`, `live_bridge.py`, generated anchor tables and tests.

Important current limitations:
- No general-purpose arbitrary payload mode is defined.
- No HELLO opcode is defined in the current SPEC.md.
- No ACK, retry, authentication, encryption, or replay protection is defined.
- The node field is only four bits in the current SPEC.md.
- The bridge transmits fixed 13-byte frames and resumes receive mode; it does not implement a general message protocol.
- Mode 0x2 relies on matching receiver-side anchor tables.
- Mode 0x3 relies on a shared framebuffer baseline and can desynchronize after packet loss.

**Compatibility warning:** earlier RP13 design notes described a different first-byte split (version/opcode bits and a HELLO opcode registry). That is not the current main-branch SPEC.md layout. Before assigning any new numeric values, reconcile the historic draft with the current repository wire format. Do not silently combine the two layouts.

## 3. Existing protocols and what they teach us

### 3.1 LoRa PHY

LoRa's explicit packet mode includes a physical header with payload length and radio coding/CRC information. Implicit mode omits that header when length and settings are already known. Payload CRC is a radio-level error-detection feature and is configurable.

What to borrow:
- Let the radio PHY do its job: synchronization, packet length, coding, and optional CRC.
- Keep radio settings out of the application opcode alphabet.
- Treat the received payload as bytes, not as an assumed LoRaWAN frame.

What not to borrow:
- Do not make Chirp's application protocol depend on LoRaWAN.
- Do not confuse the LoRa physical header with our Chirp packet header.

### 3.2 Meshtastic

Meshtastic separates an unreliable zero-hop transmission layer from optional reliability and multi-hop routing layers.

Its documented raw packet header includes destination, sender, packet ID, flags (including HopLimit and WantAck), channel hint, next-hop and relay fields, followed by encoded application data. The header is raw bytes rather than protobuf, partly to save airtime and allow radio-side filtering. The payload is a packed protobuf message and may be encrypted.

Important point: WantAck is a flag. The basic Layer 1 transmission does not require the sender to request an ACK. Meshtastic also treats broadcast acknowledgements specially to avoid ACK storms.

What to borrow:
- Separate the small raw wire header from richer application data.
- Make ACK request an optional property, not an automatic requirement.
- Separate local radio transmission from multi-hop routing.
- Include a packet identifier only when it provides a concrete benefit such as duplicate suppression, reassembly, or optional receipts.

What not to borrow:
- Do not require protobuf for the core Chirp wire format.
- Do not inherit Meshtastic's node IDs, channel semantics, routing policy, encryption defaults, or hop behavior as if they were universal.
- Avoid making a data packet depend on mesh membership.

### 3.3 AX.25 and APRS

AX.25 defines Information, Supervisory, and Unnumbered frames. Its UI (Unnumbered Information) frame carries information outside the normal acknowledged information-transfer controls. The standard explicitly describes UI frames as not acknowledged, so a lost UI frame is not recovered by that frame type.

APRS uses AX.25 UI frames and places a one-byte Data Type Identifier at the start of the information field. That identifier tells the receiver how to interpret the rest of the information field.

What to borrow:
- A true one-way, no-ACK data frame is a well-established radio design pattern.
- A compact type identifier at the start of the payload can select a decoder.
- Information delivery can be independent of connection/session setup.

What not to borrow:
- AX.25 address and control overhead if our target is extremely small packets.
- APRS text-oriented conventions as the only payload representation.

### 3.4 Reticulum

Reticulum is designed for low-bandwidth and high-latency networks. Its wire packet has a two-byte header, one or two 16-byte destination hashes, a one-byte context, and 0–465 bytes of data. Its packet types include DATA, ANNOUNCE, LINK REQUEST, and PROOF. It distinguishes plain destinations (unencrypted public traffic) from single and group destinations and established links.

Reticulum's Packet API can send a packet without establishing a link. A receipt/proof is optional. A plain destination is explicitly unencrypted and suitable for public broadcast/discovery, though Reticulum's multi-hop behavior for plain destinations is limited.

What to borrow:
- Separate DATA from ANNOUNCE and LINK/PROOF control traffic.
- A packet can be sent independently of an established bidirectional link.
- Make receipts/proofs a distinct optional mechanism.
- Distinguish public/plain broadcast from private addressed traffic.

What not to borrow:
- 16-byte addresses and cryptographic envelope overhead for the minimal Chirp data profile.
- Reticulum's cryptographic and routing semantics as mandatory Chirp behavior.

### 3.5 LoRaWAN and ChirpStack

LoRaWAN defines a managed MAC/network frame. A PHYPayload contains MHDR, MACPayload, and MIC; MACPayload contains FHDR, optional FPort, and FRMPayload. It includes device addressing, frame counters, MAC control, and integrity/security behavior. Regional parameters determine payload limits and radio behavior.

ChirpStack Gateway Bridge does not define a new radio modulation or a universal Chirp alphabet. It converts supported gateway packet-forwarder protocols (such as Semtech UDP and Basic Station) into a common data format, commonly JSON or protobuf over MQTT.

What to borrow:
- Gateway abstraction and transport adapters.
- Clear separation between gateway packet ingestion and network/application processing.
- Mature regional/radio configuration discipline.

What not to borrow:
- LoRaWAN join procedures, network-server dependencies, device provisioning, or MAC commands as requirements for our open one-way packet mode.
- ChirpStack's gateway bridge format as the over-the-air payload.

## 4. Proposed Chirp family split

One protocol registry, two independent families.

### Family A — NODE / CONTROL

Used for node discovery, capability announcements, identity, route information, link negotiation, and optional delivery receipts.

Candidate semantic names (not numeric assignments):
- HELLO / ANNOUNCE
- NODE_STATUS
- CAPABILITY
- DISCOVER
- ROUTE
- ACK
- NACK
- RECEIPT / PROOF
- LINK_OPEN / LINK_CLOSE

These are control-plane packets. They may initiate or participate in exchanges, but must not gate the ability to send ordinary data.

### Family B — DATA

Used to transmit information. A sender can emit a DATA packet without knowing whether any receiver is present or has previously announced itself.

Candidate semantic names (not numeric assignments):
- DATA_RAW — opaque uninterpreted bytes.
- DATA_TEXT — UTF-8 text, if a text interpretation is explicitly requested.
- DATA_TYPED — compact typed value or application-defined record.
- DATA_SENSOR — telemetry sample(s).
- DATA_POINTER — reference into a shared deterministic table.
- DATA_IMAGE — image data or image fragment.
- DATA_AUDIO — audio data or audio fragment.
- DATA_FRAGMENT — fragment of a larger logical object.
- DATA_END — optional final-fragment marker where needed.

These should be payload types or registered data kinds, not all separate mandatory handshake opcodes. Prefer one general DATA envelope plus a compact payload-kind field, unless the payloads demonstrably need different transport behavior.

## 5. Requirements for the one-way data profile

Mandatory:
- No HELLO prerequisite.
- No session or connection prerequisite.
- No receiver mode negotiation.
- No mandatory ACK or NACK.
- No required identity exchange.
- A receiver that does not understand the type can ignore it safely.
- Unknown types must not be executed as commands.
- The packet can be broadcast or addressed, depending on the selected profile.
- Keep the wire encoding binary, deterministic, and easy to parse on small MCUs.

Optional extensions:
- Source identifier.
- Destination or group identifier.
- Sequence number / packet ID.
- Fragment index and fragment count.
- Hop limit / relay metadata.
- Timestamp or sample counter.
- End-to-end checksum or authentication tag.
- Optional receipt request.

Optional does not mean silently omitted when needed: each profile must define exactly which fields are present and how a receiver detects them.

## 6. Fixed 13 bytes versus variable data packets

The current RP13 format has ten bytes after its one-byte header and two-byte mode-specific field. That is excellent for tiny references and compact state updates, but it is not a general arbitrary-data transport.

Two compatible directions are possible:

1. **Keep RP13 exactly as it is** for compact reverse-pointer frames and introduce a separately versioned Chirp Data Frame for variable-length data.
2. **Extend the RP13 mode registry carefully** with a data mode, while retaining the 13-byte fixed frame and adding explicit fragmentation for larger objects.

The first option is cleaner if the aim is to transmit ordinary byte payloads and images/audio. The second is simpler for existing fixed-frame radio bridges but constrains each fragment to a very small payload.

Do not silently turn the current `aux[4]` or ten-byte mode payload into an arbitrary text field. Do not change the byte-zero layout until the historical header variants have been reconciled.

## 7. Suggested initial data packet behavior

The first usable data profile should be deliberately small:

- One-way broadcast DATA.
- Binary payload, with a small kind identifier.
- No node discovery required.
- No ACK requested by default.
- No retry by default.
- Optional packet ID for duplicate detection.
- Optional fragmentation for payloads exceeding the radio payload budget.
- Receiver-side validation and local policy; unknown payload kinds are preserved or ignored, never executed.
- Radio PHY CRC used where supported; a separate end-to-end integrity field is only added when needed across transports or storage.

A later profile can add unicast addressing, optional receipts, retransmission, and authentication without changing the semantics of basic one-way DATA.

## 8. Recommended implementation sequence

1. Freeze and document the current RP13 v0.2 draft exactly as implemented.
2. Reconcile the older version/opcode/HELLO notes with the current mode/node nibble layout.
3. Publish a registry with separate NODE/CONTROL and DATA namespaces.
4. Define the minimum one-way DATA envelope and its payload-kind registry.
5. Define fragmentation, duplicate handling, and unknown-type behavior.
6. Add golden byte vectors and codec tests before implementing additional radio adapters.
7. Keep the radio adapter responsible for PHY configuration and packet delivery; keep the protocol codec independent of SX1262, USB, UDP, WebSocket, and any one radio.

## References

- LoRa physical packet format, explicit/implicit modes: https://www.thethingsnetwork.org/docs/lorawan/lora-phy-format/
- LoRaWAN 1.0.3 MAC/PHY frame format: https://lora-alliance.org/wp-content/uploads/2020/11/lorawan1.0.3.pdf
- Meshtastic mesh broadcast algorithm and raw header / WantAck behavior: https://meshtastic.org/docs/overview/mesh-algo/
- Meshtastic encryption and clear routing header: https://meshtastic.org/docs/overview/encryption/
- AX.25 v2.2 specification: https://files.tapr.org/tech_docs/AX25/AX25.2.2.pdf
- AX.25 UI frame description: https://files.tapr.org/tech_docs/AX25/AX25.2.2.1997.pdf
- APRS information-field type identifier: https://www.aprspedia.com/doku.php?id=aprs_protocols:information_field
- Reticulum network stack wire format and packet types: https://reticulum.network/manual/understanding.html
- ChirpStack Gateway Bridge: https://www.chirpstack.io/docs/chirpstack-gateway-bridge/
- ChirpStack gateway connectivity and packet forwarder options: https://www.chirpstack.io/docs/guides/connect-gateway.html
