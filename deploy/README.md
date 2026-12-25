# Linux systemd deployment

These units supervise the existing RP13 processes; they do not add protocol
behavior or claim that optional transports are provisioned. Install the
repository at `/opt/rp13`, provision a canonical `anchors.bin` at
`/etc/rp13/anchors.bin`, and use a dedicated unprivileged `rp13` account.

## Process boundaries

- `rp13-bus.service` runs `lweb13_bus.py`: binary RP13 WebSocket, UDP ingress,
  status WebSocket, and (when anchors are supplied) the local topology feed.
  It binds its listeners to loopback. CDF and LoRa-link UDP ingress are
  explicitly disabled in this baseline unit until an operator provisions and
  configures those transports.
- `rp13-lweb-server.service` runs `lweb_server.py` / RPJ/1 on
  `127.0.0.1:8099`. It requires per-node RPJ HMAC keys, an Ed25519 resource
  signing seed, and an explicit Anycast caller allowlist. It stores resource
  data and optional session state under `/var/lib/rp13`.

The units are separate because the bus and RPJ HTTP gateway have different
listeners, configuration, and failure domains. Neither unit starts Graph
GossipSub, Graph publisher mTLS, Reticulum, a physical radio, or an external
reverse proxy. Configure those integrations only with their actual provisioned
credentials, trust data, and transport endpoints.

## Installation

Example for a Debian-like Linux host with systemd and Python 3.11 or newer:

```sh
sudo useradd --system --user-group --home-dir /var/lib/rp13 --create-home \
  --shell /usr/sbin/nologin rp13
sudo install -d -o root -g rp13 -m 0750 /opt/rp13 /etc/rp13
sudo install -d -o rp13 -g rp13 -m 0750 /var/lib/rp13

# Check out or copy the reviewed repository revision into /opt/rp13.
# Keep source and the virtual environment non-writable by the service user.
sudo chown -R root:rp13 /opt/rp13
sudo chmod -R g+rX,o-rwx /opt/rp13

sudo python3 -m venv /opt/rp13/.venv
sudo /opt/rp13/.venv/bin/python -m pip install --upgrade pip
sudo /opt/rp13/.venv/bin/python -m pip install -r /opt/rp13/requirements.txt

# Provision anchors.bin from the operator's approved anchor set.
sudo install -o root -g rp13 -m 0640 /path/to/approved/anchors.bin \
  /etc/rp13/anchors.bin

sudo install -o root -g rp13 -m 0640 \
  /opt/rp13/deploy/rp13-server.env.example \
  /etc/rp13/rp13-server.env
sudoedit /etc/rp13/rp13-server.env
# Replace every placeholder with real, independently generated secrets and
# the actual node/caller IDs before starting the RPJ server.

sudo install -o root -g root -m 0644 \
  /opt/rp13/deploy/rp13-bus.service \
  /etc/systemd/system/rp13-bus.service
sudo install -o root -g root -m 0644 \
  /opt/rp13/deploy/rp13-lweb-server.service \
  /etc/systemd/system/rp13-lweb-server.service

sudo systemctl daemon-reload
sudo systemctl enable --now rp13-bus.service
sudo systemctl enable --now rp13-lweb-server.service
```

Do not start the RPJ service until the example environment file's placeholders
have been replaced. Keep the real environment file root-owned, readable only by
root and the service group, and never commit it.

## Listener and exposure policy

The supplied units bind the bus WebSocket, status WebSocket, UDP ingress,
topology WebSocket, and RPJ HTTP server to loopback. They do not open public
firewall ports. The bus defaults are binary WebSocket TCP 8765, status
WebSocket TCP 8767, topology WebSocket TCP 8766, and RP13 UDP 9150. The RPJ
server listens on TCP 8099. Confirm these against the current CLI before
changing the unit.

Do not expose the RPJ server through a reverse proxy without configuring and
validating its session issuer and exact browser-origin allowlist. A loopback
bind is a local trust boundary, not a substitute for end-user authentication
when a proxy forwards external traffic. The example intentionally leaves
browser session settings commented out; the service is therefore suitable for
local administration until the operator provisions that authentication path.
When enabling it, `RPJ_SESSION_SECRET` must decode to at least 32 bytes and
`RPJ_JOIN_TOKENS_JSON` maps each one-use code to an object containing integer
`node_id` and `gateway_id` fields. Each invitation is bound to both identities.

The bus currently relays plaintext prototype frames. Its systemd sandbox does
not add encryption, peer authentication, or transport admission. Do not expose
it to an untrusted network based on the presence of a service unit.

## Operations

```sh
systemctl status rp13-bus.service rp13-lweb-server.service
journalctl -u rp13-bus.service -f
journalctl -u rp13-lweb-server.service -f
systemctl restart rp13-bus.service
systemctl restart rp13-lweb-server.service
```

Both daemons handle SIGTERM by entering their normal cleanup paths. systemd
restarts an unexpectedly failing process after three seconds; an intentional
`systemctl stop` does not trigger a restart. Persistent state lives below
`/var/lib/rp13`; back it up using a consistent application-aware procedure
before upgrades or host migration.

## Verification limits

The unit files are deployment artifacts, not evidence that a host has been
provisioned correctly. Before production use, run `systemd-analyze verify`
against both installed unit files on the target distribution, verify service
startup and stop behavior on that host, validate file ownership and secret
permissions, and test the configured listeners from the intended network
boundaries. Hardware and external transport behavior must be validated with
the actual deployed devices and peers.
