# Re-read and shutoff nozzles

## Frames are reverse pointers
An RP-13 frame rarely carries the thing itself. It points back at something the receiver already holds: an anchor table (TABLE_PTR), a template (WEB_OPEN), an open page and slot (WEB_PATCH and WEB_PATCH_EX), a dictionary word (atom slots), a fax baseline (FAX_DELTA) or a peer's HELLO. The receiver rebuilds the page from what it holds.

The engine on RP13 `main` applies a pointer only when its target is present, and otherwise drops it (`DROP_PREREQ_MISMATCH`). Over a mesh, pointers arrive out of order, so until now a patch that beat its page was lost for good.

## Re-read (`reread.py`, `reread.js`)
- A pointer whose target is missing is **parked**, not lost. Up to 256 are kept for 60 seconds each.
- Its target is **asked for once** (`template:0xc1`, `page:42:7`, `hello:9` and so on), so a carrier can fetch it, for example by Bell.
- Whenever anything new applies, or you install something by hand, every parked pointer is **re-read**, oldest first, until nothing more resolves. Chains resolve in one pass.
- The engine is unchanged. Every re-read goes through the same admission gates, so the gate is still only at commit.

## Shutoff nozzles (`nozzle.js`, used by Canoe Spaces)
- **Per sender**: 120 frames a minute. A sender that keeps overflowing is shut off for 5 minutes, then let back in.
- **Everyone together**: 600 frames a minute, so a crowd can't drown a phone.
- **Answers**: a 13-byte ask can't trigger an unlimited answer. Each space is answered at most once per 10 seconds, with at most 6 full answers a minute. Replying "not here" is always free.
- **Master shutoff**: **Stop all** in Spaces closes everything, in and out, until you turn it back on.
- **Sizes** were already capped: 13-byte frames, about 1.5 KB per space, 165-byte MeshCore and 233-byte Meshtastic packets, and 4 KB MNP bundles.

## Proven
- Python, against RP13 `main`'s engine: a patch before its open, an open before its template, a chain, fax rows before HELLO, bounds and expiry, asking once per target, and malformed frames never parked.
- JavaScript, in Canoe: a Bell reply delivered fully backwards still opens the space byte for byte, while the engine alone loses it. Also covered: floods throttled and shut off, the crowd ceiling, the master switch and answer caps.

## Audit of the "Woz" review (2026-12-18)
| Idea | Verdict |
|---|---|
| Send each parent with its pointers, parent first | **Adopted.** Bell replies and HAVE beacons lead with their parent. Re-read stays for multi-packet transfers and loss. |
| HAVE flags so neighbors know who carries what | **Adopted** with no wire change: a WEB_OPEN with template 0xB3 whose 6-letter tag is the space's address. Canoe sends them when a radio connects. |
| Don't fail a whole space on one lost chunk | **Adopted** as resume: chunks heard on any ring are kept, so a retry only fills the gaps. |
| Put position inside HELLO | **Discarded.** HELLO's 12 bytes are full. The reverse works: HELLO and KEYFRAME go back to back in one packet. |
| Per-packet checksum | **Discarded.** MeshCore and Meshtastic already check each packet, the address checks the whole space, and resume covers loss. |
| HELLO_ECHO, retire WEB_PATCH, one lease | **Held for the RFC.** Each changes the wire, so the owner decides. |
