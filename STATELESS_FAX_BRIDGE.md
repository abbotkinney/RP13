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
   `OP_FAX_DELTA` frames. Every row is sent, including all-zero rows. The
   sender and receiver both use a deterministic all-zero 600-byte baseline.
   Thus every image snapshot is independently reconstructable; the previous
   framebuffer state is irrelevant.
4. The optional callback receives each canonical 13-byte frame; it can hand
   those frames to an existing transport such as
   `audio_fsk_transport.modulate_pcm()` or a UDP/RF sender.
5. `receive_and_publish()` checks HELLO node ID, FAX capability and anchor
   hash, all 60 unique row indices, and every RP13 admission result.
6. Reconstruction occurs in a temporary, isolated `UnifiedRP13Engine`. A
   rejected or incomplete transfer cannot mutate the live runtime's peer
   leases or framebuffer.
7. Only a complete reconstruction is published under a namespace that the
   caller has already registered. The next resource revision is strictly
   greater than the existing maximum revision.

## Why the zero baseline matters

RP13 `FAX_DELTA` is an XOR operation. A sparse update depends on both sides
having exactly the same previous 600-byte framebuffer. That is a stateful
contract and makes lost or duplicate packets dangerous.

This adapter instead sends a full image snapshot as 60 row XORs against a
fixed zero baseline. XOR against zero is the row data itself. The receiver
requires every row 0..59 exactly once and stages reconstruction in an isolated
engine. Missing or duplicated rows fail closed. Each image can be received
without remembering any previous image, and a sender can retry the complete
snapshot on the next reading.

The cost is fixed: 61 RP13 frames per image (one HELLO plus 60 rows), even when
only a few pixels changed. That is a deliberate first implementation tradeoff
for simple completeness semantics. A future sparse mode would need a
versioned transfer manifest, transfer identity, baseline identity, row bitmap,
duplicate/retry handling, and completion semantics.

## Namespace and trust

The bridge requires the namespace to be registered before construction. It
does not silently install `allow_unsigned=True`. Unsigned local namespaces
are appropriate for isolated development tests only. Production deployments
must configure the resource engine's verifier and transport/peer identity
policy independently. A node ID inside HELLO is not cryptographic identity.

The RP13 frame itself has no CRC. The existing Audio FSK transport adds
CRC-16/CCITT-FALSE around each 13-byte frame. Other transports (UDP/RF, serial,
etc.) must provide their own frame integrity and sender attribution. The
adapter does not pretend the RP13 payload alone authenticates a sender.

## API

- `image_rows_to_600b(rows)`
- `grayscale_image_to_600b(image, threshold=128)`
- `wefax_pcm_to_600b(pcm, sample_rate, ...)`
- `diff_600b_to_rp13_deltas(zero_baseline, image)`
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
- The `FaxTransfer` object groups the 61 frames for the local adapter API; it
  is not a new RP13 packet or a standardized on-air envelope. A receiver over
  a streaming transport must group one HELLO followed by its 60 rows.
- Full 60-row transfers prioritize correctness and simplicity over airtime.

## Tests

```sh
python -m unittest discover -s tests -p 'test_stateless_fax_bridge.py' -v
python -m unittest discover -s tests -v
```
