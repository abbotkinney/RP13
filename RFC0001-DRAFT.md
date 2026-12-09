# RFC0001-DRAFT — RP-13 & LWeb13 Unified Wire Contract

Network Working Group — RP-13 Authors — Experimental Draft

## 1. Status and scope

This document defines the canonical v1 wire contract for RP-13 and LWeb13. It supersedes the prototype high-nibble mode / low-nibble node header. RP-13 is a reverse-pointer protocol: nodes exchange compact binary references and state, not chat messages. User interfaces, labels, templates, icons, and symbol dictionaries are resolved locally.

## 2. Universal frame

Every v1 frame is exactly 13 octets. Byte 0 is `[version:2 | opcode:6]`; bytes 1–12 are opcode-specific. All multibyte integers are big-endian.

- bits 7..6: version. `00` = v1 plaintext, exactly 13 bytes. `01` is reserved for a separately specified RP-13E v2 profile. `10` and `11` are reserved.
- bits 5..0: opcode, 0x00..0x3F.
- v1 receivers silently discard frames with version != 0, unknown opcodes, or length != 13.

Opcode ranges: 0x00..0x0F Core Mesh & Discovery; 0x10..0x1F RP-13 Spatial & Scanline; 0x20..0x2F LWeb13; 0x30..0x3F experimental/local extensions.

## 3. Opcode registry

### Core (0x00..0x0F)

**0x01 HELLO_BEACON** — bytes 1..2 node_id u16 (0x0001..0xFFFE; 0 and 0xFFFF reserved); bytes 3..4 caps_mask u16 (GPS=1, TABLE=2, FAX=4, WEB=8, RELAY=16); bytes 5..8 table_hash u32; bytes 9..12 uptime_s u32.

### RP-13 (0x10..0x1F)

**0x10 KEYFRAME_GPS** — bytes 1..2 node_id u16; bytes 3..6 lat_e7 i32; bytes 7..10 lon_e7 i32; bytes 11..12 tick u16. Coordinates are WGS84 degrees × 10^7.

**0x11 TABLE_PTR** — bytes 1..2 anchor_idx u16; bytes 3..4 dx_i16 (longitude delta in 1e-7 degree units); bytes 5..6 dy_i16 (latitude delta in 1e-7 degree units); bytes 7..8 state_id u16; bytes 9..12 aux[4]. The pointer is resolved only against the exact advertised local table hash and peer context.

**0x12 FAX_DELTA** — bytes 1..2 row_y u16; bytes 3..12 xor_mask[10], 80 pixels MSB-first. Apply XOR to a shared baseline. Loss can desynchronize the framebuffer; refresh/resync is required.

### LWeb13 (0x20..0x2F)

**0x20 WEB_OPEN** — byte 1 page_id u8; byte 2 tpl_id u8; bytes 3..4 origin node_id u16; byte 5 theme; byte 6 flags; bytes 7..12 slug_short[6], zero-padded ASCII route key. This is a local template key, not a URL transfer.

**0x21 WEB_PATCH** — byte 1 page_id; byte 2 slot_id; byte 3 chunk_idx; bytes 4..12 utf8_bytes[9]. This legacy-compatible field is a bounded slot-value fragment, not a chat channel. Implementations prioritizing pointer-only operation SHOULD reserve slot values as compact dictionary tokens and MUST NOT use it for free-form conversation. Render as text, never HTML.

**0x22 WEB_ACTION** — byte 1 page_id; byte 2 btn_id; bytes 3..4 sender_id u16; bytes 5..12 arg_bytes[8]. Action IDs and arguments are locally declared; do not interpret arbitrary bytes as executable code.\n\n**0x23 WEB_PATCH_EX** — bytes 1..2 host node_id u16 (1..65534); byte 3 page_id u8 (1..255); byte 4 slot_id u8 (1..255); bytes 5..12 utf8_bytes[8], an independently renderable, zero-padded UTF-8 value of at most eight bytes or a compact local dictionary token. The composite target is exactly (node_id, page_id, slot_id). This opcode retains version 0 and the 13-byte frame size. Receivers MUST apply the patch only to the matching (node_id, page_id) directory entry and locally registered slot. The opcode has no chunk index, sequence number, or reassembly semantics. Receivers MUST NOT concatenate repeated updates to the same slot as an implied multi-packet value. Longer content MUST be represented using local dictionary/template tokens or independently meaningful values in separate slots. Any future fragmentation/reassembly mechanism requires an explicit RFC amendment and conformance vectors; it MUST NOT be inferred from this opcode.

