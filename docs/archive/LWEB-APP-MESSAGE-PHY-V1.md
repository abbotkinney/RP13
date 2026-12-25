> Historical proposal only — not an implemented or approved production protocol.
> The corresponding branch implementation was not merged because it broadcasts
> application messages to every connected BLE peer and does not enforce a
> recipient-bound authenticated message envelope. Do not use it for private
> messaging or treat it as validated. No physical-device interoperability test
> has been performed.

# LWeb application message PHY v1

This is the bounded application-message channel carried alongside RP13 v1. It does not change the 13-byte RP13 frame or reinterpret existing opcodes.

## BLE GATT

- Existing service UUID: `7e1a9c6b-5d43-4f80-9b2c-13a7e4c8d501`
- Existing RP13 frame characteristic: `...d502`, exactly 13 bytes.
- New application characteristic: `...d503`, variable GATT writes.
- The Android central requests MTU 247. Fragment payload size is negotiated MTU minus 12 bytes (ATT overhead 3 + LWeb fragment header 9). At the default MTU 23, payload is 11 bytes.
- GATT writes use write-with-response. A successful write response means the peer GATT server accepted that fragment, not that the application acted on it.

## Fragment envelope

Each characteristic write contains:

| Offset | Width | Meaning |
|---|---:|---|
| 0 | 1 | Magic `0x4c` |
| 1 | 1 | Magic `0x57` |
| 2 | 1 | Envelope version `1` |
| 3 | 2 | Message ID, big-endian |
| 5 | 2 | Fragment index, zero-based, big-endian |
| 7 | 2 | Fragment count, big-endian |
| 9 | remaining | Message bytes |

The reassembler is bounded to 8 KiB per message, 8 in-flight messages per BLE peer and a 30-second assembly lifetime. Completed payloads must be UTF-8 JSON with schema `lweb.app-message/1` and an allowlisted type. Peer identity is attributed from the received RP13 HELLO context; this attribution is not cryptographic authentication.

## Application message types

- `text.message` — plain UTF-8 text broadcast to connected application-channel peers. Required fields: `schema: "lweb.app-message/1"`, `type: "text.message"`, and non-empty `body`. The body is limited to 4096 UTF-8 bytes. Optional `to_node_id` is metadata only in this v1 BLE broadcast implementation; it does not provide private delivery or access control.
- `oscar.request`, `oscar.response`
- `sigil.parent.offer`, `sigil.child.accept`, `sigil.parent.confirm`, `sigil.child.confirmed`
- `voice.audio`, `voice.text`

Example send body:
```json
{"schema":"lweb.app-message/1","type":"text.message","body":"Hello from LWeb"}
```

The Canoe page sends this object to the Android loopback bridge at `POST /v1/message/send`; the node fragments it over the separate BLE application characteristic. Receivers expose completed messages through `GET /v1/messages`. A 202 response means queued for connected peers, not delivered or read. This is broadcast, not private messaging.

The loopback-only bridge on port 8766 exposes `GET /v1/messages` (drain completed inbound messages), `POST /v1/message/send` (queue a JSON message), `GET /v1/status`, and the unchanged `POST /v1/rp13/send`. The Android node service starts this bridge with the BLE service. The Python host's loopback-only `POST /v1/hyperlink` endpoint records completed five-bit PHY round trips as undirected `sigil-physical-hyperlink` links in the same `LWebMapRuntime` topology used by RP13 and the Resource Manager.

## Five-bit parent/child PHY exchange

A deterministic five-bit sigil is derived from the 16-bit node ID:

`sigil5(id) = (id XOR (id >> 5) XOR (id >> 10)) AND 31`.

The lower node ID initiates as parent. The other node is the child. Both sigils must differ. The reversible edge token is:

`edge = parentSigil XOR childSigil`.

Applying `currentSigil XOR edge` at either endpoint yields the other endpoint. The exchange is:

1. Parent sends OFFER with both five-bit sigils, edge token, session ID and parent nonce.
2. Child validates node direction, both derived sigils and the edge token; sends ACCEPT echoing the parent nonce and adding a child nonce.
3. Parent verifies the echo and sends CONFIRM echoing both nonces.
4. Child verifies both echoes and sends CONFIRMED. Parent marks the link round-trip observed on receipt.

This is a liveness/relationship handshake only. A completed exchange is persisted into the authoritative LWeb topology with `state=verified`, `availability=reachable-now`, and `authorization=not-authorized`. The nonces are not signed or MACed; BLE peer IDs and HELLO frames are not proof of identity. It does not grant Resource Manager authorization. Five-bit collisions are rejected rather than silently linked.

## OSCAR and voice

The field console sends printable OSCAR `RESOLVE` requests over this application channel. The current browser-side node responder supports `self` and a small local route summary; object/table references defer because the Android host does not yet mount the full OSCAR registry. This is not a claim that the separate oscar-resolve project is fully embedded.

Hands-free voice uses browser microphone permission after one user tap. Voice activity detection records while the user speaks, splits long speech into two-second segments, and closes the final segment after silence. Each segment is saved locally and sent as a bounded `voice.audio` JSON message to compatible connected peers. Incoming audio segments are queued and played in order; detected user speech interrupts playback. Incoming audio is played automatically while hands-free is enabled; user speech interrupts playback. Maximum source audio size is 5,600 bytes so base64 plus envelope remains below the 8 KiB message cap. The sender includes byte length and SHA-256; the receiver verifies both before playback. This proves byte integrity, not sender authenticity. Browser autoplay and microphone permissions remain platform-controlled.

## Compatibility and limitations

Old nodes that only expose the RP13 characteristic continue to exchange RP13 frames but are skipped for application messages. This profile requires both endpoints to run the updated Android node service. The current BLE implementation has no end-to-end delivery receipt, retransmission after GATT acceptance, cryptographic peer authentication, or physical-device certification. The web page can be exercised against the loopback bridge, but RF behavior still requires two updated phones and a live BLE test.
