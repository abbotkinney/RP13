# WireGuard link (`lweb-wg`) — off by default

The user's Harmony docs call this the "smart WireGuard / MNP NAT-punching link on UDP 9130".
On the node it is **real kernel WireGuard** on UDP 9130 plus a tiny JSON endpoint exchange.
It is **not MNP** on the wire (RP13's `0x4D` is a JSON topology bundle; see
docs/harmony/REVIEW.md). `harmony_mnp_wg.c` from the doc is not used: it does not implement
WireGuard, binds 0.0.0.0 and hard-codes its key.

**Why kernel WireGuard:** audited Noise IK + Curve25519 + ChaCha20-Poly1305 with replay
windows and rekeying, peers allowlisted by public key in the kernel, and no hand-written crypto.

## Switch

NixOS option `lweb.wireguard.enable` (default **false**). With it off the image has no
`lweb-wg` unit, no wg module loaded by us, no interface and no socket — the default image and its
`wildcard_binds=none` check are unchanged. The flake builds an extra test image with it on:
`.#runner-x86_64-guest-wg`. Even with it on, nothing happens until a link config is supplied.

## Keys

Curve25519 private key from the kernel RNG on first boot, base64 in
`/var/lib/lweb/wg_x25519.key` (0600) on the state volume next to `node_ed25519.key`. Reboot →
same key; wipe → new key. Only the public key is printed (`WG key generated|loaded pubkey=…`).

## Binding (never 0.0.0.0 in the node's namespace)

Kernel WireGuard always binds its UDP port on every address of the namespace it was created in.
So `lweb-wg` moves the uplink NIC into a private network namespace `lwebwan`, creates `wg0`
*there* (its socket stays there, where the only interface is that NIC), then moves `wg0` into the
main namespace and gives it its tunnel address. The main namespace has no UDP socket for it, and
`lweb-health` still reports `wildcard_binds=none`. Nothing else runs in `lwebwan`.

## Peers, allowlist

Peers are listed by public key with one /32 tunnel address each. WireGuard drops anything that
does not authenticate as one of them; nothing can add a peer at runtime. No tokens, no URLs.

## Hole punching (no third-party relay)

One of the user's own nodes is the rendezvous (`serve_rendezvous`). Every node keeps a session
with it (keepalive 5 s), so the rendezvous sees each node's reflexive (NAT-mapped) endpoint in its
own `wg show` table. Nodes ask it over the tunnel — UDP `<rendezvous wg ip>:9131`, bound to that
address only, answered only to allowlisted tunnel addresses — and set each peer's endpoint to the
answer. Both sides send, both NAT mappings open, and the peers talk **directly**. The rendezvous
forwards nothing (`ip_forward=0`, /32 AllowedIPs). No public tunnel service, no relay.

Works for NATs with endpoint-independent mapping (Linux MASQUERADE, most home routers). It will
not work through a symmetric NAT (would need a relay, which is out of scope).

## Band router over the link

When the link is up, `lweb-bandrouter` also listens on the `wg0` address (e.g.
`ws://10.77.0.3:8915/`), allowed by the guest firewall on `wg0` only and by the unit's
`IPAddressAllow=localhost 10.77.0.0/24`. Same frames, same rules (BAND-ROUTER.md).

## Config (host → guest, fw_cfg `opt/lweb/wg`, public data only)

```json
{"nic_mac": "02:4c:57:00:00:0a", "nic_addr": "192.168.1.10/24", "gateway": "192.168.1.1",
 "wg_addr": "10.77.0.2/24", "listen_port": 9130, "keepalive": 5,
 "peers": [{"name": "r", "pub": "<base64>", "wg_ip": "10.77.0.1", "endpoint": "10.99.0.1:9130"},
           {"name": "b", "pub": "<base64>", "wg_ip": "10.77.0.3"}],
 "rendezvous": "10.77.0.1", "serve_rendezvous": false}
```
`{"mode": "keygen"}` only makes/loads the key and prints the public key.

## KVM CI (`wireguard-nat` job)

`tools/wg_nat_lab.sh` builds, on the runner: a "public" bridge with the rendezvous R
(10.99.0.1); guest A behind NAT1 (192.168.1.10 → 10.99.0.11) and guest B behind NAT2
(192.168.2.10 → 10.99.0.12). Each NAT is a namespace doing MASQUERADE and dropping unsolicited
inbound. Boot 1: three keygen boots. Boot 2 (same state = reboot): all three at once. Checked: key
reloaded unchanged, socket in `lwebwan`, R saw both reflexive endpoints, A's endpoint for B is
NAT2's public address (and B's for A is NAT1's) = direct punched path, a 915MHz frame from A
reaches B's router over wg0 and B's ack comes back, B's 868MHz client gets nothing, R does not
forward, `wildcard_binds=none`, HEALTH OK.

**Not tested:** symmetric NAT, IPv6, real internet paths, roaming between networks, more than two
peers, real hardware.