## 4. Canonical anchor-table hash

table_hash is IEEE CRC-32 (CRC-32/ISO-HDLC, polynomial reflected 0xEDB88320, init/final XOR 0xFFFFFFFF; Python zlib.crc32) over raw anchors.bin bytes. Each anchor is exactly 8 bytes: signed i32 big-endian lat_e7 followed by signed i32 big-endian lon_e7, in canonical table order. A receiver MUST NOT apply TABLE_PTR for a peer whose advertised table_hash differs from its local hash. CRC-32 detects accidental table mismatch; it is not authentication.

## 5. Transport

UDP: one 13-byte datagram per frame, default demo port 9150. WebSocket: one binary message per frame. Serial: byte stream requires explicit framing/resynchronization; a raw read is not guaranteed to return 13 bytes. LoRa: one application frame per packet where supported; verify modem limits, airtime, regional rules, and hardware configuration.

### Regional PHY profiles (examples, not universal defaults)

- `PHY_PROFILE_US915_FAST`: example North American profile using 915 MHz, 500 kHz bandwidth, SF7, CR 4/5, sync word 0x12. Frequency, EIRP, channel plan, dwell/airtime and device certification must be checked for the actual device and applicable FCC rules. This label is not a blanket compliance claim.
- `PHY_PROFILE_EU868_STD`: example EU868 profile using 868.1 MHz, 125 kHz bandwidth, SF7, CR 4/5, sync word 0x12. Duty-cycle, sub-band, power and listen-before-talk requirements vary by sub-band and equipment.
- AU915 and other regions require their own validated configuration. Never transmit using a profile outside its permitted region.

## 6. Open mesh, identity and security

node_id is a 16-bit protocol identifier in HELLO and KEYFRAME, not cryptographic identity. Deployments must manage uniqueness and collisions. Other opcodes without node_id rely on transport/peer context and peer-table association; transports that cannot identify a sender need a documented link-layer envelope or deployment constraint.

v1 is plaintext, unauthenticated, and has no integrity, replay protection, ACKs, or retransmission. Do not send secrets or sensitive coordinates. Version 1 RP-13E is reserved only; its 19-byte format, key exchange, nonce, authentication tag, and downgrade behavior are NOT specified here. V1 nodes drop ver != 0.

## 7. Conformance

Golden vectors are in `vectors.json`. Run `python3 test_conformance.py`. A passing software test does not certify radio compliance or physical interoperability.


## 8. RF operation and U.S. Part 15 deployment notes (informative, not certification)

RP-13 defines packets; it does not certify a radio implementation or authorize a frequency, power level, antenna, or duty cycle. A U.S. deployment in 902–928 MHz must select and validate an applicable FCC equipment-authorization path (for example, 47 CFR §15.247 digital modulation or frequency hopping, where the actual modem and emission meet that rule). Do not infer compliance merely from setting a 500 kHz LoRa bandwidth or selecting 915 MHz.

For §15.247 digital modulation, the rule specifies a minimum 6 dB bandwidth of 500 kHz, a maximum conducted output power of 1 W, and antenna-gain conditions including reduction above 6 dBi, alongside spectral-density and out-of-band-emission requirements. The rule's frequency-hopping requirements are separate and include channel-count and occupancy limits. A fixed-frequency LoRa configuration is not made compliant by an informal channel plan or by adding listen-before-talk.

The often-repeated 903.0–914.2 MHz eight-channel list is not adopted as a universal RP-13 channel plan. Regional plans, equipment authorization, actual occupied bandwidth, conducted power, antenna gain, emissions, and applicable rule sections must be checked for the exact device. CAD/LBT, randomized backoff, and an application airtime budget are useful coexistence controls, but do not substitute for FCC compliance and are not, by themselves, a blanket §15.247 requirement.

