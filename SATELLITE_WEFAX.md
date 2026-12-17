# Satellite reception and WEFAX adapter

## Scope

The first LWeb satellite adapter is deliberately receive-only. It connects a captured, continuous monochrome WEFAX audio recording to the existing WEFAX decoder and then publishes the reconstructed PGM image through the LWeb Resource Engine.

It does not:
- transmit to a satellite or construct amateur-satellite uplink payloads;
- predict passes from TLEs or claim to implement SGP4;
- switch SDR power or claim that an AOS/LOS predicate has physically powered a receiver;
- decode GOES HRIT/EMWIN, LRIT, NOAA APT/LRPT, HRPT, DVB-S2, or arbitrary digital satellite streams;
- convert a WEFAX image into RP-13 FAX_DELTA packets or mutate an RP-13 peer framebuffer.

## Current adapter

Module: \`satellite_wefax_adapter.py\`

Main API:
- \`OrbitalPassWindow\`: validated precomputed pass metadata (UTC epoch milliseconds).
- \`SatelliteWefaxAdapter.should_wake_sdr(pass_win, now_ms)\`: a pure eligibility predicate. It is not a power-control API.
- \`SatelliteWefaxAdapter.doppler_corrected_carrier_hz(nominal_hz, range_rate_km_s)\`: first-order RF tuning target. Positive range rate means receding and therefore a lower observed frequency; negative means approaching and a higher observed frequency.
- \`SatelliteWefaxAdapter.ingest_satellite_wefax_pass(...)\`: validates a mono signed-16-bit WAV, requires phasing and (by default) a stop-tone sequence, decodes with \`wefax_modem.py\`, and publishes the PGM as a versioned LWeb resource.

The adapter reads the actual runtime members \`LWebMapRuntime.resource_engine\` and the resource engine's \`publish_local\` API. It does not inject decoded WEFAX audio into RP-13 because WEFAX image samples are not RP-13 packets. RP-13's 13-byte wire format is unchanged.

Resource publication requires a pre-registered namespace with the appropriate production signature verifier. Tests use \`allow_unsigned=True\` only on an isolated in-memory test namespace. Revisions increase monotonically for each resource RID. The adapter publishes only after the complete stop-tone check and image decode succeed.

The satellite name, NORAD ID, pass window and range-rate are caller-supplied metadata. They are provenance labels, not authenticated satellite identity. The current adapter does not write them into RP-13 topology or claim that a received waveform is cryptographically trusted.

## Satellite service distinctions

"Satellite WEFAX" is not a universal downlink format. The existing \`wefax_modem.py\` is an analog continuous-image audio decoder. It is suitable for a WEFAX audio capture supplied by a receiver. It is not a GOES digital broadcast decoder.

NOAA's current GOES-R HRIT/EMWIN service is a geostationary L-band broadcast. NOAA documents a 1694.1 MHz center frequency, and describes an open receive service with no NOAA fee or license requirement. Its reception chain uses an antenna, LNB, receiver and software to demodulate/de-encapsulate the broadcast. This needs a separate digital HRIT/EMWIN ingest adapter; it is not an analog WEFAX WAV input.

NOAA's 2025 notice ended operational delivery of POES data from NOAA-15/-18/-19 after June 16, 2025. APT/LRPT was left enabled but explicitly not for operational use, and HRPT was left for diagnostic flight use only. Do not build a new operational dependency on those legacy services.

## Pass prediction and power control

The adapter accepts externally computed pass windows. A real LEO predictor must use current TLE/GP element data, a validated SGP4 implementation, explicit observer latitude/longitude/altitude, UTC time, Earth-orientation/time handling appropriate to the implementation, and an elevation mask. TLE age must be tracked; orbital elements lose accuracy as they age.

The Doppler result is a tuning target for the RF receiver chain. Do not add the RF shift directly to recovered audio tone frequencies. Audio correction depends on the receiver's RF-to-audio conversion, tuning mode, AFC and demodulator behavior.


Pass-window AOS/LOS values are UTC epoch milliseconds and must already be computed for the configured minimum-elevation mask. The adapter checks that interval and the pass maximum; it does not compute instantaneous elevation at the current time. If a predictor supplies horizon AOS/LOS while the adapter is configured for a 15-degree mask, the caller must first clip the window to the 15-degree crossings.

The pure pass predicate is not an SDR power manager. A later receiver-controller adapter must own wake/sleep, device readiness, capture boundaries and measured power behavior. Geostationary GOES reception is a persistent footprint/visibility problem, not an AOS/LOS LEO pass schedule.

## Next protocol adapters

Keep separate, versioned adapters for:
1. Analog WEFAX audio capture -> PGM -> LWeb resource (implemented baseline).
2. GOES HRIT/EMWIN digital receive/deframe -> validated product resources (not implemented).
3. LEO digital weather downlinks such as LRPT/HRPT where currently supported -> validated product resources (not implemented).
4. SGP4 pass prediction and RF tuning control (not implemented; the current adapter consumes precomputed pass windows).
5. Amateur-satellite uplink, if ever pursued, as a separate explicitly authorized feature. It must remain absent/disabled by default and must validate the satellite's published mode and access rules plus the operator's authorization.

## Verification

Run:

\`\`\`sh
python -m unittest tests.test_satellite_wefax_adapter -v
python -m unittest tests.test_wefax_modem -v
\`\`\`

CI is the source of truth for the complete repository suite. Passing synthetic tests establishes software-path behavior only; it does not establish successful reception from a real satellite, RF hardware compatibility, pass prediction accuracy, or operational readiness.

## References

- NOAA GOES HRIT/EMWIN reception and current broadcast: https://www.ospo.noaa.gov/operations/goes/hrit/
- NOAA 2025 POES service notice: https://www.nesdis.noaa.gov/about/documents-reports/notice-of-changes/2025-notice-of-changes/suspension-of-poes-data-users-after-june-16-2025
- CelesTrak SGP4 and coordinate-system tutorials: https://celestrak.org/software/tutorials/
- Skyfield satellite/TLE caveats and SGP4 usage: https://rhodesmill.org/skyfield/earth-satellites.html
