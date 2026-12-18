"""Generate the draft's test vectors from the reference codec and engine. Deterministic."""
import json, sys
import pathlib, hashlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import rp13_codec as c
from rp13_state_engine import StateEngine
B32 = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
def sigil(b):
    h = int.from_bytes(hashlib.sha256(b).digest()[:4], "big") >> 2
    return "".join(B32[(h >> (5 * i)) & 31] for i in range(5, -1, -1))
H = lambda b: b.hex()
enc = [
 ("HELLO", c.pack_hello(0x1234, c.CAP_WEB | c.CAP_FAX, 0xDEADBEEF, 3600)),
 ("KEYFRAME", c.pack_keyframe(0x1234, 339850000, -1184695000, 7)),
 ("TABLE_PTR", c.pack_table_ptr(0, 120, -45, 3, b"\x01\x02\x03\x04")),
 ("FAX_DELTA", c.pack_fax_delta(5, bytes([0x80, 0, 0, 0, 0, 0, 0, 0, 0, 0x01]))),
 ("WEB_OPEN", c.pack_web_open(1, 0xB1, 0x1234, 0, 0, "BELL")),
 ("WEB_PATCH", c.pack_web_patch(1, 1, 0, "hi")),
 ("WEB_ACTION", c.pack_web_action(1, 1, 100, b"MF1RX5\x00\x2a")),
 ("WEB_PATCH_EX", c.pack_web_patch_ex(0x1234, 1, 1, "Venice")),
]
neg = [
 ("short frame (12 bytes)", bytes(12)),
 ("version 1 header", bytes([0x41]) + bytes(12)),
 ("unknown opcode 0x3F", bytes([0x3F]) + bytes(12)),
 ("KEYFRAME latitude out of range", bytes([0x10, 0x12, 0x34]) + (900000001).to_bytes(4, "big") + bytes(6)),
 ("WEB_OPEN slug not ASCII", bytes([0x20, 1, 0xB1, 0x12, 0x34, 0, 0]) + b"\xff" * 6),
]
# admission sequence
e = StateEngine(c.pack_anchor(339850000, -1184695000))
e.register_template(0xB1, slots=(1,), actions=(1,))
seq_frames = [
 ("WEB_PATCH_EX before its page exists", c.pack_web_patch_ex(0x1234, 1, 1, "early"), 0, None),
 ("WEB_OPEN with an unknown template", c.pack_web_open(1, 0x55, 0x1234, 0, 0, "X"), 0, None),
 ("WEB_OPEN page 1, template 0xB1", c.pack_web_open(1, 0xB1, 0x1234, 0, 0, "BELL"), 0, None),
 ("WEB_PATCH_EX slot 1", c.pack_web_patch_ex(0x1234, 1, 1, "Venice"), 10, None),
 ("WEB_PATCH_EX slot 9 (not in template)", c.pack_web_patch_ex(0x1234, 1, 9, "x"), 20, None),
 ("WEB_ACTION button 1 from node 100", c.pack_web_action(1, 1, 100, b"go"), 30, None),
 ("WEB_ACTION sender 0 (reserved)", c.pack_web_action(1, 1, 0, b"go"), 30, None),
 ("FAX_DELTA from a peer never heard", c.pack_fax_delta(0, bytes(10)), 40, 0x2222),
 ("HELLO node 0x2222, FAX capable", c.pack_hello(0x2222, c.CAP_FAX, 0, 1), 50, None),
 ("FAX_DELTA row 0 bound to 0x2222", c.pack_fax_delta(0, b"\xff" + bytes(9)), 60, 0x2222),
 ("FAX_DELTA row 60 (out of bounds)", c.pack_fax_delta(60, bytes(10)), 70, 0x2222),
 ("WEB_PATCH_EX after the 60 s page lease", c.pack_web_patch_ex(0x1234, 1, 1, "late"), 60_100, None),
]
seq = []
for label, f, t, peer in seq_frames:
    if label.startswith("HELLO") and peer is None:
        pass
    out = e.apply(f, t, peer) if peer is not None else e.apply(f, t)
    if label.startswith("HELLO node 0x2222"):
        e.install_fax_baseline(0x2222, bytes(600))  # profile step: receiver installs blank baseline
    seq.append({"label": label, "t_ms": t, "peer": peer, "frame": H(f), "result": out.reason.value})
sig = {"content_utf8": "Venice Beach mesh says hi. Sigils all the way down.",
       "sigil": sigil("Venice Beach mesh says hi. Sigils all the way down.".encode())}
json.dump({"encode": [{"opcode": n, "frame": H(f), "decoded": {k: (v.hex() if isinstance(v, bytes) else v) for k, v in c.decode(f).items() if k not in ("body",)}} for n, f in enc],
           "reject": [{"label": l, "frame": H(f), "decodes": c.decode(f, strict=False) is not None} for l, f in neg],
           "admission": seq, "sigil": sig, "anchor_crc32": c.anchors_crc32(c.pack_anchor(339850000, -1184695000))},
          open(pathlib.Path(__file__).with_name("vectors.json"), "w"), indent=1)
print("wrote vectors.json:", len(enc), "encode,", len(neg), "reject,", len(seq), "admission steps")
