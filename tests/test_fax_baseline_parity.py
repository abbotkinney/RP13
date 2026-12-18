"""Shared vectors: the Python and JS reference engines must agree on FAX baseline rules."""
import json, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import rp13_state_engine as se

V = json.loads((ROOT / "conformance" / "fax_baseline_vectors.json").read_text())


def test_fax_baseline_vectors():
    for s in V["sequences"]:
        e, peer, got = se.StateEngine(bytes(8)), None, []
        for i, (op, body) in enumerate(s["steps"]):
            f = bytes.fromhex(op + body)
            if f[0] == 1:
                peer = int.from_bytes(f[1:3], "big")
            r = e.apply(f, i * 10, peer if f[0] in (0x11, 0x12) else None)
            got.append(r.reason.value if isinstance(r.reason.value, str) else r.reason.name)
        assert got == s["expect"], s["name"]
