# MNP, Sentinel and Crawlway integration gate

## What is authoritative today

The LWeb Version 2 architecture document defines MNP as Machine Native Protocol: machine identity, presence, capability, intent, machine-native records, and selective hydration of missing definitions. It explicitly says the MNP-to-RP13 adapter and hydration contract are future work.

The current LWeb Map MNP semantic adapter is enabled and imports normalized node, link, and observation records into the shared topology without granting authorization. RP13 also carries a one-byte MNP bridge at byte 13 of a 14-byte packet; that byte contains only verb, polarity, and context metadata, not full topology records. Identity binding, request/response hydration, cache admission, revision/freshness checks, and relationship splicing remain separate capabilities.

The available project drafts and Box/GitHub source snapshots searched for this integration did not provide a ratified RTC0034 rendezvous profile, upgraded Sentinel policy, Crawlway growth/encounter contract, or authoritative 36/72 sigil alphabet and compound-bit mapping.

## What this implementation connects now

- Canoe signed peer announcements provide a browser/IP discovery event.
- The RPJ WebSocket rendezvous gateway binds the sender to a short-lived session and routes offers, answers, ICE candidates and close messages to a target online gateway ID.
- The browser verifies pinned Ed25519 identity and message signatures.
- The WebRTC adapter requires two explicit host policies:
  - `sentinelAuthorize(peer, context)`: default-deny authorization decision for discovery or connection.
  - `crawlwayObserve(peer, evidence)`: records verified encounter evidence without granting membership.
- These callbacks are deliberately host-injected. The browser does not treat an announcement, sigil, WebSocket subscription, or DataChannel as mesh membership.

## What is intentionally not implemented

Do not enable MNP group hydration, Sentinel group grants, Crawlway-triggered growth, or RTC0034 behavior by guessing at missing message fields. Do not reactivate the abandoned MNP federation daemon. Do not turn the older five-bit XOR challenge into the 36/72 sigil system.

The older five-bit browser challenge has been disabled in the field console. Its helper functions remain only for compatibility tests and source archaeology. No new PHY edge is recorded from it.

## Required source before implementation

The next MNP/Sentinel/Crawlway code change requires the ratified source material for:

1. RTC0034 (exact identifier/version), group rendezvous and handshake messages.
2. Sentinel identity binding, membership policy, capability grants, revocation, key rotation and lease semantics.
3. Crawlway encounter evidence, growth triggers, rate limits, provenance and rollback rules.
4. MNP group identifiers, selective hydration request/response, revision/freshness rules and cache admission.
5. The exact 36-symbol base alphabet, 72-symbol orientation/compound-bit construction, and canonical encoding vectors.

Once those artifacts are available, implement them as adapters to the existing node lifecycle and RP-13/RPJ carriers. Do not add a new frame format or a parallel identity registry.


## Transport boundary clarification

The RP13 system repository now vendors the separate MNPO wire-v3 UDP transport under `mnp/`. It carries opaque 13- or 19-byte frames and does not implement MNP semantic records, group hydration, Sentinel membership, Crawlway policy, or the topology registry. Its v3-only transport must not be treated as ratification of those still-missing semantic contracts. The existing WireGuard NAT-punch link is also preserved as a separate, opt-in carrier; it is not the MNPO wire protocol. Neither daemon is enabled by default.
