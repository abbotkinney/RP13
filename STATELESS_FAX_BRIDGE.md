# Transactional RP13 fax-to-resource bridge

This adapter connects the repository's existing continuous-image WEFAX decoder,
canonical RP13 v1 FAX_DELTA packets, existing packet transports, and the LWeb
Resource Engine. It does not introduce a new RP13 opcode or audio packet codec.

## Data path

1. `wefax_modem.decode_pcm()` decodes continuous WEFAX PCM into a grayscale
   `WefaxImage`.
2. `grayscale_image_to_600b()` center-crops to 4:3, scales to 80x60, thresholds
   grayscale, and packs a canonical 600-byte 1bpp framebuffer. A set bit means
   white/on; bits are MSB-first.
3. `build_transfer()` creates one existing `OP_HELLO` and exactly 60 existing
   `OP_FAX_DELTA` frames. Every row is sent, including unchanged rows. This
   makes missing and duplicate rows detectable without changing the 13-byte
   RP13 format. The optional callback receives each canonical 13-byte frame;
   it can hand those frames to an existing transport such as
   `audio_fsk_transport.modulate_pcm()` or a UDP/RF sender.
4. `receive_and_publish()` checks the baseline digest, HELLO capability and
   anchor hash, all 60 unique row indices, every RP13 admission result, and
   the final reconstructed-image digest.
5. Reconstruction occurs in a temporary, isolated `UnifiedRP13Engine`. A
   rejected or incomplete transfer cannot mutate the live runtime's peer
   leases or framebuffer.
6. Only a fully verified reconstruction is published under a namespace that
   the caller has already registered. The next resource revision is strictly
   greater than the existing maximum revision.

## Stateless means stateless on the transfer path

RP13 `FAX_DELTA` is an XOR delta against a known 600-byte baseline. Therefore
the sender and receiver must agree on the baseline. The adapter makes that
precondition explicit with SHA-256 baseline and target digests in a local
`FaxTransfer` manifest. These digests are transfer metadata, not new RP13
wire fields and not cryptographic sender authentication.

The transfer itself contains 61 RP13 packets (one HELLO + 60 rows). This is
deliberately more traffic than sending only changed rows, but it gives the
receiver a simple completeness rule: every row 0..59 must appear exactly once.
A lost or duplicated row fails closed. There is no ACK/retransmission protocol
in RP13 v1; a caller can retry the complete transfer on a later reading.
Do not call this authenticated or reliable delivery.

## Namespace and trust

The bridge requires the namespace to be registered before construction. It
does not silently install `allow_unsigned=True`. Unsigned local namespaces
are appropriate for isolated development tests only. Production deployments
must configure the resource engine's verifier and transport/peer identity
policy independently. A node ID inside HELLO is not cryptographic identity.

## API

- `image_rows_to_600b(rows)`
- `grayscale_image_to_600b(image, threshold=128)`
- `wefax_pcm_to_600b(pcm, sample_rate, ...)`
- `diff_600b_to_rp13_deltas(baseline, target)`
- `StatelessFaxResourceBridge.build_transfer(..., transport_send_fn=None)`
- `StatelessFaxResourceBridge.receive_and_publish(...)`

The adapter is transport-neutral. For example, a callback may call the
repository's existing `audio_fsk_transport.modulate_pcm(frame)` and pass the
resulting PCM to an audio device or file writer. The adapter itself does not
open devices, manage SDR power, transmit RF, or perform satellite pass
prediction.

## Boundaries

- WEFAX is a continuous analog image signal; it is not the RP13 packet modem.
- Audio FSK is a separate packet transport that carries one 13-byte RP13 frame
  per burst.
- No satellite uplink, command channel, or spacecraft control is implemented.
- No live radio hardware is claimed or tested by these software tests.
- The transfer metadata is local adapter state. A future interoperable
  multi-hop transfer needs an agreed outer transfer manifest or a new
  versioned resource-transfer protocol; do not smuggle it into RP13 v1.
- Full 60-row transfers prioritize correctness and simplicity over airtime.
  A future optimized sparse-row mode needs explicit transfer identity,
  baseline identity, expected-row bitmap/count, duplicate handling, and
  completion semantics before it can safely publish.

## Tests

```sh
python -m unittest discover -s tests -p 'test_stateless_fax_bridge.py' -v
python -m unittest discover -s tests -v
```
