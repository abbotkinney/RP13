# Canoe + RP13 field-console milestone

Date: 2026-12-18

## Delivered on the canonical main line

- Canoe Stateless now exposes persistent Quiet, Sunlight, and LWeb skins, an install prompt, and an offline-cached field console.
- The browser probes the public LWeb relay health endpoint and distinguishes relay availability from an attached radio host.
- Canoe opens two local WebSocket channels: the existing binary RP13 bus on port 8765 and a separate JSON status channel on port 8767. The binary RP13 protocol remains unchanged.
- Image fax conversion is canonical: an 80x60 monochrome framebuffer (600 bytes), one RP13 HELLO advertising CAP_FAX, and all 60 ordered FAX_DELTA rows (61 frames total).
- LoRa gateway egress now queues bursts per peer. Only one DATA envelope is in flight per peer; the next row is sent after the matching ACK. Retries remain bounded and retransmit the identical envelope. The queue is bounded to 256 waiting frames per peer.
- Queue, peer-discovery, ACK, and retry-exhaustion states are exposed over the separate status socket.
- Canoe includes the deterministic Scene96 96-frame browser renderer as a local animation preview.

## Transport semantics

A WebSocket connection proves only that the local bus accepted a browser connection. A lora_queued event proves that the host accepted a frame into a peer queue. A lora_ack event proves that the remote LoRa link endpoint acknowledged the corresponding link envelope. Neither alone proves that the receiving RP13 application reconstructed and published the complete fax.

The receiver-side FaxTransferCollector and StatelessFaxResourceBridge still require the source-attributed HELLO plus all 60 unique rows before publishing a resource. A receiver-side resource/CID check is the completion proof.

## Video fax boundary

Scene96 is a deterministic 96-frame local renderer. The current Canoe Scene96 page demonstrates local playback; it is not a 96-frame RF transport and does not claim remote video-fax delivery. A future transport must define bounded scene-resource transfer, frame ordering, receiver receipts, and rate control without flooding the LoRa stop-and-wait link.

## PSTN ingress

The reviewed lweb_pstn_bridge.py adapter is integrated with tests. It consumes RP13 frames from an already-decoded, trusted modem/T.30 driver and enforces provisioned callback peers, session verification, SEP mailbox policy, and DNIS authorization. It does not implement an analog modem, T.30 state machine, SIP trunk, or telephony provider connection.

## Validation

- RP13/LWeb13 conformance and firmware CI passed at commit d6c79aa27c23872f7fcb0768a13517d2fab5df84, including the Heltec LoRa-link target.
- Canoe Stateless LWeb-node tests and the broader Canoe checks passed at commit 17cf2de358951be7f72a57316c2f0e3dcf77bfe6. The final manifest-only commit was queued separately.
- The relay's CORS health response was added, but the latest Render deployment was still reporting an in-progress update at the time of this report. A direct external HTTP request was not confirmed from this execution environment.
- No physical two-radio over-the-air test was performed. The firmware build and software queue/ACK simulation are verified; RF field interoperability is not.

## Branch disposition

- main remains the canonical RP13/LWeb engine.
- race/bluebox was not read-modified, merged, rebased, renamed, or deleted.
- The PSTN adapter and its regression tests were selectively integrated from feat/lweb-pstn-ingress-adapter.
- Existing C-GPU, topology, map-host, and reliable-LoRa work already represented on main was not duplicated.
- Historical archive/* and audit/* snapshots, draft spec/* branches, research/proposal branches, and stale duplicate feature lines were retained as historical references rather than blindly merged over the canonical engine.
