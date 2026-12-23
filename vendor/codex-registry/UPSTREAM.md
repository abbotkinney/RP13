# Vendored Codex profile registry

Source repository: https://github.com/abbotkinney/hark-lweb
Source commit: 23e7ea23b120a92962b3538c2537efb5bb4cac73

The files in codex/ and reread/ are copied from this exact Hark-LWeb revision.
They are retained as a read-only protocol/profile registry reference inside the
RP13 system repository. The current registry assigns Codex byte 0x4D exclusively
to mnp/1. HELLO_ECHO has no assigned opcode/profile and remains held for
RFC-owner review.

Do not change this vendored copy independently. Review the upstream diff, update
the provenance commit, and run the RP13 registry guard before changing the pin.
