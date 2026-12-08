#!/usr/bin/env python3
"""Golden-vector and Postel receiver fuzzer for RFC0001-DRAFT."""
import json, random, struct, unittest
from pathlib import Path
import rp13_codec as codec
from rp13_dump import decode_rp13
ROOT=Path(__file__).resolve().parent
class Conformance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=json.loads((ROOT/"vectors.json").read_text())
    def test_all_vectors(self):
        for v in self.data["vectors"]:
            with self.subTest(vector=v["name"]):
                raw=bytes.fromhex(v["hex"])
                self.assertEqual(len(raw),13 if v["expected"].get("action")!="DROP" else 13)
                got=codec.decode(raw,strict=False)
                # The human-readable dissector must also tolerate every
                # canonical vector, including reserved-version frames.
                rendered=decode_rp13(raw)
                self.assertIsInstance(rendered,str)
                self.assertTrue(rendered)
                exp=v["expected"]
                if exp.get("action")=="DROP":
                    self.assertIsNone(got); continue
                self.assertIsNotNone(got)
                self.assertEqual(got["version"],exp["ver"])
                self.assertEqual(got["opcode"],int(exp["opcode"],16))
                for key in ("node_id","caps_mask","uptime_s","lat_e7","lon_e7","tick","anchor_idx","dx_i16","dy_i16","state_id","row_y","page_id","tpl_id","theme","flags","slot_id","chunk_idx","sender_id"):
                    if key in exp: self.assertEqual(got[key],exp[key])
                if "table_hash" in exp: self.assertEqual(got["table_hash"],int(exp["table_hash"],16))
                if "aux_hex" in exp: self.assertEqual(got["aux"].hex(),exp["aux_hex"])
                if "xor_mask_hex" in exp: self.assertEqual(got["xor_mask"].hex(),exp["xor_mask_hex"])
                if "slug_short" in exp: self.assertEqual(got["slug_short"],exp["slug_short"])
                if "utf8_text" in exp: self.assertEqual(got["utf8_bytes"].rstrip(bytes([0])).decode(),exp["utf8_text"])
                if "arg_ascii" in exp: self.assertEqual(got["arg_bytes"].rstrip(bytes([0])).decode(),exp["arg_ascii"])
    def test_cross_runtime_invariants_are_locked(self):
        rules = self.data["runtime_invariants"]
        self.assertEqual(rules["multibyte_endianness"]["wire"], "big-endian")
        self.assertIn("false means big-endian", rules["multibyte_endianness"]["browser"])
        self.assertEqual(rules["crc32"]["check_result_hex"], "CBF43926")
        self.assertEqual(codec.anchors_crc32(b"123456789"), 0xCBF43926)
        self.assertIn("monotonic", rules["clock_ms"]["rule"])

    def test_admission_vectors_have_canonical_outcomes(self):
        expected = {
            "APPLIED", "DROP_MALFORMED", "DROP_BAD_ID", "DROP_AMBIGUOUS_HOST",
            "DROP_PREREQ_MISMATCH", "DROP_OUT_OF_BOUNDS", "DROP_EXPIRED_LEASE"
        }
        cases = self.data.get("admission_vectors", [])
        self.assertGreaterEqual(len(cases), 4)
        for case in cases:
            with self.subTest(vector=case["name"]):
                self.assertIn(case["expected"], expected)
                self.assertIsInstance(case["frame"], dict)
                self.assertIn("op", case["frame"])
                self.assertIsInstance(case["setup"], list)
                self.assertTrue(all(isinstance(item, dict) for item in case["setup"]))

    def test_atom_payload_vectors(self):
        from atom_dictionary import AtomDictionary
        for vector in self.data.get("atom_payload_vectors", []):
            with self.subTest(vector=vector["name"]):
                dictionary, _ = AtomDictionary.compile(
                    vector["dictionary"], version=vector["dictionary_version"])
                payload = bytes.fromhex(vector["payload_hex"])
                if vector["expected"] == "APPLIED":
                    self.assertEqual(dictionary.decode_slot(payload),
                                     vector["expected_text"])
                else:
                    with self.assertRaises(ValueError):
                        dictionary.decode_slot(payload)

    def test_state_engine_admission_vectors(self):
        import rp13_codec as c
        from rp13_state_engine import ApplyResult, StateEngine

        anchors = c.pack_anchor(340000000, -1184000000)
        for vector in self.data.get("admission_vectors", []):
            with self.subTest(vector=vector["name"]):
                engine = StateEngine(
                    anchors,
                    peer_lease_ms=vector.get("peer_lease_ms", 45000),
                    page_lease_ms=vector.get("page_lease_ms", 60000),
                )
                engine.register_template(1, slots={1, 2}, actions={1})
                now = vector["initial_now_ms"]
                local_hash = engine.anchor_hash

                def build(spec):
                    op = spec["op"]
                    if op == "HELLO":
                        value = spec["table_hash"]
                        if value == "$LOCAL_CRC32":
                            value = local_hash
                        elif value == "$LOCAL_CRC32_XOR_1":
                            value = local_hash ^ 1
                        return c.pack_hello(spec["node_id"], 0, value, 1)
                    if op == "WEB_OPEN":
                        return c.pack_web_open(spec["page_id"], spec["template_id"],
                                               spec["node_id"], 0, 0, "node")
                    if op == "WEB_PATCH":
                        return c.pack_web_patch(spec["page_id"], spec["slot_id"],
                                                spec.get("chunk_idx", 0), spec.get("value", ""))
                    if op == "WEB_PATCH_EX":
                        return c.pack_web_patch_ex(spec["node_id"], spec["page_id"],
                                                   spec["slot_id"], spec.get("value", ""))
                    if op == "WEB_ACTION":
                        return c.pack_web_action(spec["page_id"], spec["btn_id"],
                                                 spec["sender_id"])
                    if op == "TABLE_PTR":
                        return c.pack_table_ptr(spec["anchor_idx"], 0, 0, 1)
                    raise AssertionError("unknown vector operation: " + op)

                for setup in vector["setup"]:
                    setup_result = engine.apply(
                        build(setup), setup.get("at_ms", now),
                        peer_id=setup.get("peer_id"))
                    self.assertEqual(setup_result.reason, ApplyResult.APPLIED,
                                     "invalid setup in " + vector["name"])
                now += vector.get("advance_ms", 0)
                frame = vector["frame"]
                actual = engine.apply(build(frame), now, peer_id=frame.get("peer_id"))
                self.assertEqual(actual.reason.value, vector["expected"])

    def test_state_engine_digest_vectors(self):
        import rp13_codec as c
        from rp13_state_engine import StateEngine

        for vector in self.data.get("state_digest_vectors", []):
            with self.subTest(vector=vector["name"]):
                engine = StateEngine(
                    bytes.fromhex(vector["anchors_hex"]),
                    peer_lease_ms=vector["peer_lease_ms"],
                    page_lease_ms=vector["page_lease_ms"],
                )
                for template in vector["templates"]:
                    engine.register_template(
                        template["template_id"], slots=template["slots"],
                        actions=template["actions"])
                for item in vector["frames"]:
                    actual = engine.apply(bytes.fromhex(item["hex"]), item["at_ms"])
                    self.assertEqual(actual.reason.value, item["expected"])
                self.assertEqual(engine.state_digest(), vector["expected_state"])

    def test_atom_vectors_through_state_engine_and_atomic_state(self):
        import rp13_codec as c
        from atom_dictionary import AtomDictionary
        from rp13_state_engine import ApplyResult, StateEngine

        for vector in self.data.get("atom_payload_vectors", []):
            with self.subTest(vector=vector["name"]):
                engine = StateEngine(c.pack_anchor(340000000, -1184000000))
                dictionary, _ = AtomDictionary.compile(
                    vector["dictionary"], version=vector["dictionary_version"])
                engine.register_dictionary("fixture-dict", dictionary)
                engine.register_template(
                    1, slots={1}, actions=set(),
                    slot_encodings={1: "atom-sentinel-v1"},
                    dictionary_id="fixture-dict")
                opened = engine.apply(c.pack_web_open(1, 1, 7, 0, 0, "atoms"), 1000)
                self.assertEqual(opened.reason, ApplyResult.APPLIED)
                before = engine.state_digest()
                payload = bytes.fromhex(vector["payload_hex"])
                frame = c.encode(c.OP_WEB_PATCH_EX,
                                 (7).to_bytes(2, "big") + bytes((1, 1)) + payload)
                actual = engine.apply(frame, 1010)
                self.assertEqual(actual.reason.value, vector["expected"])
                after = engine.state_digest()
                if vector["expected"] == "APPLIED":
                    self.assertEqual(
                        after["web_directory"][0]["slots"]["1"],
                        vector["expected_text"])
                else:
                    self.assertEqual(after, before,
                                     "rejected atom patch mutated receiver state")

    def test_web_patch_ex_wire_contract(self):
        raw = bytes.fromhex("230007010236384620332d3466")
        self.assertEqual(len(raw), 13)
        ver_op, node_id, page_id, slot_id, txt = struct.unpack("!BHBB8s", raw)
        self.assertEqual((ver_op >> 6) & 0x03, 0)
        self.assertEqual(ver_op & 0x3F, 0x23)
        self.assertEqual((node_id, page_id, slot_id), (7, 1, 2))
        self.assertEqual(txt.rstrip(b"\\x00").decode("utf-8"), "68F 3-4f")
        self.assertEqual(codec.pack_web_patch_ex(7, 1, 2, "68F 3-4f"), raw)

    def test_exact_encoder_round_trip(self):
        for v in self.data["vectors"]:
            raw=bytes.fromhex(v["hex"])
            if v["expected"].get("action")=="DROP": continue
            got=codec.decode(raw)
            self.assertEqual(codec.encode(got["opcode"],got["body"]),raw)
    def test_postels_law_fuzzer(self):
        rng=random.Random(0x13C0DE)
        accepted=0
        for _ in range(20000):
            n=rng.choice([0,1,12,13,14,19,32])
            packet=bytes(rng.getrandbits(8) for _ in range(n))
            try: result=codec.decode(packet,strict=False)
            except Exception as exc: self.fail(f"receiver crashed on fuzz input: {exc!r}")
            if n!=13: self.assertIsNone(result)
            elif packet[0]>>6!=0 or (packet[0]&0x3f) not in codec.KNOWN_OPS: self.assertIsNone(result)
            elif result is not None: accepted+=1
        self.assertGreater(accepted,0)
    def test_postels_law_dissector_fuzzer(self):
        rng=random.Random(0xD155EC7)
        for _ in range(2000):
            n=rng.choice([0,1,5,12,13,14,19,24,32])
            packet=bytes(rng.getrandbits(8) for _ in range(n))
            try:
                rendered=decode_rp13(packet)
            except Exception as exc:
                self.fail(f"dissector crashed on fuzz input: {exc!r}")
            self.assertIsInstance(rendered,str)

    def test_bad_lengths_strict_encoder_and_decoder(self):
        for n in (0,1,12,14,19,255):
            self.assertIsNone(codec.decode(bytes(n),strict=False))
            with self.assertRaises(ValueError): codec.decode(bytes(n),strict=True)
        with self.assertRaises(ValueError): codec.encode(0x01,b"short")
        with self.assertRaises(ValueError): codec.encode(0x3f,b"\\0"*12)
