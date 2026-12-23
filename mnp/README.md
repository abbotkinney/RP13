# MNP and WireGuard node transports

This directory vendors the MNP overlay wire-v3 daemon and the existing optional
WireGuard NAT-punch link. They are transports, not a second RP13 engine and not
the MNP semantic/topology registry.

## MNP overlay daemon (wire v3 only)

- Source pin: abbotkinney/hark-lweb branch mnp-overlay-v3, commit
  ea2240888f7522fc0d9840e68044d1f4f147246d.
- lweb_mnpo.py carries opaque RP13 frames of 13 or 19 bytes over authenticated
  UDP sessions. It does not parse or modify the inner RP13 frame.
- Wire versions 1 and 2 are rejected. Wire v3 is the only implemented version.
  No v4 implementation or negotiation is present.
- Ed25519 authenticates the configured peer identity; ephemeral X25519 plus
  HKDF derives directional ChaCha20-Poly1305 and keyed-BLAKE2s keys. A 64-frame
  replay window, freshness checks, explicit peer allowlists and non-wildcard
  bind policy are retained.
- v3 deliberately rejects the untrusted v2.1 INTRO/CANDIDATES/PUNCH_SYNC types.
  The code does not use public STUN, public relays, or port spraying.

Run the host tests from the RP13 root:

    python -m unittest discover -s tests -p 'test_mnpo.py' -v

The daemon is vendored and packaged as an optional node transport, but its receive callback is not yet connected to UnifiedRP13Engine or the live topology map. It is not the Phase 2 physical-link selection; Reticulum remains the single selected carrier for that gate.

lweb_mnpotest.py is the node-side loopback-only boot test. It needs the node's
existing $LWEB_STATE/node_ed25519.key (0600); it does not generate a new
identity. The overlay daemon remains off unless lweb.mnpo.enable is set and
the configured JSON file exists.

## NAT punching is preserved separately

lweb_wg.py retains the kernel WireGuard link and rendezvous endpoint exchange
from the same source pin. It is deliberately a separate transport from MNPO:
WireGuard performs direct UDP hole punching via an allowlisted rendezvous node;
the rendezvous returns observed endpoints and forwards no data. This preserves
the existing NAT-punch mechanism without adding it to MNPO wire v3.

WireGuard is off by default. Enabling it requires a dedicated uplink NIC and
an explicit config file. The daemon moves that NIC into the lwebwan network
namespace before creating the WireGuard interface. Do not enable it on a host
whose only uplink is also carrying the L-Web server unless that network move is
intentional.

The upstream Hark-LWeb KVM workflow for the pinned source passed:
- MNPO in-guest loopback test: 11/11.
- WireGuard NAT lab: rendezvous 3/3, node A 4/4, node B 3/3; direct peer endpoints
  were learned through the rendezvous, the frame/ack crossed the tunnel, and
  the rendezvous did not forward traffic.

Those are VM/NAT-lab results, not a physical two-radio or real-internet test.
