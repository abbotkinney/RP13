# LWeb13 Gateway Translator

## Purpose

A Gateway Translator extends the reach of internet-connected infrastructure to offline RP-13/LWeb13 nodes. It runs on a bridge/gateway with upstream connectivity and behaves as a compressing reverse proxy: fetch remotely, reduce content locally, then publish compact local state. It is not a transparent proxy and does not send remote HTML, CSS, JavaScript, images, or executable page content to offline nodes.

## Authority

- `RFC0001-DRAFT.md` is the sole normative authority for protocol and design rules.
- `vectors.json` is the language-agnostic conformance contract derived from the RFC.
- Python is the first executable reference implementation used to test the RFC and vectors.
- Browser JavaScript and ESP32 firmware are downstream runtime implementations. They must conform to the RFC and shared vectors.

A discovered ambiguity is resolved in the RFC first, then reflected in vectors, Python, and downstream ports.

## Runtime flow

1. **Publish:** Gateway advertises a local page with `0x20 WEB_OPEN`. The template ID is already installed on clients. The six-byte slug is a local route key, never a remote URL.
2. **Input:** User enters a query into a local template slot. A locally declared button emits `0x22 WEB_ACTION` with the page, button ID, sender ID, and bounded arguments.
3. **Fetch:** Gateway validates the page/action and fetches the requested HTTPS/API resource over its own upstream connection.
4. **Reduce:** Gateway extracts only required fields, normalizes values, strips markup and scripts, and maps frequent phrases/statuses/categories to precompiled dictionary tokens.
5. **Publish results:** Gateway emits `0x23 WEB_PATCH_EX` frames to exact host/page/slot targets. Each slot is rendered by the client's preinstalled template and dictionary.

## 0x23 constraints

A 0x23 frame carries exactly one independently renderable value of at most eight bytes. Its target is `(node_id, page_id, slot_id)`. There is no chunk index, sequence number, or reassembly mechanism.

- Do not split a long paragraph across repeated updates to the same slot.
- Prefer local dictionary tokens that expand into complete pre-rendered labels or paragraphs.
- Otherwise place independent fields in separate template slots (for example: slot 2 headline token, slot 3 status token, slot 4 summary token).
- Out-of-order delivery is safe only when each update independently sets its own slot.
- Any future chunking scheme requires an explicit RFC amendment and new golden vectors.

## Offline behavior

Clients can render cached templates and the latest received directory/state without internet. Only the gateway requires upstream connectivity for fresh remote data. The wire protocol does not guarantee delivery, acknowledgements, retries, or queued request completion. Applications must display stale/offline status locally and define any retry policy separately.

## Security and content handling

RP-13 v1 is plaintext and unauthenticated. Do not send secrets or sensitive data. Treat upstream content as untrusted data: enforce response-size/time limits, strip markup and scripts, normalize UTF-8, bound every field, rate-limit actions, and never interpret slot values as HTML or executable code. Dictionary/template identifiers must be provisioned consistently across the deployment.

## Current implementation status

This document specifies the architecture; it does not claim the Gateway Translator is implemented. The existing LWeb13 browser demo is a local software receiver and development bus. Production upstream fetching, gateway action handlers, dictionary provisioning/synchronization, and radio transport remain separate implementation work.