No RP-13 firmware setting or this draft should be described as “100% legal” or FCC-certified without the applicable grant and engineering measurements. Part 15 operation is also subject to the general condition that the device must not cause harmful interference and must accept interference received.

## 9. Node identity and directory limitations

A node SHOULD choose a nonzero, non-broadcast 16-bit node ID, listen for existing HELLO_BEACON claims during startup, and retry with a new locally generated candidate if a conflict is observed. A 15-second quiet window is a heuristic only: it cannot prove uniqueness in a partitioned or intermittently connected mesh.

The proposed uptime-based tie-break is not authoritative. Uptime resets on reboot, wraps, and can be forged in unauthenticated v1 frames. Implementations MAY use it as a temporary collision hint, but MUST NOT treat it as a durable ownership proof. Compound page identity remains (node_id, page_id, slug).

**Legacy WEB_PATCH attribution rule:** WEB_PATCH (0x21) carries no node_id. A receiver MAY apply it only when exactly one active directory host advertises that page_id. With zero matches or more than one match, it MUST mark the patch unassociated/ambiguous or drop it; it MUST NOT mutate every matching host.\n\n**Host-attributed WEB_PATCH_EX:** New implementations SHOULD use 0x23, which explicitly carries (node_id, page_id, slot_id). This resolves cross-host page_id ambiguity without changing ver=0, frame length, or the existing 0x21 layout and vectors. Legacy receivers that do not recognize 0x23 will ignore it as an unknown opcode; upgraded receivers can interoperate with legacy senders under the single-host rule.

A local directory cache SHOULD expire entries after a configurable lease (for example, several missed beacon intervals), sanitize slug and slot bytes before JSON/HTML rendering, and expose only entries observed over the local radio. Directory entries are observations, not verified identities or proof of reachability.

## 10. Receiver State Engine & Admission Pipeline (Normative)

Because v1.0 frames are stateless, unauthenticated 13-byte datagrams, receiver implementations MUST treat local memory (`peer_table`, `ANCHOR_TABLE`, `framebuffer`, and `web_directory`) as protected state. A received frame MAY mutate local state ONLY after clearing three sequential admission gates: **Identity**, **Prerequisites**, and **Lease**.

### 10.1 The Three-Gate Admission Rule

1. **Gate 1 — Identity & Unambiguous Attribution:**
   - Reserved node IDs (`0x0000` and `0xFFFF`) MUST be rejected wherever a node identity is carried, including `0x22 WEB_ACTION`'s `sender_id`.
   - Frames carrying explicit host IDs (`0x01 HELLO_BEACON`, `0x10 KEYFRAME_GPS`, `0x20 WEB_OPEN`, `0x23 WEB_PATCH_EX`) bind directly to `node_id`.
   - `0x21 WEB_PATCH` (which omits `node_id`) MUST pass Gate 1 ONLY when **exactly one** non-expired `(node_id, page_id)` directory record exists for `page_id`. With `0` or `>1` matching hosts, the receiver MUST reject the frame as ambiguous. Expired records MUST NOT contribute to this active-host count.
   - Frames without an inline `node_id` (`0x11 TABLE_PTR`, `0x12 FAX_DELTA`) MUST pass Gate 1 ONLY when bound to an unambiguous active peer/link context.

2. **Gate 2 — Prerequisite & Bounds Verification:**
   - `0x11 TABLE_PTR` MUST be rejected unless the bound peer has an active `0x01 HELLO_BEACON` lease whose `table_hash` equals the receiver's local `CRC-32(anchors.bin)` (`table_hash != 0`) AND `anchor_idx < len(ANCHOR_TABLE)`.
   - `0x12 FAX_DELTA` MUST be rejected unless `row_y < FB_HEIGHT` and an active framebuffer baseline exists for that peer context.
   - `0x20`, `0x21`, `0x22`, and `0x23` MUST be rejected if `page_id == 0` or (for patches/actions) `slot_id == 0` / `btn_id == 0`. `0x22 WEB_ACTION` MUST also reject reserved `sender_id` values (`0x0000` and `0xFFFF`).

