> Archive status: Historical adapter audit; associated code is not integrated and does not implement a physical modem or T.30 stack.
> This file is retained for project history and design continuity only. It is not
> a normative protocol specification or evidence of production readiness.

# PSTN-to-LWeb Bridge v1 — Independent Audit and Implementation Boundary

**Status:** host-side ingress adapter candidate; no modem, SIP trunk, fax relay or cloud webhook integration is included.

## Architecture decision

PSTN is an external ingress/egress transport. The adapter accepts already-decoded, exact 13-byte RP13 v1 frames from a trusted T.30/modem driver and submits them through `LWebMapRuntime.process_frame()`. RP13 codec bytes and opcode assignments are unchanged.

## Implemented in this candidate

- Ring-envelope cadence classification using measured ON/OFF durations. Hardware must detect the ring envelope; the 20 Hz AC ringing waveform is not itself the cadence.
- Callback-directory lookup and an injected challenge verifier. Caller ID, TSI, DTMF hints, SEP, NSF and HELLO node IDs are not identity proof.
- SEP mailbox aliases (1–20 decimal digits) mapped to canonical `lweb://` resource names. PWD is verified separately through an injected verifier. Default resource resolution remains strict.
- RP13 HELLO + FAX_DELTA session ingestion, authenticated peer binding, 13-byte validation, HELLO identity matching, duplicate-row rejection and FAX row bounds.
- Local reconstruction receipt containing SHA-256 baseline and reconstructed content IDs. It is not a digital signature or proof of who transmitted the page.
- DNIS-to-WEB_ACTION mapping through a configured registry and trusted-trunk authorizer. The generated event is an ordinary 13-byte RP13 v1 frame and still passes engine page/template admission.

## Corrections to the supplied showcase

1. **Distinctive ring:** 20 Hz describes the AC ring signal, not the GPIO cadence. A detector measures ring-envelope ON/OFF intervals. Cadence is a wake/routing hint, not authentication.
2. **Callback:** calling a registered number back prevents an inbound caller from choosing the return destination, but the callback session still needs a challenge/identity check. Caller ID may be spoofed.
3. **SEP/PWD:** T.30 defines separate selective-polling and password signals. SEP selects a configured mailbox; PWD is checked independently. SEP does not grant access.
4. **Turnaround/MCF:** MCF is a T.30 message confirmation, not a custom CID-bearing receipt. The LWeb receipt is application data and must be carried in a supported reverse/polling transmission. No invented TRN signal is emitted.
5. **Fax-to-webhook:** PBM comments/Base64 are not a standard Group 3 fax page or a DataMatrix encoding. A real bridge needs provider-compatible fax image encoding/decoding (often TIFF/PDF at the API boundary), a page rasterizer, envelope extraction, webhook authentication and idempotent delivery.
6. **NSF:** NSF is manufacturer-specific facilities information. It may advertise an LWeb extension, but it is not a general-purpose secure tunnel. Peer admission still requires an independent authentication gate and RP13 HELLO.
7. **Acoustic/FM sideband:** separate experimental physical-layer transport; not implemented by this host adapter and not treated as T.30.
8. **DNIS:** DNIS is out-of-band routing metadata from a trusted PRI/SIP gateway. The DID registry is stateful configuration; the trunk authorizer must enforce source, rate limits and replay/idempotency policy.

## Important RP13 receiver check

The RP13 state engine already rejects FAX_DELTA row_y values outside its 80x60 framebuffer and rejects a missing baseline. The adapter repeats the row bound at its ingress boundary and rejects duplicate row IDs in one reconstruction batch, because XOR duplicates toggle pixels back.

## Explicit non-goals

- No T.30 state machine, V.21/V.27ter/V.29/V.17 modem, ring-voltage hardware, SIP/PRI driver, cloud fax provider or webhook sender.
- No raw NSF payload tunnel or X25519 key exchange.
- No claim that a local SHA-256 CID is a sender signature, custody proof or authenticated receipt.
- No implicit unsigned-resource access, remote resource fetch or automatic machine command authorization.
- No acoustic/FM modem implementation.

## Integration contract

The modem/T.30 driver must provide validated decoded RP13 frames, monotonic host timestamps, authenticated node identity from a separate challenge/protected session, trusted trunk context for DNIS, and validated T.30 polling fields. The driver remains responsible for T.30 state, fax image encoding, page retries, ECM behavior and physical call control.
