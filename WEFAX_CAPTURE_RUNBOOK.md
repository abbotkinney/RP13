# Terrestrial WEFAX capture runbook

## Purpose

This runbook closes the acquisition gap between public HF receivers and `TerrestrialWefaxAdapter`. The adapter consumes a WAV; this document describes how a receiver operator can produce that WAV without changing RP13 or the decoder.

## NOAA Point Reyes test profile

| Setting | Value |
|---|---:|
| Assigned frequency | 17,151.2 kHz |
| USB carrier tune | 17,149.3 kHz |
| Mode | USB |
| Audio profile | 1500 Hz black / 2300 Hz white |
| Line rate | 120 LPM |
| IOC | 576 |
| Decoder input | Mono, signed 16-bit PCM WAV, 8 kHz or 48 kHz |

The carrier tune is 1.9 kHz below the assigned frequency. The decoder expects the demodulated WEFAX audio tones, not RF/IQ samples.

## Candidate public receiver sites

These are directory-listed candidates, not confirmed live captures or confirmed external-API permissions.

| Receiver | Site | Endpoint | Role |
|---|---|---|---|
| [KPH HF KiwiSDR](http://kphsdr.com:8073/) | Point Reyes, California | `kphsdr.com:8073` | Candidate A |
| [K6VZK KiwiSDR #1](http://palomar-1.proxy.kiwisdr.com:8073/) | Palomar Mountain, California | `palomar-1.proxy.kiwisdr.com:8073` | Candidate B |

The two sites are geographically separate and therefore better candidates for independent reception than the two KPH ports at the same site. The directory listings do not prove separate power, backhaul, antenna or administrative ownership. Record those facts as unknown until verified.

## Operator policy gate

KiwiSDR exposes `ext_api` in its `/status` response. Use a non-browser recorder only when the receiver publishes an explicit positive `ext_api` allowance. A value of zero means browser-only. A missing value means the operator has not published a policy; treat that as no permission for automated API capture. Never bypass this gate, consume reserved channels, or retry repeatedly when refused.

For a browser-only receiver, use its web interface or a browser-based receiver player manually. Do not attempt the Kiwi external API.

## WAV capture with the upstream KiwiSDR client

The KiwiSDR maintainer's [`kiwiclient` project](https://github.com/jks-prv/kiwiclient) includes `kiwirecorder.py`, which records receiver audio to WAV and supports output resampling. Its documented options include server host/port, frequency in kHz, USB mode, and `--resample`. With the `samplerate` module installed, its resampler uses a high-quality sinc filter; without it, the client warns that it falls back to linear interpolation. Use the high-quality resampler for the reference capture.

After the operator-policy gate passes, a 8 kHz capture command has this shape:

```sh
python3 kiwirecorder.py -s kphsdr.com -p 8073 -f 17149.3 -m usb --resample 8000
```

For the Palomar candidate, replace the host with `palomar-1.proxy.kiwisdr.com`. The command is receive-only. Start before the scheduled broadcast, let it run through the full fax and stop tone, then stop the recorder normally. Keep the original WAV unchanged. The upstream recorder may need its documented Python dependencies installed.

Before using a resulting file, inspect its WAV header. It must be mono, 16-bit PCM, uncompressed, and 8000 or 48000 Hz for the current adapter. If the recorder writes stereo or a different sample rate, convert it with a proper audio resampler and verify the result; do not relabel the WAV header.

## Ingestion

Use the existing adapter with distinct receiver labels and distinct resource paths so the captures do not overwrite each other:

- `lweb://fax.la.local/noaa/point-reyes/capture-a.pgm`
- `lweb://fax.la.local/noaa/palomar/capture-b.pgm`

Use the same broadcast profile for both. Preserve the original WAVs separately from the decoded PGM resources.

## What counts as a successful two-site test

1. Both WAV files have valid mono PCM headers and cover the same scheduled broadcast.
2. Both contain a valid phasing train and aligned stop-tone sequence.
3. Both decode into non-empty images with the expected IOC width and plausible line count.
4. The images depict the same chart/product. Exact PGM content hashes are not expected to match because independent noise and receiver timing can change pixel values.
5. The source sites, antenna paths and capture permissions are recorded. Distinct hostnames alone are not proof of independence.
6. Both image resources resolve locally through the Resource Engine with distinct source provenance labels.

A failed capture at one site does not invalidate a successful capture at the other. Record the failure stage rather than silently substituting another source.

## Known boundary

This is a documented acquisition procedure, not a claim that a live WAV has already been captured. The repository's adapter tests remain synthetic until a real receiver recording is ingested. The SX1262 cannot receive the 17 MHz HF signal; it can only carry the decoded resource downstream over its supported VHF/UHF LoRa band.