3. **Gate 3 — Lease Creation, Renewal & Expiry:**
   - State-establishing frames (`0x01`, `0x10`, `0x20`) MUST create or renew their peer/directory lease (`expires_at = now + TTL_MS`, e.g., `45,000 ms` for peer beacons and `60,000 ms` for directory entries). `0x23 WEB_PATCH_EX` MAY renew an existing `(node_id, page_id)` directory lease after resolving its locally registered template and slot, but MUST NOT create a new directory record because it carries no `tpl_id`; a page record is established by `0x20 WEB_OPEN`.
   - State-mutating delta frames (`0x11`, `0x12`, `0x21`) MUST NOT create new peer or directory records and MUST be rejected if the target lease has already expired. `0x22 WEB_ACTION` MUST resolve exactly one active page directory record and a locally registered action; absent/expired page leases return `DROP_EXPIRED_LEASE`, while multiple active page owners return `DROP_AMBIGUOUS_HOST`. Actions do not renew the page lease.
   - Receivers MUST purge expired peer and directory leases prior to serving `/directory.json`, evaluating Gate 1 host counts, or rendering UI views.

### 10.2 Canonical `ApplyResult` Invariants

Conformant receiver state engines SHOULD classify every processed frame into one of the following deterministic outcomes for diagnostics and conformance testing:

| Outcome Code | Meaning | Mutates State? |
| :--- | :--- | :--- |
| `APPLIED` | Frame cleared Frame Validation + Gates 1, 2, and 3 | **Yes** |
| `DROP_MALFORMED` | `len != 13`, `ver != 0`, or unknown opcode | No |
| `DROP_BAD_ID` | Reserved `node_id`/`sender_id` (`0x0000`/`0xFFFF`) or zero `page_id`/`slot_id`/`btn_id` | No |
| `DROP_AMBIGUOUS_HOST` | `0x21` matched `0` or `>1` active hosts; `0x22` matched multiple active page owners; or `0x11`/`0x12` lacked peer binding | No |
| `DROP_PREREQ_MISMATCH` | Hash/baseline mismatch, missing page/template/slot/action prerequisite, or unknown page target | No |
| `DROP_OUT_OF_BOUNDS` | `anchor_idx >= N` or `row_y >= FB_HEIGHT` | No |
| `DROP_EXPIRED_LEASE` | A previously established target peer or directory lease expired prior to arrival | No |


## 11. Gateway Translator and Internet Bridging (Informative Architecture; Normative Frame Constraints)

A Gateway Translator is an application-layer adapter on a node that has an available upstream connection. It may fetch HTTPS pages, APIs, search results, feeds, or other remote resources and publish a reduced local representation through LWeb13. The gateway is a compressing reverse proxy, not a transparent browser proxy: remote HTML, CSS, JavaScript, images, cookies, and arbitrary page execution are not transported to offline nodes.

The gateway performs expensive work before transmission:
- Fetch remote resources over the gateway's own IP connection.
- Extract bounded fields, normalize text, map common values to precompiled local dictionary tokens, and select a locally installed template (tpl_id).
- Publish or refresh a directory page with 0x20 WEB_OPEN.
- Receive locally declared 0x22 WEB_ACTION requests and perform only the action registered for that page/button.
- Return results as independent 0x23 WEB_PATCH_EX updates to predeclared slots.

### 11.4 External protocol adapters and static routing

A deployment MAY configure a gateway-local static route table keyed by (host_node_id, page_id, btn_id). The host component is required: page_id is not globally unique. A route maps the resolved action to an external adapter and destination, such as an HTTPS webhook/REST endpoint, MQTT topic, CoAP resource, SSE/WebSocket subscription, RSS feed, or ActivityPub source. These are gateway-side IP protocols only; their URLs, credentials, topics, headers, JSON bodies, and transport handshakes MUST NOT be placed in RP-13 frames.

The gateway MUST first pass each 0x22 frame through the Section 10 admission rules and resolve its unique active page host and locally registered button. Only then may it consult the static route table. The eight arg_bytes are bounded opaque input and MUST be validated against the route's local argument schema before external dispatch.

