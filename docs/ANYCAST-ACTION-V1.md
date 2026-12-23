# Anycast Action Payload Profile — anycast-action-v1

**Status:** optional Anycast design proposal from the RP13E workstream; candidate for integration into the unified RP13 application layer  
**Inner opcode:** `0x22 WEB_ACTION`  
**Profile ID:** `1`  
**Registry slug:** `anycast-action-v1`

## 1. Scope and compatibility

This profile assigns an explicit Service Anycast destination to the existing eight-byte `arg_bytes` field of `0x22 WEB_ACTION`. It does not change the 13-byte inner-frame length, opcode, page, button, or sender offsets.

The receiver should select the profile from its locally provisioned action schema keyed by the applicable template and button identity. It should not infer the profile from payload bytes. An action registered as `opaque-arg-v1` continues to treat all eight argument bytes as opaque, even when the first two bytes happen to be in the Anycast range.

The local action schema should be available before dispatch. A missing or ambiguous schema is rejected according to the protocol's prerequisite/ambiguity result rules; implementations should not guess.

## 2. Frame layout

| Frame bytes | Width | Field | Rule |
|---|---:|---|---|
| 0 | 1 | opcode | `0x22` |
| 1 | 1 | page_id | 1..255 |
| 2 | 1 | btn_id | 1..255 |
| 3..4 | 2 | sender_id | unsigned big-endian unicast ID, `0x0001..0xFEFF` |
| 5..6 | 2 | anycast_dst_id | unsigned big-endian Service Anycast ID, `0xFF00..0xFFFE` |
| 7..12 | 6 | sub_arg | six-byte bounded service argument |

The sender remains the origin node. The destination is explicit in the payload and therefore survives broadcast LoRa, Audio FSK, UDP, and store-and-forward transports without relying on link-layer addressing.

## 3. Selection and validation

1. Resolve the local action schema using the active page's `tpl_id` and the frame's `btn_id`.
2. If the schema selects `opaque-arg-v1`, pass bytes 5..12 unchanged to the ordinary unicast action handler. Do not inspect them as an Anycast destination.
3. If the schema selects `anycast-action-v1`, parse bytes 5..6 as `anycast_dst_id` (u16 big-endian) and bytes 7..12 as `sub_arg[6]`.
4. `sender_id` should be a valid unicast ID. Invalid sender IDs return `DROP_BAD_ID`.
5. `anycast_dst_id` should be in `0xFF00..0xFFFE`. Any other value returns `DROP_BAD_ID`.
6. Validate `sub_arg` against the locally registered service/action schema. A malformed or out-of-policy argument is rejected; no implicit string termination or truncation is permitted.
7. A local matching service handler may dispatch the action. If no local handler exists, an eligible relay may forward the original 13-byte frame unchanged. If neither applies, return `DROP_PREREQ_MISMATCH`.

## 4. State and lease rules

An `anycast-action-v1` action should not create, renew, or mutate `peer_table` or `web_directory` entries. It should not require a prior `0x20 WEB_OPEN` lease on the service node. A receiver may still require the sender's authenticated identity and capability authorization under RP-13E v2 admission gates.

The Anycast service ID is never a personal node identity and should not be claimed in `HELLO_BEACON` or `KEYFRAME_GPS`.

## 5. Capability and relay interaction

The authenticated sender's reverse-capability policy should authorize opcode `0x22`, the active context, the selected template/button action profile, and Anycast emission. The `can_emit_anycast` permission is checked against the authenticated sender, not the service destination.

A relay forwards the original frame byte-for-byte after admission and duplicate/hop policy checks. It does not rewrite `sender_id`, `anycast_dst_id`, or `sub_arg`.

## 6. Example

```
22 01 01 00 0A FF 01 77 65 61 74 68 00
|  |  |  |-----| |-----| |-------------|
op page btn sender  dst    sub_arg[6]
```

This encodes sender `0x000A`, destination `0xFF01` (Internet Gateway Translator), and six argument bytes `77 65 61 74 68 00`.

## 7. Registry

The registry defines the profile identifiers:

- ID 0: `opaque-arg-v1`
- ID 1: `anycast-action-v1`

The action schema binds a concrete `(tpl_id, btn_id)` pair to one profile ID. Profile ID registration alone does not select a profile for any button.
