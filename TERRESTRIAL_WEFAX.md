# Terrestrial HF WEFAX ingestion

## Purpose

`terrestrial_wefax_adapter.py` connects an already captured terrestrial HF radiofax WAV to the existing WEFAX decoder and LWeb Resource Engine. It is the terrestrial counterpart to `satellite_wefax_adapter.py`; it does not reuse the satellite pass-window model.

The adapter accepts mono signed-16-bit PCM WAV at 8 kHz or 48 kHz, decodes the existing continuous WEFAX profile, and publishes the resulting PGM image as a versioned `lweb://` resource. By default, publication requires both a valid phasing train and the configured 450 Hz stop-tone sequence. A failed or incomplete capture is not published.

## API

```python
from lweb_resource_engine import LWebResourceEngine
from terrestrial_wefax_adapter import TerrestrialWefaxAdapter

resources = LWebResourceEngine()
resources.register_namespace("fax.la.local", verifier=your_manifest_verifier)
adapter = TerrestrialWefaxAdapter(resources, signer=your_manifest_signer)

receipt = adapter.ingest(
    wav_bytes=captured_wav,
    received_at_ms=received_utc_epoch_ms,
    resource_name="lweb://fax.la.local/noaa/point-reyes/latest.pgm",
    source_id="receiver-a",
    station="NOAA Point Reyes",
    assigned_frequency_hz=17_151_200,
    carrier_frequency_hz=17_149_300,
    lpm=120,
    ioc=576,
)
```

Register a production namespace with its normal signature verifier and inject the matching signer into the adapter. The signer receives the unsigned `ResourceManifest` (including canonical name, RID, revision, CID, size, media type, issue time, publisher and dependencies) and must return non-empty signature bytes. The Resource Engine then verifies the signed manifest normally. If the namespace requires signatures and no signer is supplied, publication fails closed. Tests use `allow_unsigned=True` only in an isolated in-memory engine. The adapter does not weaken Resource Engine publication policy.

## Provenance and trust

The receipt records the supplied receiver label, station, assigned/carrier frequency, UTC receive time, image profile, resource RID, content CID, revision and publisher. The publisher label is `terrestrial-rx:<source_id>`.

These are provenance claims supplied by the caller, not authenticated receiver identity, verified RF tuning, or proof of a particular broadcast. Audio integrity and image phasing checks do not authenticate the transmitter. The adapter performs no network fetch, SDR control, or RF transmission.

Two recordings can be compared by their resource content CIDs and decoded image properties. Distinct receiver labels alone do not establish independent RF paths; independence requires evidence that the receivers do not share the same site, antenna, upstream audio feed, or capture service.

## NOAA Point Reyes example

The NWS Point Reyes schedule lists 17,151.2 kHz as an assigned frequency. For USB reception, the nominal audio carrier tuning target is 17,149.3 kHz (assigned frequency minus 1.9 kHz). This is HF, outside the 150–960 MHz tuning range of the SX1262. A public HF SDR or HF-capable receiver is required for acquisition; an SX1262 may carry the decoded resource downstream, but cannot receive the HF fax directly.

The adapter expects a WAV supplied by a receiver. It does not itself connect to public KiwiSDR/WebSDR nodes or record their audio streams.

## Verification

```sh
python -m unittest tests.test_terrestrial_wefax_adapter -v
python -m unittest tests.test_wefax_modem -v
```

These tests use synthetic WEFAX audio. They verify the software ingestion path, publication, revision behavior and rejection of incomplete captures. They do not prove live NOAA reception or that two public receiver endpoints are independent.
