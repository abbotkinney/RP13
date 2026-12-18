# RP13 over LoRa: link-layer contract

The RP13 payload remains exactly 13 bytes. The LoRa link envelope is separate and is not an RP13 opcode.

## Envelope v1

All integers are unsigned big-endian.

| Offset | Size | Field |
|---:|---:|---|
| 0 | 2 | Magic `RL` |
| 2 | 1 | Envelope version (1) |
| 3 | 1 | Packet type (1 DATA, 2 ACK) |
| 4 | 2 | Source node ID |
| 6 | 2 | Destination node ID (`0xffff` broadcast) |
| 8 | 2 | Sequence number |
| 10 | 1 | Payload length (13 for DATA, 0 for ACK) |
| 11 | 0 or 13 | RP13 payload |
| last 2 | 2 | CRC-16/CCITT-FALSE over all preceding envelope bytes |

DATA is 26 bytes. ACK is 13 bytes. Unicast DATA is acknowledged. Broadcast DATA is not acknowledged. Receivers suppress duplicate delivery by source and most recently accepted sequence, but re-emit the ACK so a lost ACK does not cause repeated application delivery.

## Reference implementation

`lora_link.py` implements encoding, decoding, CRC validation, endpoint checks, ACK creation and duplicate suppression. `tests/test_lora_link.py` covers the reference contract.

## Integration status

**Not yet wired into `rp13_lora_bridge.ino`.** The current Arduino sketch still transmits raw 13-byte RP13 frames and assumes aligned serial writes. Do not flash the reference envelope as though the existing sketch supports it.

To complete hardware integration, the firmware must:
1. Buffer complete serial frames using an explicit host-side framing boundary (not assume every USB serial read is 13-byte aligned).
2. Wrap DATA with the source/destination/sequence envelope and CRC.
3. Send ACKs for unicast DATA, retry the identical sequence on timeout, and suppress duplicate application delivery.
4. Validate the envelope and inner RP13 frame before forwarding 13 bytes to the host.
5. Use configured unique node IDs and reject unknown peers; do not infer identity from RSSI or a shared channel.
6. Keep the existing 13-byte RP13 codec unchanged.

This requires two compatible SX1262 nodes for over-the-air verification. CI can validate the packet contract and compile firmware; it cannot prove RF range, antenna matching, regional compliance, or actual two-node delivery.
