# L-Web codex v1

One runtime, many wires. The codex is the on-ramp into the RP13 engine on RP13 `main`. Every carrier keeps its own bytes, and one profile byte says what each item is. A versioned table (`codex.json`) maps that byte to a codec and a route into the runtime.

## Why

- RP13's `UnifiedRP13Engine` takes the profile from "trusted session context" and never guesses it from length. The codex is that context, carried in the packet.
- MNP's adapter is a semantic import (`lweb.mnp/1`) with no binary transport yet. The codex gives it one, without changing the bundle.
- Several items fit in one radio packet, which is the airtime win: 16 RP-13 frames fit in one Meshtastic private-port packet.

## Wire

```
batch = codex_version(u8 = 1)  item*  [0x00 padding to the end]
item  = profile(u8) payload                  fixed-length profiles
      | profile(u8) length(u16 BE) payload   variable-length profiles
```

| Byte | Profile | Length | Goes to |
|---|---|---|---|
| 0x00 | pad | until the end, all zero | nothing |
| 0x0D | rp13-v1 | 13 | `process_frame(profile="rp13-v1")`, unchanged canonical frame |
| 0x13 | rp13e | 19 | `process_frame(profile="rp13e")`, the protected-adapter slot |
| 0x4D | mnp/1 | 1 to 4096, UTF-8 JSON | `import_mnp(bundle)` |
| 0xFF | reserved | n/a | stop |

The byte values are mnemonic: 13 and 19 are the frame lengths, and 0x4D is "M".

## Rules

1. **No guessing.** The profile byte decides, never the length or the first payload byte.
2. **Keep the good part.** Decoding stops at the first problem (UNKNOWN_PROFILE, TRUNCATED, BAD_LENGTH, NONZERO_AFTER_PAD, UNSUPPORTED_CODEX_VERSION or EMPTY) and returns every item before it, plus the error and its offset.
3. **Wires are untouched.** RP-13 frames pass byte-for-byte. The codex adds one byte per item and one per batch.
4. **Safeguards are adapters.** An RP-13E item reaches whatever protected adapter is installed. With none installed it's reported as `protected_profile_not_installed` and never falls back to v1.
5. **Same table everywhere.** Peers compare the first 8 hex digits of SHA-256 over the canonical table (`digest`). v1's digest is `8059824a`.

## Adding a codec

Add a row to `codex.json` with a new byte, regenerate the vectors (`RP13_DIR=... python3 tools/make_vectors.py`), and both runtimes pick it up. Never reuse or reassign a byte; bump `version` only for a change that breaks old readers.

## Proven

- 14 shared vectors with the same results in Python and JavaScript, including the digest.
- Against RP13 `main`: frames reach the engine and apply, RP-13E routes to the adapter slot and is accepted once an adapter plugs in, MNP bundles land in the shared topology, and a full 80x60 fax (HELLO + 60 rows) crosses in 4 packets of 233 bytes or less and rebuilds byte-for-byte.
- Software only. No radio has carried a codex batch yet.

## Resource reverse-pointer handoff

The host-side Resource Engine already maintains reverse dependency membership
as `dependency RID -> dependent resource RIDs`. The LWeb map runtime projects
that index as directed `resource-reverse-pointer` links, pointing from the
referenced resource back to each dependent resource.

The runtime exports these identities and links as an `lweb.mnp/1` semantic
bundle. The intended Codex profile `0x4D` handoff is to carry that bundle
unchanged to `import_mnp(bundle)`; the transport integration is not yet
wired. On receipt, the topology adapter namespaces imported records as
`mnp:` and keeps their evidence declared, their state discovered, and their
authorization not-authorized. They are resource references, not routes.

A receiver may resolve an imported resource pointer only against its own
Resource Engine. It validates the canonical `lweb://` name, recomputes its
RID, and matches the advertised content CID and manifest revision before
local resolution. This is a software-level semantic contract; it does not
claim that the MNPO UDP overlay or a physical radio carried the bundle.
