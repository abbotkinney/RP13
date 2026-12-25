# x64/x256 density research evidence

> Historical research note. The evidence below is from the stated 2026-12-09 base
> commit only. It is not a claim about current `main`, physical radio operation,
> firmware behavior, or production security.



## 9. CI evidence checked during branch setup (2026-12-09)

The GitHub Actions run for base commit `7d12aba1c44e8c7b43d733e11bb6c214a80740dd` reported:

- **RP13 and LWeb13 conformance:** success. The protocol-tests job compiled Python sources, verified the generated atom dictionary, ran golden vectors/fuzzing and unit tests (including the Python x64 tests), exercised C dispatch and the portable C atom decoder (whose `tests/test_atoms.c` includes x64 success/rollback cases), and ran JavaScript receiver parity tests (including x64 tests).
- **RP-13 Conformance & Firmware CI:** partial success. Python conformance and receiver-state jobs passed, but both PlatformIO ESP32-S3 builds failed.

Observed firmware build blockers in that run:
- Both targets hit an ESPAsyncWebServer / AsyncTCP const-qualification error at `AsyncWebServer::state()` calling `AsyncServer::status()`.
- The XIAO target additionally hit a RadioLib `END_OF_MODE_TABLE` macro expansion error around the RF switch table in `esp32_portal.ino`.

This is useful evidence that the checked-in Python, JavaScript, and portable-C x64 test paths passed on the selected RP-13 base commit. However, the three runtimes currently use different test fixtures rather than one shared, machine-readable x64 golden-vector set; strict cross-runtime parity still needs that shared corpus. This is not hardware validation and does not establish RF transport interoperability. The firmware failures are separate from the x64 bit-layout tests and must be fixed independently. The research branch itself has documentation-only commits after that tested base; rerun CI on this branch before treating its head SHA as fully green.