External notifications MAY be translated into one or more independent 0x23 updates. MQTT topic changes, CoAP responses/OBSERVE notifications, webhook callbacks, SSE/WebSocket events, and normalized feed entries can update predeclared page slots. 0x11 TABLE_PTR retains its anchor-table spatial semantics and MUST NOT be repurposed as a generic event or telemetry opcode.

### 11.5 Asynchronous callback correlation

The 0x22 layout contains no unique request identifier. A gateway MAY generate an external correlation token and retain it in gateway-local pending state, but MUST NOT claim that token is carried by RP-13 v1. Concurrent requests sharing the same (sender_id, host_node_id, page_id, btn_id) cannot be uniquely distinguished from v1 frame contents alone. A conforming gateway SHOULD enforce single-flight for that tuple or use an application-defined serialization policy. Concurrent disambiguation on the wire requires an explicit RFC amendment and conformance vectors.

A 0x23 update targets the hosting (node_id, page_id), not the 0x22 sender_id. A shared gateway-hosted page therefore receives shared updates. A direct requester-specific response requires a separately advertised inbox page hosted by that requester; the gateway can then target that exact inbox host/page.

### 11.1 Request and response flow

A typical search/feed page may use tpl_id=0x10 where that template is preinstalled locally. A gateway may advertise a page using 0x20 WEB_OPEN; the six-byte slug is a short local route key, not a URL. A user query is entered into a local input slot and the locally declared Fetch button emits 0x22 WEB_ACTION. The gateway validates the page, sender context, button ID, and bounded arguments before making an upstream request. The gateway then returns independently renderable result fields using 0x23 WEB_PATCH_EX.

The example page_id=1, tpl_id=0x10, slug web and button ID 1 are deployment conventions, not globally assigned identifiers. Templates, slot IDs, button IDs, dictionary tables, and token meanings MUST be provisioned consistently by the deployment.

### 11.2 Eight-byte slot rule

Every 0x23 update carries at most eight value bytes and targets exactly one (node_id, page_id, slot_id). Each update MUST be sufficient to update its own slot without relying on arrival order or prior fragments. For example, a template may reserve slot 2 for a short headline token, slot 3 for a status value, and slot 4 for a summary token. The receiver resolves dictionary tokens locally. A long paragraph MUST NOT be split across repeated patches to one slot under the current protocol because there is no chunk index or reassembly state.

Gateways SHOULD prefer precompiled dictionary tokens and short enumerated values over raw text. A token can resolve to a complete locally stored label, status, or paragraph. Gateways SHOULD use separate slots for independent fields and MUST stay within the slot/action definitions installed for the template. Unknown tokens or unsupported template/slot combinations MUST NOT cause arbitrary HTML execution; slot content is data rendered through the local template.

### 11.3 Offline behavior and transport

An offline node can browse cached templates and previously received directory/state information without upstream internet access. Only the gateway needs connectivity to fetch new remote information. Requests made while no gateway is reachable may be queued only if the application explicitly defines that behavior; the wire protocol does not guarantee delivery, acknowledgements, or eventual completion.

Gateway output may be carried over the existing 13-byte frame transports, including local UDP/WebSocket development transports or LoRa where the deployment's radio profile permits. A gateway MUST NOT enlarge the v1 frame, overload registered fields, or treat ordinary IP payloads as RP-13 frames. The gateway is responsible for upstream rate limits, response filtering, stale-result policy, and preventing remote content from becoming executable markup on receiving nodes.

## 12. Compact Runtime Profiles

### 12.3 Versioned 0x23 atom payload and RPAT dictionary

This optional profile changes only the interpretation of the existing eight-byte value field in 0x23 WEB_PATCH_EX. It does not change the 13-byte frame, opcode, offsets, host/page/slot target, or lease behavior.

