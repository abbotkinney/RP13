# RP13 live GPU receiver and Venice map

## What the updated viewer does

The root `index.html` is now the receiver UI. It loads the generated `anchors.js` table, shows a zoomable Venice/Westside basemap, overlays the shared anchor grid and recent resolved peer positions, and displays the 80×60 XOR surface.

The WebGPU path has no framebuffer readback:
- incoming 13-byte frames are batched in JavaScript and uploaded once per batch;
- the compute shader resolves modes 0x1 and 0x2;
- mode 0x3 atomically XORs the 80-bit scanline into a persistent GPU framebuffer;
- recent resolved peers are retained in a 256-entry GPU ring;
- the render shader samples the framebuffer directly and draws anchors/peers from GPU storage buffers.

The CPU helpers remain the reference/fallback. The map's raster tile underlay is drawn into a separate 2D tile canvas; the anchor grid, peer markers, and scanline surface are rendered by WebGPU. There is no GPU-to-Canvas2D readback.

## Map scale and geographic scope

- Initial center: Venice Beach, approximately 33.985, -118.469.
- Initial zoom: 11, approximately 35 miles across on a desktop-width viewport; phone width varies with display size.
- Zoom range: 3–18.
- Anchor grid: 1,590 generated reference points at approximately 500 m spacing.
- The current anchor grid covers the Venice/Westside region (the generated bounds in `gen_anchors.py`), not a 40-mile radius. The basemap can show the wider region beyond the anchor coverage.

The basemap is separate from the RP13 protocol table. It uses the standard OpenStreetMap raster tile endpoint by default and requests only tiles visible in the current viewport. The page displays attribution and does not provide bulk download or offline prefetch. For offline maps, configure a self-hosted or explicitly offline-permitted tile source.

## Free local WebSocket

The current `live_bridge.py` is the WebSocket broadcaster; no hosted WebSocket vendor is required.

Install and run:

```sh
python -m pip install -r requirements.txt
python live_bridge.py --simulate --host 0.0.0.0 --port 8765
```

In another terminal, serve the repository root:

```sh
python -m http.server 8000
```

Open `http://localhost:8000/index.html`. The default viewer URL is `ws://localhost:8765`. The WebSocket carries binary RP13 frames, exactly 13 bytes each.

For a phone on the same trusted LAN, bind the bridge and static server to the LAN interface, open the computer's LAN address on the phone, and change the WebSocket field to `ws://COMPUTER-LAN-IP:8765`. Ordinary LAN HTTP may disable WebGPU because it is not a secure context; use HTTPS/WSS with a trusted certificate for the phone's GPU path. No paid hosted service is required, but local certificate trust/reverse-proxy setup is a separate deployment step.

**Security:** the current broadcaster has no peer authentication or encryption. Keep it on a trusted local network, firewall the port, and do not expose it to the public internet. WSS termination alone does not add RP13 peer authentication.

## USB serial

The viewer's USB Serial button uses the browser Web Serial API at 115200 baud and assembles the byte stream into 13-byte frames. It is intended for supported desktop Chromium browsers. Android browser support is not assumed; a native Android USB-serial companion is the reliable phone path.

The Python bridge's `--serial DEVICE` option is a separate host-side serial output path that mirrors outgoing frames to an attached device.

## Run and verify

```sh
python -m unittest discover -s tests -v
node --test tests-js/
python gen_anchors.py
```

These tests validate the CPU reference and existing protocol behavior. They do not compile WGSL or prove browser/device GPU compatibility. Run `index.html` over localhost/HTTPS on each target browser and inspect WebGPU validation errors before production use.
