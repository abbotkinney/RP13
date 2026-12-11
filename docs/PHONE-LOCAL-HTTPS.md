# Free local HTTPS + WSS for the RP13 phone viewer

No hosted WebSocket vendor or account is required. Use the existing Python WebSocket broadcaster on loopback and Caddy's local CA for HTTPS/WSS on the trusted LAN.

## 1. Start the RP13 binary broadcaster

From the RP13 repository root:

```sh
python -m pip install -r requirements.txt
python live_bridge.py --simulate --host 127.0.0.1 --port 8765
```

The bridge is deliberately bound to loopback. Caddy is the only LAN-facing endpoint.

## 2. Start Caddy with its local CA

Install the free Caddy binary from its official distribution, then run:

```sh
export RP13_ROOT="$PWD"
export RP13_HOST="192.168.1.10"  # replace with the host computer's LAN IP
caddy run --config deploy/Caddyfile
```

The page is now served at `https://192.168.1.10:8443/index.html` (replace the example IP with RP13_HOST). The same origin proxies `wss://192.168.1.10:8443/ws` to the Python server. Caddy issues a local certificate for the configured host name/IP.

Caddy's internal CA creates a local root certificate. To remove the browser certificate warning and enable WebGPU on the phone, install/trust Caddy's local root certificate on that phone. The certificate is generated locally; no domain registration or hosted certificate account is required. Keep the private CA key on the host and do not share it.

Caddy stores its local CA under its data directory, commonly:
- Linux: `~/.local/share/caddy/pki/authorities/local/root.crt`
- macOS: `~/Library/Application Support/Caddy/pki/authorities/local/root.crt`
- Windows: `%AppData%/Caddy/pki/authorities/local/root.crt`

The exact path depends on the Caddy data directory configured on the host.

Copy root.crt to the phone using a trusted local transfer. On Android, open Settings → Security & privacy (wording varies) → More security settings → Encryption & credentials → Install a certificate → CA certificate, then select root.crt and accept the system warning. This installs a local trust anchor; keep the matching Caddy CA private key on the host only.

## 3. Connect from the phone

1. Put the phone and host on the same trusted Wi-Fi/LAN.
2. Open `https://COMPUTER-LAN-IP:8443/index.html`.
3. Trust the host's Caddy local root CA if the browser requests it.
4. The viewer pre-fills `wss://COMPUTER-LAN-IP:8443/ws`; press Connect WebSocket.

The map uses interactive OpenStreetMap raster tiles and requires internet access for new tiles. The RP13 WebSocket itself is local and works without a hosted service. Offline map tiles require a separately licensed/self-hosted tile source.

## Security notes

- Do not port-forward 8443 or 8765 to the public internet.
- Caddy TLS protects the LAN connection, but the current RP13 broadcaster does not authenticate peers or authorize commands.
- The Python broadcaster remains on 127.0.0.1; only Caddy is reachable from the LAN.
- If the host firewall is enabled, allow TCP 8443 only from the trusted local network.
