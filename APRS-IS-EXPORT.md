# APRS-IS saved-feed export

`aprs_is_export.py` converts a saved APRS-IS TNC2 capture (or stdin) into one portable JSON file. It uses `APRSISResourceAdapter` and the LWeb Resource Engine; no extra Python packages, account credentials, socket connection, or RF hardware are needed.

Example:

```sh
python aprs_is_export.py --input aprs-capture.txt --output aprs-resources.json
```

Or pipe a capture:

```sh
cat aprs-capture.txt | python aprs_is_export.py --input - --output aprs-resources.json
```

The export contains the latest resource per station, the canonical resource name, RID/CID, revision, expiry, normalized JSON document, original TNC2 packet, and counts of accepted, ignored, and rejected lines. Malformed lines are reported (up to 20 examples); the command exits nonzero if any line was rejected.

This is a local file-import path, not a live APRS-IS client. The namespace uses unsigned local publication for export construction; the resulting bundle is explicitly marked `unverified-aprs-is`. A production receiver must validate the resource publisher under its own namespace policy before trusting or forwarding it.
