# APRS-IS to LWeb resource adapter

`aprs_is_resource_adapter.py` is a receive-side parser and resource binder. It does not open a network connection and does not transmit RF. A caller supplies one TNC2 line at a time from an APRS-IS stream, a saved feed file, or another authorized receive source.

## First supported packet profile

- Uncompressed APRS position reports beginning with `!` or `=`.
- Station source callsign/SSID, destination, path, symbol table, symbol, comment, and original TNC2 line are preserved.
- Coordinates are validated and converted from degrees/minutes to decimal degrees.
- Comments, non-position packets, compressed/Mic-E positions, and third-party encapsulated packets are ignored rather than guessed.
- Lines are ASCII and bounded to 512 bytes.

## LWeb binding

A parsed station is published as canonical JSON at:

`lweb://<authority>/aprs/stations/<CALLSIGN-SSID>`

The JSON schema marker is `lweb.aprs.position.v1`. Each station resource receives a monotonically increasing revision, a content hash from the Resource Engine, and a configurable expiry (default 24 hours). The original packet and feed receive time are retained.

## Trust boundary

APRS-IS is a public packet distribution service, not proof of transmitter identity, ownership, authorization, or current RF reachability. The callsign and path are unverified feed claims. The adapter labels each receipt `unverified-aprs-is`; it does not create an authorized LWeb peer, an RF route, or permission to retransmit. Do not relay these records to RF without a separate operator-approved policy and compliant station-identification behavior.

## Use

```python
from lweb_resource_engine import LWebResourceEngine
from aprs_is_resource_adapter import APRSISResourceAdapter

resources = LWebResourceEngine()
resources.register_namespace("radio.example", allow_unsigned=True)  # local/test only
adapter = APRSISResourceAdapter(
    resources, namespace_authority="radio.example"
)

receipt = adapter.ingest_line(
    "KF6YQV-10>APLRG1,TCPIP*:!3415.60N/11835.40W>LoRa iGate",
    now_s=1_800_000_000,
)
if receipt is not None:
    print(receipt.manifest.canonical_name, receipt.manifest.cid)
```

The `allow_unsigned=True` namespace is for local development only. Production publication needs the Resource Engine namespace's configured verifier. Network connection, APRS-IS login/filter management, compressed/Mic-E decoding, and live feed operation are intentionally outside this first adapter.
