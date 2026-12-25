# RP13 host-node bootstrap (integration/lweb-map-v1)

This folder adds launch/setup helpers only. It does not replace, move, or modify the RP13 engine, codec, bus, L-Web Resource Engine, or map runtime.

## What runs on the host

The computer-class host runs the existing root-level modules:

- `lweb13_bus.py` — RP13 UDP ↔ binary WebSocket bus.
- `rp13_codec.py` and `rp13_engine.py` — canonical RP13 codec and engine.
- `lweb_resource_engine.py` — local resource resolver.
- `lweb_map_runtime.py` — host-side topology projection.

The bus accepts one 13-byte binary RP13 frame per WebSocket message. The map topology socket is a separate, read-only JSON stream. It is not part of the RP13 wire format.

## Requirements

- A computer-class node (Linux, macOS, or Windows) that can stay powered on.
- Python 3.10 or newer.
- Network access only for package installation and any separately configured peer connectivity.

The repository's existing `requirements.txt` is the dependency source; this helper does not add or pin packages. For this bus, the required runtime package is `websockets`. The existing optional serial dependency remains in the repository requirements.

## First-time setup

Run these commands from the repository root.

### Linux / macOS

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python ops/host-node/build-host-anchors.py
```

### Windows PowerShell

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python ops/host-node/build-host-anchors.py
```

The anchor builder writes **only** `anchors.bin`. It deliberately does not run the repository's broader `gen_anchors.py` exporter because that exporter also regenerates tracked language-specific anchor files. If `anchors.bin` already exists with different bytes, the helper stops instead of overwriting it.

## Start the host

Linux / macOS:

```sh
sh ops/host-node/run-host.sh
```

Windows PowerShell:

```powershell
.\ops\host-node\run-host.ps1
```

The scripts invoke the existing `lweb13_bus.py --anchors anchors.bin`; extra arguments are passed through. Do not set `--serial-peer-id` unless a single-peer serial bridge is actually configured. Example:

```sh
sh ops/host-node/run-host.sh --serial-peer-id 7
```

## Default listeners

| Service | Default bind | Port | Purpose |
|---|---:|---:|---|
| RP13 binary WebSocket | 127.0.0.1 | 8765 | Binary 13-byte RP13 frames |
| RP13 UDP | 127.0.0.1 | 9150 | Local UDP ingress |
| L-Web topology WebSocket | 127.0.0.1 | 8766 | Read-only JSON snapshots |

The default loopback binding is intentional. It prevents accidental exposure of this prototype to a LAN or the public Internet.

## Verify locally

With the host running, open a second terminal and check that the process is present:

- Linux/macOS: `ps aux | grep '[l]web13_bus.py'`
- Windows PowerShell: `Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'lweb13_bus.py' }`

The topology socket should send a JSON snapshot on connection. If the host is started without `--anchors`, the map runtime is disabled and the topology response reports `host-runtime-not-configured`.

## Important boundaries

- This starts a local host process; it does not deploy a process to Render.
- It does not configure the separate Render topology relay or its publisher.
- The current bus is an unauthenticated plaintext prototype. Do not bind it to `0.0.0.0`, forward ports, or expose it publicly. A remote phone/browser connection needs a separately designed and secured transport path.
- The topology socket is read-only and does not accept RP13 frames.
- RP13 remains 13 bytes. No opcode, frame layout, engine, or existing runtime file is changed by these helpers.
- Runtime state is in memory; this setup does not add persistence or claim production readiness.
