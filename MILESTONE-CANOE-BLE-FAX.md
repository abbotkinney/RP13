# Canoe native BLE fax milestone

- Canoe PWA is installable with 192px and 512px PNG icons, three persistent skins, offline caching, and a receiver CID verification control.
- Android LWeb host health is at loopback port 8765. Native BLE frame egress is provided by a loopback-only HTTP bridge on port 8766.
- BLE GATT egress uses a bounded per-peer FIFO, sequential writes, and exposes queued, in-flight, successful, and failed write counts.
- Incoming BLE frames are serialized and attributed to the peer ID learned from HELLO. The Android host uses FaxTransferCollector and StatelessFaxResourceBridge to publish a complete 80x60 fax only after all 60 unique rows arrive.
- The published receiver resource is lweb://venice/fax/{sender-node-id}/latest.bin. Canoe verifies its CID against the SHA-256 of the local 600-byte framebuffer over the private Tailscale network.
- Desktop LoRa uses a separate JSON status socket and a bounded per-peer stop-and-wait queue; the RP13 binary socket remains binary-only.
- Durable digital fax custody, Ed25519 receiver receipts, Group 4 TIFF output, and the PSTN decoded-frame ingress adapter are integrated. Optional runtime dependencies are in requirements-fax.txt.
- Scene96 is a local 96-frame animation renderer; RF video-fax transport is not implemented yet.

Validation: RP13 conformance, firmware and digital-fax tests passed at 413579860b0a828cc5a52e7f54210ef9d700f25b. Canoe tests passed at 86951105cafb9c8d2c30b2ce8867486d2cd79883. Later Android BLE and host changes are under CI. No physical two-device BLE or LoRa test has been performed. race/bluebox was left untouched; historical archive/audit/spec branches were retained rather than blindly merged.
Latest integrated software validation: commit 6d233b67fe00c33543b0f7f1d6063164055f8af8 passed Python conformance, Heltec V3 firmware, dedicated Heltec LoRa-link firmware, XIAO ESP32-S3 firmware, and the Android APK build. This validates compilation and software tests; it does not substitute for two-device BLE or LoRa RF field tests.
