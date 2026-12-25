> Archive status: Historical adapter proposal; its reverse-pointer header interpretation conflicts with current RFC0001.
> This file is retained for project history and design continuity only. It is not
> a normative protocol specification or evidence of production readiness.

# RP13 → Venice Kernel state-reference adapter

This adapter preserves RP13 v1 semantics. It decodes a 13-byte mode-0x2 reverse-pointer frame using the receiver's shared anchor table, then resolves the frame's `state_id` only through an explicitly provisioned local state registry.

The result is descriptive metadata (machine, resource, state digest, schema version, generation and decoded location). It is **not** an ExecutionTarget, permission, identity proof, or command.

- Unknown state IDs fail closed; no guessing or automatic binding.
- Anchor index and state ID retain their separate meanings.
- RP13's unencrypted/unauthenticated status remains unchanged.
- Phonecian must separately authorize any operation; Kernel must separately construct and verify a compatible adapter.

Run from the repository root:

```sh
python3 -m unittest discover -s tests -v
```
