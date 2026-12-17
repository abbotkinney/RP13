# LWeb 96-Frame Scenes and Audio-FSK Transport

**Status:** implemented CPU reference and host-side WAV bridge; hardware/browser integration remains separate work.  
**Wire authority:** `RFC0001-DRAFT.md`. RP13 v1 remains exactly 13 bytes.

## Design

LWeb separates three things:

1. **Wire state:** RP13 carries admitted state changes, including the existing 80x60 1bpp `FAX_DELTA` row XOR operation.
2. **Local assets:** sprites, templates, scene tracks and base images are provisioned locally.
3. **Presentation:** a deterministic local renderer expands those assets into a 96-frame sequence.

The 96 frames are not 96 RP13 packets. A 96-frame sequence is rendered locally from a 600-byte base framebuffer, packed 1bpp sprites, and bounded keyframes. This avoids sending repeated full images over LoRa or audio.

## Scene96 CPU reference

`lweb/scene96.py` provides:

- A fixed 80x60 canvas and exactly 600-byte base image.
- A 96-frame timeline, indexed 0 through 95.
- Locally provisioned 1bpp sprites, MSB-first and row-major.
- Integer-only linear interpolation of sprite positions.
- Stepwise visibility changes.
- Deterministic z-order from sorted track IDs.
- Clipping at canvas edges and lazy frame generation via `render_all()`.

Sprite zero bits are transparent; one bits set pixels in the base image. Re-rendering always starts from the base image, so previous sprite positions do not leave trails. A caller may deliberately add persistence by supplying a different base image or using a later presentation layer.

This is a CPU reference, not yet a browser Canvas/WebGPU adapter or a firmware animation player. Devices without enough memory can render one frame at a time rather than retaining all 96 frames.

## FAX self-hydration

The canonical capability masks are shared with firmware:

- GPS: `0x0001`
- TABLE: `0x0002`
- FAX: `0x0004`
- WEB: `0x0008`
- RELAY: `0x0010`

After a HELLO is admitted, a peer advertising `CAP_FAX` receives a blank 600-byte baseline if it does not already have one. A custom baseline is never overwritten by a repeated HELLO. A peer without the FAX capability does not allocate a framebuffer. Normal lease expiry removes the peer's FAX state.

The LWeb topology projection exposes framebuffer dimensions, capability mask and the current framebuffer hex for host-side viewers. This is an operational snapshot, not a new wire field.

## Audio-FSK host path

The existing audio carrier is retained instead of introducing a second incompatible 8 kHz / 300-baud modem:

- Mono, signed 16-bit little-endian PCM at 48 kHz.
- 1,200 symbols per second; 40 samples per symbol.
- 1,200 Hz / 2,200 Hz BFSK tones.
- Eight-byte `0x55` preamble, `D391` sync, one exact 13-byte RP13 frame, and CRC-16/CCITT-FALSE.
- Decoder searches one symbol period for leading sample alignment and accepts a frame only when sync and CRC pass.

`audio_fsk_bridge.py` decodes one frame from each WAV and forwards it to the local bus. Defaults match `lweb13_bus.py`: bind source UDP port 9151 and send to destination UDP port 9150. For the bus's configured single-peer serial/RF ingress, `--serial-peer-id` must match the HELLO identity in the WAV.

Example:

```sh
python audio_fsk_bridge.py capture.wav --serial-peer-id 8
```

The bus itself must be running with the matching `--serial-peer-id 8`. The bridge sends each WAV once. It does not yet implement microphone streaming, acknowledgements, retransmission, burst sequencing, or sample-clock drift recovery. RP13 FAX XOR deltas are not idempotent, so a caller must not blindly replay the same WAV. Audio/UDP success does not prove a physical acoustic or RF link.

## Verification

The automated suite covers capability-gated baseline installation, preservation of custom baselines, topology framebuffer projection, 96-frame rendering, clipping, audio CRC, leading-sample alignment, and UDP bridge delivery.

No hardware performance, microphone robustness, browser GPU acceleration, or real LoRa/audio link is claimed by these tests.