class PacketBuilders(unittest.TestCase):
    def test_builders_match_canonical_golden_vectors(self):
        self.assertEqual(codec.pack_hello(1, 0x000F, 0xDEADBEEF, 3600).hex(),
                         "010001000fdeadbeef00000e10")
        self.assertEqual(codec.pack_keyframe(1, 339872400, -1184491600, 10).hex(),
                         "10000114420a90b96617b0000a")
        self.assertEqual(codec.pack_table_ptr(0, 120, -45, 7, bytes.fromhex("cafebabe")).hex(),
                         "1100000078ffd30007cafebabe")
        self.assertEqual(codec.pack_fax_delta(0, bytes.fromhex("ff00ff00ff00ff00ff00")).hex(),
                         "120000ff00ff00ff00ff00ff00")
        self.assertEqual(codec.pack_web_open(1, 1, 1, 2, 0, "home").hex(),
                         "20010100010200686f6d650000")
        self.assertEqual(codec.pack_web_patch(1, 2, 0, "68F 3-4ft").hex(),
                         "2101020036384620332d346674")
        self.assertEqual(codec.pack_web_action(1, 10, 7, b"OK_PING").hex(),
                         "22010a00074f4b5f50494e4700")
        self.assertEqual(codec.pack_web_patch_ex(7, 1, 2, "68F 3-4f").hex(),
                         "230007010236384620332d3466")

    def test_patch_ex_validates_identity_and_utf8_boundary(self):
        with self.assertRaises(ValueError): codec.pack_web_patch_ex(0, 1, 1, "x")
        with self.assertRaises(ValueError): codec.pack_web_patch_ex(7, 0, 1, "x")
        frame = codec.pack_web_patch_ex(7, 1, 2, "1234567é")
        self.assertEqual(len(frame), 13)
        self.assertEqual(codec.decode(frame)["utf8_bytes"].rstrip(bytes([0])).decode("utf-8"), "1234567")

    def test_legacy_patch_attribution_requires_exactly_one_host(self):
        self.assertEqual(codec.resolve_legacy_patch_host(1, [7]), 7)
        self.assertIsNone(codec.resolve_legacy_patch_host(1, []))
        self.assertIsNone(codec.resolve_legacy_patch_host(1, [7, 42]))

    def test_builder_rejects_invalid_coordinates_and_reserved_node(self):
        with self.assertRaises(ValueError):
            codec.pack_hello(0, 0, 0, 0)
        with self.assertRaises(ValueError):
            codec.pack_keyframe(1, 900000001, 0, 0)

    def test_all_builders_emit_exact_mtu(self):
        frames = [
            codec.pack_hello(1, 0, 0, 0),
            codec.pack_keyframe(1, 0, 0, 0),
            codec.pack_table_ptr(0, 0, 0, 0),
            codec.pack_fax_delta(0, bytes(10)),
            codec.pack_web_open(1, 1, 1, 0, 0, "home"),
            codec.pack_web_patch(1, 1, 0, "x"),
            codec.pack_web_action(1, 1, 1),
            codec.pack_web_patch_ex(7, 1, 2, "x"),
        ]
        self.assertTrue(all(len(frame) == 13 for frame in frames))

if __name__=="__main__": unittest.main(verbosity=2)