A receiver MUST select the slot encoding from its locally installed template. For a slot configured as `atom-sentinel-v1`:
- If value byte 0 is `0xFF`, the payload is atom mode: byte 0 sentinel; byte 1 dictionary version; bytes 2..3 atom_0 u16 big-endian; bytes 4..5 atom_1 u16 big-endian; bytes 6..7 atom_2 u16 big-endian.
- Atom ID 0 is padding. One to three nonzero atom IDs are allowed. Once a zero ID occurs, all later IDs MUST be zero. At least one atom ID MUST be nonzero.
- The dictionary version MUST exactly match the locally installed dictionary version. Unknown IDs, noncanonical padding, or a version mismatch MUST fail as a local prerequisite mismatch; partial expansion MUST NOT be rendered.
- If byte 0 is not `0xFF`, the eight bytes retain the bounded, zero-padded UTF-8 interpretation. The non-sentinel payload MUST be valid UTF-8 after removing bytes from the first zero byte onward. Existing valid UTF-8 literal payloads are unchanged.

The canonical `atoms.bin` format is:
- 12-byte header: magic `RPAT` (4 bytes), dict_version u8 (nonzero), reserved u8 (MUST be zero), entry_count u16 big-endian, dict_crc32 u32 big-endian.
- Offset table: exactly entry_count records, each offset u16 big-endian and length u16 big-endian. Atom IDs are dense and assigned by table order starting at 1; ID 0 is reserved for padding. Offsets are relative to the string pool.
- String pool: concatenated strict UTF-8 atom strings, each nonempty. Entries MUST be packed in ID order without gaps or overlap. Pool size and each offset/length MUST fit u16.
- dict_crc32 is CRC-32/ISO-HDLC (IEEE) over the complete offset table followed by the complete string pool, excluding the 12-byte header.

A compiler MUST produce deterministic IDs from deterministic input order and MUST reject invalid entries. A receiver MUST validate magic, version, reserved byte, CRC, table bounds, UTF-8, dense offsets, and absence of trailing/unindexed pool data before accepting the dictionary. The dictionary is provisioned out-of-band; its version is a compact compatibility guard, not a globally unique identity. Deployments SHOULD distribute a SHA-256 digest through their provisioning channel to distinguish dictionaries that reuse a version number.

The atom sentinel is interpreted only for template slots explicitly configured as `atom-sentinel-v1`. For ordinary UTF-8 slots, `0xFF` is invalid UTF-8 and MUST be rejected as malformed slot content, not interpreted as atom mode. Atom expansion produces data for the local template; it MUST NOT execute markup, scripts, or code.

### 12.4 Versioned atom-bundle-64x-v1 payload

This optional, locally provisioned slot profile defines a second interpretation of the existing eight-byte value field in `0x23 WEB_PATCH_EX`. It does not change the 13-byte frame, opcode, target fields, or lease behavior. It MUST be selected by the receiving template's explicit slot-encoding declaration `atom-bundle-64x-v1`; it MUST NOT be inferred from payload contents alone.

For a slot configured as `atom-bundle-64x-v1`, the eight-byte value is:

| Payload bytes | Field | Encoding |
|---|---|---|
| 0 | sentinel | MUST equal `0xFF` |
| 1 | dict_version | u8, nonzero |
| 2..7 | packed48 | unsigned 48-bit big-endian integer |

The 48-bit integer is laid out from most-significant to least-significant bit as:

```text
variant_64[6] | atom_0[14] | atom_1[14] | atom_2[14]
bits 47..42     41..28      27..14      13..0
```

The decoder MUST extract:
- `variant_64 = (packed48 >> 42) & 0x3F`;
- `atom_0 = (packed48 >> 28) & 0x3FFF`;
- `atom_1 = (packed48 >> 14) & 0x3FFF`;
- `atom_2 = packed48 & 0x3FFF`.

Atom IDs are 14-bit unsigned values. ID 0 is reserved for padding; valid IDs are 1..16383. A dictionary used by this profile MUST contain no more than 16383 entries, and all referenced IDs MUST exist in that dictionary. `atom_0` MUST be nonzero. Once a zero ID occurs, all later atom IDs MUST be zero. A nonzero ID following a zero ID, three zero IDs, or an unknown ID MUST be rejected as `DROP_PREREQ_MISMATCH`.

