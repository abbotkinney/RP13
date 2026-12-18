# L-Web MCP v2 — Setup (2026-12-17)

One file, no dependencies, Python 3.9+. Six read-only tools: json_to_frame,
frame_to_json, inspect_frame, compose, simulate_mesh, describe_lweb. Nothing is
transmitted, stored or fetched.

## Local (stdio), for a client on the same machine
    python3 lweb_mcp_v2.py

## HTTP on this machine only
    python3 -c "import secrets;print(secrets.token_urlsafe(32))" > ~/.lweb-token
    chmod 600 ~/.lweb-token
    LWEB_TOKEN_FILE=~/.lweb-token python3 lweb_mcp_v2.py --http
Endpoint: http://127.0.0.1:8080/mcp, header `Authorization: Bearer <token>`.
To rotate, put the new token on a second line, switch clients, then delete the old line.

## From your other devices
- **Tailscale:** `--host 100.x.y.z` (your tailnet IP). Allowed without TLS
  because Tailscale already encrypts the link.
- **SSH tunnel:** keep the default and run `ssh -L 8080:127.0.0.1:8080 you@host`.
- **Anything else:** add `--tls-cert cert.pem --tls-key key.pem`.
Behind a name, add `--allow-host name:port` so the Host check accepts it.

## Docker
    docker build -t lweb-mcp .
    docker run -d -p 127.0.0.1:8080:8080 --read-only --cap-drop ALL \
      --security-opt no-new-privileges \
      -v ~/.lweb-token:/run/secrets/lweb:ro -e LWEB_TOKEN_FILE=/run/secrets/lweb lweb-mcp

## What it refuses
- Binding all interfaces without `--allow-plaintext`; any non-loopback bind
  without TLS, Tailscale or that flag; `--open` anywhere but loopback.
- Missing tokens, tokens under 32 characters, a token file others can read.
- Tokens or anything else in the URL; wrong Host or Origin (DNS rebinding);
  non-JSON bodies, chunked bodies, bodies over 64 KB, batches over 16.
- Out-of-range or wrong-type numbers, unknown arguments, nonzero ref_id,
  EXECUTION without `allow_execution: true`, and any command phrased in English.
- Ten bad tokens from one IP locks it out for 15 minutes.

## Tested
42 automated checks pass (test_lweb_mcp_v2.py): codec round trips, every
rejection above, stdio, HTTP auth and rotation, lockout, slow-client timeout,
TLS, and that no token reaches the log. Docker image not built (no Docker here).
