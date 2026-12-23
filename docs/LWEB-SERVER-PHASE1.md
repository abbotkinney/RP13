# L-Web Server — Phase 1 vertical slice

This entrypoint runs one process in the RP13 repository:

```sh
python lweb_server.py --anchors path/to/anchors.bin --host 127.0.0.1 --port 8099
```

Required environment:

- `RPJ_KEYS_JSON`: JSON object mapping decimal node IDs to per-node HMAC keys encoded as hex. Each key must be at least 32 bytes.
- `LWEB_RESOURCE_SIGNING_SEED_HEX`: exactly 32 bytes of Ed25519 seed material, hex encoded.
- `LWEB_SERVICE_CALLERS_JSON`: JSON object mapping Anycast service IDs to allowed unicast node IDs. Service `0xFF01` is decimal `65281`; for example, `{"65281":[10]}` allows node 10 to invoke the Phase 1 resource-fetch service.

Optional:

- `RPJ_SESSION_SECRET`, `RPJ_JOIN_TOKENS_JSON`, and `RPJ_BROWSER_ORIGINS` configure the existing RPJ browser-session flow.
- `--resource-root` selects the persistent SQLite/object-store directory.
- `--game-profile` selects the profile JSON resource to publish.
- `--nozzle-off` activates the Nozzle master off switch; data ingress and egress are denied.

## Vertical slice

1. `POST /v1/frames` accepts the existing RPJ/1 envelope containing a canonical 13-byte RP13 frame.
2. RPJ/1 verifies the per-node HMAC and binds the frame origin to the authenticated node ID.
3. The frame enters `UnifiedRP13Engine`; the WEB_ACTION sender ID must match the authenticated peer.
4. The active page template selects `anycast-action-v1`. The first two argument bytes select the local Phase 1 test service `0xFF01`; this is not a global service-registry assignment. The remaining six bytes are the bounded service argument.
5. The engine dispatches the admitted action to the LSI-1 service manager. The Phase 1 descriptor contains one service and one method.
6. The service resolves `lweb://games/profile-v1.json` through `LWebResourceEngine` and `LWebResourceLibrary`.
7. The response carries the resource body and a Phonecian Ed25519 resource-manifest signature. The existing Phonecian signature profile binds RID, CID, size, revision, lease duration, and the local-object-store locator. The LWeb media-type hint and other LWeb-only display metadata are not claimed to be signed.
8. Nozzle v2 accounts pre-authentication shared ingress, authenticated per-node ingress/egress frames and bytes, and all HTTP responses. Its initial budgets are local Phase 1 defaults, not normative protocol quotas; counters are process-local and reset on restart. Relay accounting accepts the original sender identity so relayed bytes are charged to that sender.

The Anycast action profile is implemented against the vendored RP13E `ANYCAST-ACTION-V1` specification and `vectors_anycast_0x22.json`. No RP13 frame length or opcode assignment changes.

## Scope and verification

The localhost integration test starts the HTTP server, submits an authenticated WEB_OPEN and 13-byte Anycast WEB_ACTION from two authenticated nodes, verifies the signed resource response, and checks Nozzle counters. This is software/localhost verification; it is not a physical-link or hardware test.

The server uses RPJ/1 HMAC for frame ingress authentication. Ed25519 is used for the signed resource manifest. These are distinct trust operations.

Section 12 remains frozen until the Phase 2 physical-link gate passes.

## NixOS microVM evaluation

The repository now contains a pinned NixOS/microvm.nix flake. CI builds the NixOS system closure and the microVM runner on every push and pull request. The VM service remains stopped until `/etc/lweb/secrets.env` is provisioned; it must contain the RPJ node keyring, the Ed25519 resource-signing seed, and the explicit Anycast caller allowlist. This is an image/runner build check, not a boot or hardware test.

## HELLO_ECHO / Codex boundary

Codex byte `0x4D` is assigned exclusively to `mnp/1` semantic import. No signed `HELLO_ECHO` opcode or Codex profile is assigned; HELLO_ECHO remains held for RFC-owner review. The Phase 1 server does not implement it. CI checks the vendored Codex registry so this value cannot be reused accidentally.
