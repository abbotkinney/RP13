# RP-13 RF Compliance and Live Directory Implementation Notes

Status: design note; not an FCC certification, legal opinion, or verified ESP32 portal implementation.

## Repository state

The current branch has `rp13_lora_bridge.ino`, but does not contain `esp32_portal.ino`. This note records the safe integration requirements rather than pretending the supplied captive-portal sketch has been integrated or tested.

## U.S. 902–928 MHz operation

Do not label a fixed 915 MHz LoRa configuration “100% FCC compliant” from software settings alone.

For 47 CFR §15.247:
- Digitally modulated systems in 902–928 MHz have a minimum 6 dB bandwidth requirement of 500 kHz.
- The digital-modulation conducted-power limit is 1 W, with antenna-gain conditions; the 6 dBi figure is not a universal antenna ceiling.
- Spectral-density, out-of-band, restricted-band, and equipment-authorization requirements also apply.
- Frequency-hopping systems have separate hopping-channel and occupancy rules. A fixed-frequency LoRa system does not become a compliant FHSS system by using a channel list.
- CAD/listen-before-talk, randomized backoff, and an application airtime budget are good coexistence controls, but do not replace the applicable FCC technical requirements.

The proposed 903.0–914.2 MHz eight-channel plan is not adopted as a universal plan here. Use only frequencies, modem settings, antenna configurations, and power levels covered by the specific equipment authorization and applicable rules. Confirm the actual radio module's FCC grant and certified antenna conditions before field use.

References:
- [47 CFR §15.247 (current e-CFR text)](https://www.govinfo.gov/content/pkg/CFR-2025-title47-vol1/xhtml/CFR-2025-title47-vol1-sec15-247.html)
- [47 CFR Part 15](https://www.ecfr.gov/current/title-47/chapter-I/subchapter-A/part-15)

## RF coexistence policy

Recommended implementation controls (not a legal safe harbor):
1. CAD before every RF transmit attempt where supported by the radio and driver.
2. Randomized retry backoff after a busy channel or failed CAD.
3. Per-opcode queue limits: control/action traffic ahead of bulk fax and page patches.
4. Explicit per-node airtime accounting and a conservative configurable transmit budget.
5. Drop or coalesce stale bulk updates rather than allowing an unbounded queue.
6. Never block the Wi-Fi portal or WebSocket event loop with long radio waits; use a nonblocking state machine.
7. Expose frequency, bandwidth, spreading factor, coding rate, configured output power, antenna gain, CAD result, packet count, airtime estimate, and drops in diagnostics.

The current firmware's sample `radio.begin(915.0, 500.0, 7, 5, 0x12, 10)` is an experimental profile only. Verify that the exact module, antenna, and configuration are authorized before transmitting.

## Node ID claims

- Choose a random candidate in 1..65534.
- Listen for HELLO_BEACON claims for a startup observation window (15 seconds can be used as a heuristic).
- If a duplicate is observed, choose another candidate and announce it.
- Treat uptime as a diagnostic hint only. It resets, wraps, and is unauthenticated in plaintext v1; it cannot establish ownership.
- A quiet startup window cannot guarantee uniqueness across disconnected mesh partitions.
- Display collisions and claim changes in telemetry.

## Live directory data model

Use a cache key of `(node_id, page_id)`, with a lease/last-seen timestamp and bounded capacity. Expire stale records. Validate and sanitize slug/slot bytes before rendering HTML or JSON. A directory listing is an observation, not a verified identity or guarantee that the remote page is reachable now.

### Important v1 attribution gap

WEB_OPEN (0x20) contains node_id; WEB_PATCH (0x21) does not. It contains page_id, slot_id, chunk_idx, and nine bytes of value. If two nodes use the same page_id, an RF receiver cannot know which node originated a patch. The supplied sketch's strategy of applying a patch to every cached record with that page_id is incorrect.

Until the protocol defines an unambiguous patch-to-host association (for example, a new versioned opcode or a revised wire contract), implementations must mark such patches ambiguous when more than one candidate host exists. Do not silently assign them to the most recently seen site.

The current RFC was amended to record this limitation and the identity caveats. A future protocol change should be explicit and accompanied by updated vectors, codec, dissector, and conformance tests.

## Integration checklist for a future `esp32_portal.ino`

- Add directory cache and JSON endpoint only after patch attribution is resolved or clearly represented as ambiguous.
- Use JSON escaping for all emitted strings; never concatenate untrusted RF bytes directly into JSON or HTML.
- Apply duplicate suppression to both RF ingress and local-originated TX, but compare all 13 bytes after hash match (hash alone is not identity).
- Ensure relays do not retransmit their own frames indefinitely; retain a bounded cache and document that cache eviction permits a delayed duplicate to recur.
- Keep radio RX/TX scheduling nonblocking and restore RX after every TX result, including errors.
- Add tests for duplicate IDs, duplicate frames, FNV collisions, stale directory expiry, malicious slug bytes, and two hosts reusing a page_id.
- Test with two physical nodes and a spectrum/field measurement setup before calling the RF path operational.


## WEB_PATCH_EX directory and relay implementation requirements

- Directory keys are exactly `(node_id, page_id)`. A 0x23 patch updates only the matching key and slot.
- A 0x21 legacy patch may update a record only if exactly one active host advertises that page_id. Zero or multiple matches are ambiguous; do not mutate any host.
- Relay duplicate caches should store both the FNV-1a hash and the complete 13-byte frame. A hash match is a candidate duplicate only; confirm with `memcmp(cached_frame, packet, RP13_MTU) == 0` before dropping it.
- Apply the same duplicate registration to locally originated transmissions before RF TX so a returning echo is suppressed.
- JSON serialization must escape quotation marks, backslashes, and all control bytes below 0x20. Treat received slug and slot data as untrusted bytes; validate UTF-8 (or replace invalid sequences) and HTML-escape separately when rendering into a page.
- Keep the directory's node/page association explicit; do not infer host identity from page_id or last-seen ordering.
