# Routes: relearning a path when a relay dies

Source: MeshCore, "How does MeshCore find new routes" (2026-12-16),
https://blog.meshcore.io/2026/12/16/route-finding. BlueBox adopts the mechanism
and ties it to the Exchange. Code: `bluebox/routes.py`; tests: `tests/test_routes.py`.

| MeshCore | BlueBox | Note |
|---|---|---|
| Contact keeps public key + outgoing path | `Router.paths[dst]` | Identity is separate from the path. RP-13 v1 has no keys, so node ids are claims. |
| Saved path: each listed repeater removes itself and forwards | `DIRECT` envelope | A relay that is not listed hears it and stays quiet. |
| Flood: each repeater appends its id | `FLOOD` envelope | First copy to arrive wins; the rest are echoes. A relay forwards a flood once. Max 8 hops. |
| Delivery report = ACK + path, sent back as a flood | `REPORT` with `forward` | The path describes the *outbound* trip, even when the report comes home another way. A direct delivery reports `SAME`. |
| ACK timeout means unconfirmed | `tick()`: direct retries, then flood, then `unconfirmed` | No link is blamed for a missing report: the data or the report may be the one that was lost. |
| Reset Path | `Router.reset_path(dst)` | Forgets the path, keeps the contact. |
| — | **Lease-aware skip** | If the first relay on the saved path is past its lease in the Exchange, flood at once. No retries are spent on a relay that is gone. |
| — | **No-alternate warning** | If that relay is a single point of failure in the observed graph, say a flood may find no other way. |
| — | **Directed hops** | `Operator.observe_path` stores reported hops by direction (`directed_hops` in the snapshot). It's reported evidence: it never creates a node. |

## Envelope (transport framing, not RP-13)
`"BR"` · version 1 · kind (0 flood, 1 direct, 2 report) · src u16 · dst u16 · msg_id u16 ·
hops_left u8 · path_len u8 · path (u16 each) · then a single canonical 13-byte RP-13 frame
(data), or forward_len u8 (`0xFF` = SAME) + forward path (report). The RP-13 frame passes
through unchanged, the same way the audio-FSK preamble and CRC wrap it.

## Honest status
Tested only in software (9 tests on a simulated medium: diamond, one-way, lost report, loop).
Not yet wired into the Ghost hub or Bell. Unauthenticated, like RP-13 v1.
