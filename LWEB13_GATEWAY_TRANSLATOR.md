# LWeb13 Gateway Translator

## Purpose and authority

The Gateway Translator is a protocol adapter and event router on a node with upstream IP connectivity. It maps local reverse-pointer actions to external web/IoT protocols and maps external events back to local template state.

- `RFC0001-DRAFT.md` is the sole normative authority.
- `vectors.json` is the language-agnostic conformance contract derived from the RFC.
- Python is the executable reference implementation; browser and firmware ports conform to the RFC and vectors.
- The gateway route map is deployment configuration, not a new wire protocol.

No HTTP, TLS, MQTT, WebRTC, WebSocket, or CoAP protocol runs over the RP-13 radio edge. Such protocols terminate at the gateway's IP interface. Radio/local mesh traffic remains RP-13 frames, each exactly 13 bytes.

## Static routing map

A route is keyed by the resolved page host and action:

`(host_node_id, page_id, btn_id) -> (protocol, destination, argument mapping, event-slot mapping)`

The host node is required because page IDs are only unique within a host. Do not route by `(page_id, btn_id)` alone.

Supported adapter families:

| Adapter | Outbound action | Inbound event |
|---|---|---|
| Webhook / REST | Gateway HTTP(S) POST/GET to configured callback/API | HTTP callback endpoint parses bounded fields and maps them to slots |
| MQTT | Publish configured topic/payload; subscribe to configured topic | Topic updates map to host/page/slot |
| CoAP | Gateway issues configured GET/POST/CON request | CoAP response or OBSERVE notification maps to slots |
| SSE / WebSocket | Subscribe/connect to upstream stream | Downsample meaningful state changes into slot updates |
| RSS / ActivityPub | Poll/consume feed and normalize entries | Feed title/status/category fields update local feed slots |

Adapters are gateway-side modules. The routing table chooses a protocol and destination; adapter code performs network I/O. Do not put URLs, credentials, JSON, MQTT topic strings, TLS state, or external protocol headers in RP-13 frames.

## Action path

1. Receive a 13-byte `0x22 WEB_ACTION`.
2. Pass it through the RFC receiver engine. Reject it unless page lease, template, button ID, and sender ID pass the RFC's admission rules.
3. The receiver resolves the unique active page host. Use that resolved `host_node_id`, the frame's `page_id`, and `btn_id` to look up the static route.
4. Pass the eight argument bytes to the configured adapter as bounded opaque input. Validate/normalize them according to the route schema before any external request.
5. Record gateway-local correlation state and dispatch through the selected adapter.

The v1 action layout is fixed: `page_id`, `btn_id`, `sender_id u16`, `arg_bytes[8]`. There is no request ID. The gateway MUST NOT invent one on the wire.

## Asynchronous callbacks and correlation

The gateway may create an external correlation token and retain a local pending-request record. If the external service supports a correlation field or callback URL, include that gateway-generated token there. When the callback arrives, validate it against the pending record and route.

Because v1 has no unique request ID, concurrent in-flight requests with the same `(sender_id, host_node_id, page_id, btn_id)` cannot be unambiguously correlated from RP-13 alone. The safe default is one in-flight request per such tuple (single-flight), with timeout/release handled locally. Supporting concurrent requests requires an explicit future RFC change and conformance vectors.

## Callback/event path

1. Validate the upstream callback/notification at the gateway. Apply adapter-specific authentication, size limits, rate limits, and schema validation on the IP side.
2. Map external fields to predeclared local dictionary tokens or independently renderable values.
3. Emit one `0x23 WEB_PATCH_EX` per field, targeting the exact `(gateway_host_node_id, page_id, slot_id)`.
4. Ensure the target page is still active and the slot is registered locally. The receiver enforces the host/page lease and template/slot checks.

A `0x23` frame targets a page host, not a requesting sender. A shared gateway-hosted page is therefore visible to clients using that page. For a direct response, the requesting node must host its own inbox page and advertise it with `0x20 WEB_OPEN`; the gateway then routes the result to that node/page. Do not pretend the sender_id in `0x22` changes the target semantics of `0x23`.

## 0x23 eight-byte rule

Each `0x23` carries one independently renderable value of at most eight UTF-8 bytes. It has no chunk index, sequence number, or reassembly mechanism.

- Prefer dictionary tokens that resolve locally to full labels, paragraphs, or status text.
- Otherwise use separate slots for independent fields.
- Never split a long value over repeated updates to the same slot and expect concatenation.
- Out-of-order delivery is safe only when each patch independently sets its own slot.
- Any future fragmentation/reassembly requires an explicit RFC amendment and new vectors.

## Opcode semantics remain unchanged

- `0x11 TABLE_PTR` remains an anchor-table spatial pointer. Do not repurpose it for generic SSE, MQTT, or telemetry events.
- `0x23 WEB_PATCH_EX` is the generic host-attributed UI-state update for this bridge.
- External protocols are not tunnelled over RP-13. Only translated actions, references, and bounded state updates cross the mesh.

## Offline and plaintext behavior

Offline nodes can render cached templates and the latest received state. Fresh external data requires a reachable gateway. RP-13 v1 is plaintext and unauthenticated; do not send secrets or sensitive data. HTTPS/TLS may protect gateway-to-service traffic, but it does not encrypt the RP-13 radio frames.

## Implementation status

`lweb13_gateway.py` implements the static route lookup, RFC-gated action dispatch, gateway-local single-flight correlation, and external-event-to-`0x23` frame mapping. It exposes adapter hooks; concrete production HTTP/MQTT/CoAP clients, callback server deployment, credentials, and live broker/service connections remain to be wired and tested separately.