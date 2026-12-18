# APRS-IS live capture to a portable LWeb file

Run a receive-only capture for five minutes and write a JSON file:

```sh
python aprs_is_live_capture.py --callsign W6ABC --output aprs-live.json --duration 300
```

Replace `W6ABC` with the operator's assigned callsign. The default filter subscribes to position traffic within 50 km of West Los Angeles. The program logs in with `pass -1`, sends only the login line, and has no APRS packet transmit path.

The JSON file is atomically refreshed after each accepted position. It contains the latest resource for each station, canonical LWeb names, revisions, content hashes, raw TNC2 lines, receive times, expiry, and rejected/ignored counts. The file can be copied into another LWeb node or passed to the map's `importAPRSResource(document)` entry point after extracting each resource document.

The output is explicitly unverified feed data. It is not a signed resource bundle, a live RF route, or authorization to retransmit. The local `aprs.local` namespace uses unsigned publication only to construct the export; a receiving production namespace must verify its own publisher.

The TCP reader polls with a one-second idle timeout, so the capture duration still expires when the feed is quiet. The live client yields no-packet idle sentinels internally; those are not counted as rejected feed lines.
