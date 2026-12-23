# MNP transport source provenance

Upstream repository: https://github.com/abbotkinney/hark-lweb
Upstream branch: mnp-overlay-v3
Exact upstream commit: ea2240888f7522fc0d9840e68044d1f4f147246d
Upstream KVM workflow: https://github.com/abbotkinney/hark-lweb/actions/runs/50757394622

## Vendored source

| RP13 path | Upstream path | Source blob |
|---|---|---|
| mnp/lweb_common.py | node/lweb_common.py | d93a8c7d13749cd1b3f4af4b92f579928f463aa9 |
| mnp/lweb_mnpo.py | node/lweb_mnpo.py | 6539a015a6d4f8a7271a11e140b24b63055f35fc |
| mnp/lweb_mnpotest.py | node/lweb_mnpotest.py | fbf66cd22213f1770ec957e416d6fb93eb764756 |
| mnp/MNP-OVERLAY-V3.md | stateless/MNP-OVERLAY-V3.md | 225f468e546d89346d954151b2fa7908849d7ec9 |
| mnp/WIREGUARD-LINK.md | stateless/WIREGUARD-LINK.md | b764ea5ec3e177a399bbac5ccf22582191176717 |
| tests/test_mnpo.py | tests/test_mnpo.py | d859d1f8bf3598fa068f4b3699235b02601e05d3 |

The host test's import path was changed from node/ to mnp/ because the source
is now part of the RP13 system repository.

## Integration-only changes

- mnp/lweb_wg.py preserves the upstream WireGuard setup and NAT-punch behavior.
  Its two imports of the unrelated lweb_seal._sd_notify helper were replaced
  with a small stdlib AF_UNIX datagram notifier. No WireGuard configuration,
  key, packet, or NAT traversal behavior was changed.
- nix/mnp.nix is RP13-specific packaging. MNPO and WireGuard services are
  disabled by default. MNPO requires an existing node_ed25519.key and explicit
  peer/bind configuration. WireGuard requires an explicit config and a
  dedicated uplink NIC because it moves that NIC into the lwebwan namespace.

## Validation evidence

The upstream KVM workflow passed:
- MNP overlay v3 loopback boot tests: 11/11.
- WireGuard NAT lab: rendezvous 3/3, peer A 4/4, peer B 3/3.

RP13 CI at the integration commit runs all 23 host tests from test_mnpo.py as
part of the 403-test Python suite and evaluates both optional NixOS service
configurations. This is software/VM evidence only, not a physical-radio or
real-internet acceptance test.

Do not update these files by copying a sibling branch wholesale. Review the
upstream diff, update this exact pin, and rerun RP13 Python and NixOS CI.