The payload dictionary version MUST be nonzero, MUST equal the installed dictionary version, and MUST be at least the minimum dictionary version declared by the locally provisioned profile. A missing dictionary, unsupported profile, version mismatch, or unknown required atom MUST be rejected as `DROP_PREREQ_MISMATCH`.

The dictionary container remains the RPAT format defined in Section 12.3. Its 16-bit entry-count field is unchanged; the 16383-entry maximum is an additional constraint for a dictionary provisioned for `atom-bundle-64x-v1`. The dictionary is provisioned out-of-band. A sender MUST NOT assume that a receiver supports this profile based only on its support for `atom-sentinel-v1`.

#### Local expansion table

The six-bit `variant_64` is an index from 0 through 63 into a deterministic, profile-local expansion table containing exactly 64 defined entries. Each entry maps the ordered tuple of one to three resolved atom strings to a finite list of local slot updates. The table, its content/version identity, target template, and allowed slot declarations MUST be provisioned locally before the session. The table MUST NOT be transmitted in the frame.

Expansion MUST be deterministic: it MUST NOT depend on wall-clock time, random values, packet-arrival cadence, hidden mutable state, or unspecified implementation behavior. Profile authors MUST define the exact mapping for every variant value 0..63 and every accepted token tuple (or define a deterministic rejection for unsupported tuples). A profile MUST identify the expansion table/version and the required dictionary ID and minimum dictionary version.

#### Atomic application

After the RP-13 frame has passed Identity, Prerequisites/Bounds, and Lease admission, the local application MUST:
1. Validate the sentinel, dictionary version, all three atom IDs, canonical padding, and every referenced dictionary entry.
2. Resolve the selected variant and ordered token tuple against the installed 64-entry expansion table.
3. Stage the complete set of resulting slot updates without mutating page state.
4. Validate every target slot against the active template's declared slots and validate every value against that slot's local bounds/type constraints.
5. Commit all staged updates as one atomic operation only after every validation succeeds.

If any stage fails, the receiver MUST reject the application update as `DROP_PREREQ_MISMATCH` and MUST leave all page slots unchanged. Partial application is forbidden. A profile MUST bound the maximum number and size of local slot updates produced by one expansion.

#### Slot-profile isolation and compatibility

The slot encoding is selected from the receiver's locally installed template. A slot configured as `atom-sentinel-v1` MUST continue to use the Section 12.3 16-bit atom-ID layout. A slot configured as `atom-bundle-64x-v1` MUST use this Section 12.4 layout. An ordinary UTF-8 slot MUST NOT interpret `0xFF` as either atom format; invalid UTF-8 MUST be rejected as `DROP_MALFORMED`.

A node lacking the required profile, dictionary, or expansion table MUST NOT apply the update. It MUST reject a required update as `DROP_PREREQ_MISMATCH`; it MUST NOT guess another encoding or reinterpret the bytes as legacy atoms. Deployment selection is out-of-band through matching template/profile provisioning. Mixed deployments MUST use distinct configured slots/templates or a gateway translation; senders MUST NOT send this encoding to peers provisioned only for another slot encoding.

This extension is compatible at the frame/opcode level but is not automatically interoperable with old atom-sentinel receivers. It adds no opcode, frame length, sequence number, fragmentation, or reassembly behavior. RP-13 v1 remains plaintext and unauthenticated; the three admission gates remain mandatory.

## 13. Protocol evolution and RFC change control

This section defines how this specification and the RP-13 protocol evolve. An implementation MUST follow this section when proposing or adopting a wire-contract change.

### 13.1 Authority and required artifacts

RFC0001-DRAFT.md is the normative protocol authority. Implementations, examples, gateway configuration, and tests are subordinate to it. The conformance artifacts have the following roles:

1. This RFC defines the normative wire format, state transitions, rejection behavior, and compatibility requirements.
2. `vectors.json` defines language-independent input/output examples derived from this RFC. It MUST NOT introduce behavior absent from this RFC.
3. The Python receiver is the executable reference implementation used to test the RFC against the vectors.
4. JavaScript, C, ESP32, browser, and other ports MUST conform to the RFC and shared vectors.
5. Unit tests and firmware builds verify implementations; a passing test MUST NOT legitimize behavior that conflicts with the RFC.

