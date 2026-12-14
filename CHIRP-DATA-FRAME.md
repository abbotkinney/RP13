# Chirp Data Frame (CDF) v1

**Status:** first interoperable draft; numeric assignments below are reserved for this draft.
**Scope:** independent, one-way-capable data envelope over packet transports such as LoRa, UDP, USB packet bridges, and WebSocket.
**Compatibility:** this is not RP13. Existing RP13 13-byte frames and their mode/node-nibble layout are unchanged.

## Design rule

A CDF packet is a self-contained transmission. Sending or receiving DATA does not require HELLO, discovery, a session, a link, receiver mode changes, or an acknowledgement. A sender may transmit before it knows whether any receiver exists.

The radio driver supplies packet boundaries and may supply PHY-level CRC. CDF defines the bytes inside one received packet.

## Wire layout

All multibyte integers are unsigned big-endian. The fixed header is 13 bytes, followed by exactly `payload_length` bytes.

| Offset | Size | Field | Meaning |
|---:|---:|---|---|
| 0 | 1 | magic | `0xC7` |
| 1 | 1 | version | `0x01` |
| 2 | 1 | kind | Payload-kind registry value |
| 3 | 1 | flags | Bit 0 = receipt requested; bits 1–7 MUST be zero |
| 4–5 | 2 | source | Sender label; `0xFFFF` means anonymous/unspecified |
| 6–7 | 2 | destination | `0xFFFF` means broadcast |
| 8–9 | 2 | sequence | Sender-selected packet sequence; wraps modulo 65536 |
| 10 | 1 | fragment_index | Zero-based fragment index |
| 11 | 1 | fragment_count | Total fragments; 1 means unfragmented |
| 12 | 1 | payload_length | Number of payload bytes, 1–255 |
| 13… | 0–255 | payload | Opaque bytes interpreted according to kind |

Exact packet length MUST equal `13 + payload_length`. Reject truncated packets, trailing bytes, wrong magic/version, zero payload length, invalid fragment ranges, and reserved flag bits.

### Fragment rules

- An unfragmented packet has `fragment_index=0` and `fragment_count=1`.
- A fragmented object uses the same source, destination, sequence, and kind on every fragment. Each fragment has a distinct index in `[0, fragment_count)`.
- Fragment count is 2–255. A receiver may reassemble only when all fragments are present and validated.
- Missing fragments remain missing. CDF v1 does not define automatic retransmission, fragment acknowledgements, expiry, or a universal maximum reassembled object size; those are local receiver/transport policies.
- A sender MUST size each packet to the selected radio's actual payload budget. The 255-byte field limit is not a promise that every radio can carry 255 bytes.

### Address and identity semantics

Source and destination are 16-bit labels, not cryptographic identities. No registry lookup or HELLO is needed to receive a packet. Anonymous source and broadcast destination are valid. Address filtering is local receiver policy; a receiver may accept broadcast packets without any prior exchange.

### Reliability and integrity

- No ACK, NACK, retry, or receipt is sent unless the sender sets receipt-request flag bit 0 and a separate control-plane implementation chooses to respond.
- A receipt is not part of the DATA packet and is never required to send it.
- Use the radio PHY CRC when available. CDF v1 adds no end-to-end checksum or authentication tag.
- CDF v1 is plaintext and unauthenticated. Do not use it for secrets or treat source labels as proof of identity. An authenticated profile can be layered separately without making authentication a prerequisite for the open data profile.
- A successful local transmit call does not prove over-air delivery. One-way means no response is required, not that delivery is guaranteed.

## Payload-kind registry

| Kind | Name | Initial interpretation |
|---:|---|---|
| `0x01` | RAW | Opaque application bytes |
| `0x02` | UTF8 | UTF-8 text; reject invalid UTF-8 at text presentation boundary |
| `0x03` | TYPED | Application-defined typed record; schema must be identified out of band or in payload |
| `0x04` | SENSOR | Application-defined sensor sample record |
| `0x05` | POINTER | Reference into a deterministic shared table; never a command |
| `0x06` | IMAGE | Image bytes or image fragment |
| `0x07` | AUDIO | Audio bytes or audio fragment |
| `0x08` | OBJECT | Generic file/object bytes or object fragment |
| `0x09` | HEARTBEAT | Application data heartbeat; not node discovery or a link prerequisite |

Values `0x0A–0x7F` are reserved for future common kinds. Values `0x80–0xFF` are application/private-use kinds. Unknown kinds MUST be safely ignored or retained as opaque bytes; they MUST NOT be executed as commands.

## Relationship to NODE/CONTROL

NODE/CONTROL is a separate family and service. HELLO/ANNOUNCE, CAPABILITY, DISCOVER, ROUTE, ACK, NACK, RECEIPT, and LINK operations belong there. They may be useful, but none gates CDF DATA transmission. Do not encode control-plane commands as RAW or TYPED data and execute them automatically.

## Example

A broadcast RAW packet from source 7, sequence 42, containing bytes `DE AD BE EF`, unfragmented and with no receipt requested:

```
C7 01 01 00 00 07 FF FF 00 2A 00 01 04 DE AD BE EF
```

The first 13 bytes are the header; the final four are payload. The receiver can parse and store this without discovering source 7 or replying.

## Implementation notes

- Keep this codec independent of SX1262/RadioLib, USB, UDP, WebSocket, and any one radio.
- Keep radio configuration (frequency, bandwidth, spreading factor, coding rate, power, sync word, preamble, PHY CRC) in the adapter/profile layer.
- Do not change RP13's existing 13-byte frame or reinterpret its `aux[4]`.
- CDF v1 is an envelope, not a mesh router, session protocol, identity system, or authorization system.

## Conformance checklist

1. Parse and emit the exact 13-byte header in big-endian order.
2. Require exact total length.
3. Validate magic, version, flags, payload length, and fragment range.
4. Permit anonymous source and broadcast destination.
5. Permit sending and receiving DATA without HELLO or any control-plane state.
6. Preserve unknown payload kinds as opaque data; never execute them.
7. Keep receipts optional and out-of-band.
8. Respect the actual packet budget of each transport.



## Reference runtime behavior

The companion reference runtime uses the following conservative defaults; these are receiver implementation defaults, not mandatory wire constants:

- Maximum reassembled object: 65,536 bytes.
- Maximum simultaneous incomplete objects: 8.
- Maximum fragments per object: 255.
- Partial-object lifetime: 60 seconds from first fragment.
- Identical duplicate fragments are ignored.
- A conflicting duplicate or inconsistent fragment metadata discards that partial object.
- If the in-flight limit is reached, a new fragmented object is rejected rather than evicting an existing one.
- The sender computes fragment payload size from the transport's configured complete-packet budget minus the 13-byte CDF header.

The UDP adapter is a software reference transport. It maps one UDP datagram to one CDF packet and is intended for automated localhost tests and integration experiments, not as a radio driver or secure channel.
