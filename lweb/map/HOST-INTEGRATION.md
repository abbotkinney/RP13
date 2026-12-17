# RP13 host → browser map contract

The Python host adapter is `lweb_map_runtime.LWebMapRuntime`. It delegates every raw frame to the real `UnifiedRP13Engine.process_frame()`. Only accepted, applied outcomes become map observations. It can delegate accepted WEB_PATCH/WEB_PATCH_EX results to the existing `LWebResourceEngine.resolve_rp13_event()`.

The host exports `runtime.snapshot()` as JSON with `schema_version: 1`, `nodes`, `links`, and `observations`. Canoe or another trusted local host may expose that snapshot to the browser before loading `map-view.js`:

```html
<script>window.__LWEB_MAP_BOOTSTRAP__ = /* JSON snapshot from local host */;</script>
<script type="module" src="./map-view.js"></script>
```

The browser validates the snapshot shape and imports it through `LWebMapEngine.importHostSnapshot()`. It does not accept raw RP13 frames from the browser or third-party sources. The static stateless page can run the map engine and the public discovery adapter; it cannot itself host the Python RP13/Resource Engine processes or access a local radio. Those require a local host service and a deliberate transport binding.

CMOM and R-LINK are imported as separately sourced records. Their records remain non-authoritative. MNP is not accepted in this release.