When a discrepancy is found, the RFC MUST be resolved first. The vectors and implementations MUST then be updated to match the resolved normative text.

### 13.2 Change classes

Every proposed change MUST be classified before implementation:

- **Editorial:** wording, examples, or clarifications that do not change observable wire behavior, state transitions, or acceptance/rejection rules.
- **Compatible extension:** adds a separately identifiable opcode, optional profile, dictionary entry set, or capability without changing the meaning or layout of an existing frame. Existing receivers can continue to ignore or reject the unknown extension safely.
- **Behavioral correction:** clarifies or corrects existing behavior. If any conforming receiver could accept, reject, parse, or apply a frame differently after the change, it is a protocol change and MUST include updated vectors and a compatibility analysis.
- **Breaking change:** changes an existing field's meaning, frame length/layout, mandatory receiver behavior, or state semantics such that old and new implementations can disagree. It MUST NOT be silently introduced under the existing wire version.

### 13.3 Wire-version and opcode rules

The current RP-13 v1 frame remains exactly 13 octets with version bits `00`. A compatible extension MUST preserve all existing opcode layouts and meanings. It SHOULD use an unassigned opcode or an explicitly selected local profile and MUST define how an older receiver behaves when it encounters the extension.

An assigned opcode or field MUST NOT be repurposed merely because an implementation does not currently use it. Reserved opcode values remain reserved until assigned by an RFC amendment. In particular, 0x11 TABLE_PTR retains its spatial anchor-table pointer meaning.

The version-bit value `01` is reserved for the separately specified RP-13E encrypted profile described in Section 2; it MUST NOT be reused as a general-purpose breaking-version marker. Values `10` and `11` remain reserved. Any future incompatible wire generation requires an explicit version assignment and complete framing/transition specification before implementation. Until that specification exists, v1 receivers continue to discard nonzero-version frames.

### 13.4 Compatibility and rollout requirements

Every proposal MUST state:
- whether old senders can communicate with new receivers;
- whether new senders can communicate with old receivers;
- what an old receiver does with the new frame/profile;
- whether mixed-version deployments are safe;
- what provisioning or dictionary/template update is required;
- whether a gateway must translate between profiles;
- whether rollback to the previous implementation remains possible.

Optional profiles MUST be selected through an explicit, locally provisioned or protocol-advertised capability. A sender MUST NOT assume that a peer supports an optional profile merely because the sender supports it. Where the existing beacon or opcode does not carry enough information to negotiate a profile, the RFC amendment MUST specify an out-of-band provisioning rule or define a new negotiation mechanism; implementations MUST NOT invent one.

### 13.5 Required amendment sequence

A protocol change is not ready for adoption until the following sequence is complete:

1. Open a change proposal describing the problem, intended behavior, alternatives, and change class.
2. Amend this RFC first, including exact byte offsets, integer endianness, bounds, reserved values, sender/receiver behavior, malformed-input behavior, and compatibility/rollout rules.
3. Add or update shared vectors in `vectors.json` for valid frames, boundary cases, malformed frames, unknown/reserved values, and state outcomes. Include cross-language vectors where relevant.
4. Update the Python reference implementation to satisfy the RFC and vectors.
5. Update every maintained port (including JavaScript and C/ESP32) to the same contract.
6. Run the full conformance suite and all relevant firmware builds. Record failures; do not waive a mismatch by changing only a test expectation.
7. Update the changelog and publish the RFC revision with its commit identifier and compatibility statement.

The change MUST remain marked draft/proposed until its required artifacts and verification are complete. A code change alone does not amend the protocol. A merged RFC amendment without matching vectors and implementation conformance is not a completed protocol release.

### 13.6 Revision identifiers

Each published amendment MUST record the RFC revision, date, change summary, affected opcodes/profiles, compatibility class, and conformance commit. The document filename and RFC number remain stable for compatible amendments to this experimental specification. A separately numbered RFC or explicitly assigned wire generation SHOULD be used when the scope becomes a distinct protocol generation or the existing document can no longer describe the compatibility boundary clearly.
