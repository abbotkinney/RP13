# MNP overlay transport - wire v3, multi-path (node/lweb_mnpo.py)

Port of the user's "MNP Overlay v2.1" design (Drive, Lweb/MNP/transport, 2026-12-20), rebuilt
after review (docs/mnp-overlay/REVIEW.md). Carries opaque 13- or 19-byte MNP/RP13 frames between
configured peers over UDP. It never parses frames, adds no RP13 opcode (RP13 stays pinned at
72c6b1bc55d775e596c84aec1f8bb20b1f088869) and never touches a radio band, so the band rules
(third-party radios receive-only; ham bands plain text + callsign, refused while the callsign
is unset) are unaffected.

## Status on the node
- **Off by default.** The image has no overlay daemon unit; `lweb_mnpo.py main()` opens no
  socket unless a config is supplied (`LWEB_MNPO_CONFIG` or fw_cfg `opt/lweb/mnpo`).
- `lweb-mnpotest` (oneshot, every boot) runs three peers on 127.0.0.1 inside a systemd
  PrivateNetwork namespace (loopback only) and closes every socket before exiting.
- Health line: `mnpo=<daemon state>/<test verdict>/<pass>/<total>`, e.g. `mnpo=off/PASS/11/11`;
  HEALTH OK requires the test to PASS. `wildcard_binds=none` is unchanged.

## Wire
13-byte header, same layout as the Drive code: `"MNPO" | ver u8 = 3 | type u8 | bridge_id u16 | seq u32 | path_id u8`.
Every type has a fixed body size; anything else is rejected.

| type | name | body | total |
|------|------|------|-------|
| 1 | HELLO | eph_x25519[32] nonce_i[16] ts_ms u64, Ed25519 sig[64] over "lweb-mnpo-v3/hello\0" + header + body | 133 |
| 2 | HELLO_ACK | eph_r[32] nonce_i[16] nonce_r[16], sig over "lweb-mnpo-v3/ack\0" + header + body + eph_i | 141 |
| 3 | FRAME | nonce[12] + ChaCha20-Poly1305(frame 13/19 B, aad = header) | 54 / 60 |
| 4 | KEEPALIVE | keyed BLAKE2s-128 tag over header (person "MNPO3ka") | 29 |
| 5 | PATH_PROBE | kind u8 (0 req / 1 resp) t_ms u64 + BLAKE2s-128 tag (person "MNPO3pr") | 38 |

- Types 6/7/8 (v2.1 INTRO/CANDIDATES/PUNCH_SYNC): rejected, reason `unsupported_v21_<name>`.
- **Old wire**: version byte 1 or 2 is **rejected, not decoded**, with reason `old_wire_v1` /
  `old_wire_v2` (counted in `stats`, returned by `Node.handle`); nothing is sent back.
- Drive v2.0/v2.1 packets carry version 3 too but are not interoperable: their HELLO/ACK have no
  timestamp (rejected `truncated`) and their keys could never match anyway.

## Handshake and keys
- Identity: Ed25519. The node signs with its existing `$LWEB_STATE/node_ed25519.key` (must be 0600).
  Peers are configured by public key; there is no runtime peer admission.
- HELLO is sent with ONE ephemeral key + nonce on every path of the peer. The responder answers a
  duplicate of the same HELLO (other path, retransmit) with the identical ACK, so multi-path
  handshakes converge.
- Simultaneous open: if both ends have a HELLO outstanding, the lower bridge_id's HELLO wins.
- Freshness: HELLO timestamp within +/-120 s of the receiver's wall clock, nonce cache against
  replays (a replayed HELLO never resets a session).
- Keys: HKDF-SHA256(X25519 shared, salt = BLAKE2s(eph_i|eph_r|nonce_i|nonce_r), info =
  "lweb-mnpo-v3 session" + sorted bridge ids) -> separate AEAD and MAC keys per direction.
- Replay: per-session send counter in `seq`; 64-entry sliding window on receive, committed
  only after the tag verifies.

## Paths
- Endpoints are IPv4 literals (`ip:port`); hostnames, 0.0.0.0, multicast and broadcast are refused.
- `allow_from` (default: /32 of each endpoint IP; 0.0.0.0/0 refused): datagrams from anywhere else
  are dropped before any crypto. An authenticated datagram from an allowed address that matches no
  configured path becomes a *learned* path (max 4; e.g. a NAT-rewritten port).
- Liveness: every path is probed each `probe_interval`; a path is up while it has been heard from
  and fewer than 3 of our probes on it went unanswered. A probe reply counts only for the path it
  came back on (same address). `best_path` = up paths by RTT, else the most recently heard.
- Bind: `127.0.0.1`, or an IPv4 address passed explicitly in `bind_allow`. Wildcards refused.

## Dropped from the Drive design (and why)
STUN (public third-party server), relay candidates (no public relays), birthday port spray,
INTRO (did not introduce), CANDIDATES (would let a peer point us at arbitrary addresses),
PUNCH_SYNC (replayable, thread per packet), cleartext-MAC frame mode, v2.0 Oracle peer signatures.

## Not tested
Real radios (none involved), real multi-host internet / NAT paths (only 127.0.0.1, in-memory
fabrics and a local UDP forwarder standing in for a second path), clock skew between real hosts,
the daemon `main()` with a live config, IPv6.
