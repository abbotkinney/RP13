# APRS-IS read-only live feed client

`aprs_is_client.py` adds an optional TCP receive client for APRS-IS. It sends one login line using `pass -1`, the documented unverified/read-only pattern, then reads CR/LF-delimited TNC2 lines. It has no API for sending APRS packets. The default user-defined filter is a 50 km range around West Los Angeles:

`filter r/34.06/-118.46/50`

The default server is `rotate.aprs2.net:14580`; both server and filter can be overridden. The client validates callsign syntax, filter bounds, and the APRS-IS 512-byte line limit. It does not reconnect automatically or transmit anything.

## Bind feed lines to LWeb

```python
import time\nfrom aprs_is_client import APRSISReadOnlyClient
from aprs_is_resource_adapter import APRSISResourceAdapter
from lweb_resource_engine import LWebResourceEngine

resources = LWebResourceEngine()
# Configure a production verifier here; unsigned mode is local development only.
resources.register_namespace("radio.example", allow_unsigned=True)
adapter = APRSISResourceAdapter(resources, namespace_authority="radio.example")

with APRSISReadOnlyClient("YOUR-CALLSIGN") as feed:
    for line in feed.iter_lines():
        receipt = adapter.ingest_line(line, now_s=int(time.time()))
        if receipt is not None:
            print(receipt.manifest.canonical_name, receipt.manifest.cid)
```

Import `time` in the calling program. The client does not know or store the operator's passcode; `-1` is explicitly unverified and receive-only. APRS-IS itself documents TCP port 14580 for user-defined filtered feeds and the `r/lat/lon/km` range filter. This path imports data from the shared APRS-IS network; it does not prove that a station is currently reachable over RF or authorize retransmission.
\nThe APRS-IS TCP feed is a public, unencrypted data stream. The read-only login uses no passcode secret; do not treat feed contents as private or authenticated station identity.\n