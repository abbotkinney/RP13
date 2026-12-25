# Archived experimental vector artifacts

- `reverse_pointer_v1.json` belongs to the historical kernel-reference adapter proposal. Its frame header interpretation conflicts with current RFC0001; do not treat it as a current RP13 v1 vector.
- `rp13e-v2-vectors.json` belongs to the experimental RP13E-v2 proposal. Its 24-bit authentication tag is not a production security margin.

The JSON files are kept byte-valid so tooling can parse them. Their non-normative status is recorded here rather than prepended to the JSON payload.
