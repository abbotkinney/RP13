# RP-13 Protocol Change Proposal

Use this template before changing RFC0001-DRAFT.md or implementation behavior.

## Proposal metadata

- Proposal ID: RP13-CHG-____
- Title:
- Author:
- Date:
- Target RFC revision:
- Affected opcode(s), field(s), or profile(s):

## 1. Problem

What limitation, ambiguity, bug, or new requirement are we addressing?

## 2. Proposed behavior

Describe the intended sender and receiver behavior precisely.

- Sender behavior:
- Receiver behavior:
- State changes:
- Rejection behavior:
- Bounds and reserved values:

## 3. Change classification

Choose one:

- [ ] Editorial — no observable protocol behavior changes
- [ ] Compatible extension — existing wire meanings and layouts remain unchanged
- [ ] Behavioral correction — acceptance, parsing, or state behavior changes
- [ ] Breaking change — existing wire meaning, layout, or mandatory behavior changes

Explain the classification:

## 4. Wire contract

For every affected frame, specify:

- Exact frame length:
- Byte offsets:
- Field widths:
- Integer endianness:
- Valid ranges:
- Reserved values:
- Encoding:
- Required preconditions:
- Malformed-input behavior:

Do not leave byte offsets or rejection behavior implicit.

## 5. Compatibility and rollout

- Old sender -> new receiver:
- New sender -> old receiver:
- Unknown extension behavior:
- Mixed-version safety:
- Capability negotiation or out-of-band provisioning:
- Gateway translation, if needed:
- Rollback plan:

## 6. Conformance vectors

List the vectors to add or change in `vectors.json`.

- Valid/minimal:
- Valid/maximum:
- Boundary:
- Malformed:
- Unknown/reserved:
- State transition:
- Compatibility case:

## 7. Implementation impact

- [ ] RFC0001-DRAFT.md amended first
- [ ] vectors.json updated from RFC text
- [ ] Python reference implementation updated
- [ ] JavaScript receiver updated
- [ ] C decoder/dispatch updated
- [ ] ESP32 firmware updated
- [ ] Browser/gateway updated where applicable
- [ ] Tests updated
- [ ] Documentation/changelog updated

## 8. Verification

Record exact commands and results. Separate completed checks from pending checks.

- Python conformance:
- JavaScript conformance:
- C tests:
- Firmware targets:
- Hardware/radio interoperability:

## 9. Decision

- Status: Proposed / Accepted / Rejected / Deferred
- RFC revision or commit:
- Conformance commit:
- Compatibility statement:
- Review notes:
