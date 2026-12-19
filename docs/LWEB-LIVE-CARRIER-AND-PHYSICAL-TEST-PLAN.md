# LWeb live carrier and physical transport acceptance plan

This is an execution checklist, not a claim that live interoperability or RF tests have already passed. The current CI environment does not include RNS/LXMF or physical radio devices.

## A. Two-host Reticulum/LXMF test

### Required equipment and setup

- Two independent Linux hosts with distinct Reticulum identities and persistent storage.
- Matching supported Reticulum and LXMF releases on both hosts.
- One configured RNS interface between hosts (LAN UDP for initial smoke test; then the intended physical or routed interface).
- Distinct RP-13 node IDs, per-node RPJ HMAC keys, and explicit LXMF destination-hash-to-node-ID trust bindings on each host.
- Shared RPJ session secret and persistent session database only where the browser gateway is also under test. Do not share Reticulum private identities between hosts.

### Test sequence

1. Start each RNS instance and confirm identity/destination announcements are visible.
2. Start the LXMF routers and confirm each peer's destination hash resolves through the configured trusted-source registry.
3. Send a signed RPJ envelope directly over LXMF; verify the receiving adapter validates LXMF signature, source binding, RPJ HMAC, expiry, frame origin and duplicate state.
4. Confirm the exact 13-byte RP-13 frame reaches the existing StateEngine once.
5. Repeat with duplicate delivery, invalid source hash, wrong RP-13 node ID, invalid RPJ HMAC, expired envelope and oversized message. All must be rejected without state mutation.
6. Disable the direct path and test the intended propagation/store-and-forward mode. Verify eventual delivery, duplicate suppression and expiry handling.
7. Separately transfer an LWeb Resource over the existing Reticulum Link/Resource adapter. Verify manifest, publisher identity, byte length and content ID before publication.
8. Restart both hosts and confirm persistent identity, destination bindings and replay/idempotency policy behave as documented.

### Evidence to retain

Capture RNS/LXMF versions, interface configuration, source/destination hashes, RP-13 node IDs, frame hashes, adapter logs, delivery receipts, and negative-test outcomes. Never include private identity keys or RPJ HMAC secrets in logs.

## B. Physical radio / LoRa / BLE test

### Preflight

- Identify exact radio hardware, firmware, antenna, region, permitted band, channel plan, power limit and duty-cycle restrictions.
- Confirm both endpoints use compatible modulation and link settings.
- Start in receive-only mode. Confirm the device, serial link, modem and frame decoder before enabling transmit.
- Use shielded/cabled RF test equipment or a suitably controlled test environment where required.

### Test sequence

1. Verify the physical adapter can open, close, recover from disconnect and report link metadata.
2. Receive a known canonical RP-13 test vector and verify byte-for-byte equality.
3. Transmit only after an operator explicitly authorizes the configured legal test channel and power. Use the minimum permitted test power and a short test window.
4. Verify receive/transmit byte counts, RSSI/SNR, airtime, retries, CRC failures, queue bounds and backpressure.
5. Run the same frame through WebSocket, WebRTC, Reticulum/LXMF and radio paths; verify AdapterHub deduplicates identical frames without changing the RP-13 bytes.
6. Verify unauthorized nodes cannot trigger privileged actions or radio transmission merely by being discovered or by opening a DataChannel.
7. Test radio loss, interference, low battery, serial unplug/replug, malformed frames and replay.
8. Confirm that physical transmit permission is a separate host capability and is not granted by browser session issuance or Sentinel discovery alone.

### Safety boundary

Do not transmit until the operator has confirmed the correct regional rules and hardware configuration. The repository cannot infer a legal frequency, power level, antenna or duty cycle for an unknown deployment.

## C. Current evidence status

- RPJ and LXMF adapter unit tests use mocked RNS/LXMF objects.
- RP-13 conformance CI does not substitute for a live Reticulum network.
- Existing LoRa/BLE adapter unit tests do not substitute for physical radios.
- The current development container has neither RNS nor LXMF installed and has no radio hardware attached. A two-host test and physical RF validation therefore remain pending.
