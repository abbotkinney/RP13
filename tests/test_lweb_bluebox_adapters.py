import unittest
import struct
from types import SimpleNamespace

import rp13_codec as codec
from lweb_map_runtime import LWebMapRuntime
from lweb.bluebox_adapters import (
    BLEFaxHydrator, ExchangeEvidence, FaxSwitchboard, RouteEnvelope,
    RouteForwarder, RouteNode, ScoutIngress, SignalChannel, ROUTE_FLOOD, ROUTE_REPORT,
    audio_demodulate_pcm, audio_modulate_pcm, audio_receive_pcm, audio_receive_into_runtime, audio_seize_tone, build_ble_advert,
    BellContentStore, BellService, bell_assemble, bell_constellation, content_digest, framebuffer_hash,
)

class BlueBoxUnifiedAdapterTests(unittest.TestCase):
    def setUp(self):
        self.anchors = codec.pack_anchor(339872400, -1184491600)
        from rp13_engine import UnifiedRP13Engine
        self.engine = UnifiedRP13Engine(self.anchors)

    def test_scout_uses_existing_engine_and_binds_hello_endpoint(self):
        ingress = ScoutIngress(self.engine)
        hello = codec.pack_hello(7, codec.CAP_GPS, codec.anchors_crc32(self.anchors), 1)
        result = ingress.ingest(hello, transport="udp", endpoint=("127.0.0.1", 10), now_ms=1000)
        self.assertTrue(result.accepted)
        self.assertEqual(ingress.bindings[("udp", ("127.0.0.1", 10))], 7)
        self.assertIs(ingress.engine, self.engine)

    def test_exchange_records_directed_heard_evidence_not_expected_delivery(self):
        ex = ExchangeEvidence()
        result = SimpleNamespace(accepted=True, outcome=SimpleNamespace(applied=True, node_id=8))
        frame = codec.pack_hello(8, codec.CAP_RELAY, 0, 10)
        self.assertTrue(ex.observe(result, frame=frame, transport="lora", via=3, now_ms=1000))
        link = ex.snapshot()["directed_links"][0]
        self.assertEqual((link["from"], link["to"]), (3, 8))
        self.assertEqual(link["delivery_receipts"], 0)
        self.assertEqual(link["state"], "observed-one-way")
        self.assertTrue(ex.confirm_delivery(3, 8, "lora", now_ms=1100))
        self.assertFalse(ex.confirm_delivery(8, 3, "lora", now_ms=1100))

    def test_route_envelope_round_trip_and_zero_hop_validation(self):
        frame = codec.pack_hello(9, codec.CAP_GPS, 0, 0)
        env = RouteEnvelope(ROUTE_FLOOD, 1, 9, 12, 4, [], frame=frame)
        decoded = RouteEnvelope.unpack(env.pack())
        self.assertEqual(decoded.frame, frame)
        relay = RouteForwarder(2, relay_enabled=True)
        forwarded = relay.forward(decoded)
        self.assertEqual(forwarded.path, [2])
        self.assertIsNone(relay.forward(decoded))
        malformed = b"BR" + struct.pack(">BBHHHBB", 1, ROUTE_FLOOD, 1, 9, 12, 0, 1) + bytes((0, 2)) + frame
        with self.assertRaises(ValueError):
            RouteEnvelope.unpack(malformed)

    def test_runtime_rejects_transport_ingress_without_endpoint_binding(self):
        runtime = LWebMapRuntime(self.engine)
        with self.assertRaisesRegex(ValueError, "endpoint is required"):
            runtime.process_frame(codec.pack_hello(7, codec.CAP_GPS, 0, 1),
                                  now_ms=1000, transport="udp", via=0)

    def test_runtime_transport_ingress_uses_shared_engine_and_exchange(self):
        runtime = LWebMapRuntime(self.engine)
        hello = codec.pack_hello(7, codec.CAP_GPS, codec.anchors_crc32(self.anchors), 1)
        result = runtime.process_frame(hello, now_ms=1000, transport="udp",
                                       endpoint=("127.0.0.1", 9150), via=0)
        self.assertTrue(result.engine_result.accepted)
        self.assertEqual(runtime._bluebox_scout.engine, self.engine)
        link = next(l for l in runtime.snapshot()["links"] if l["id"] == "bluebox-heard:0:7:udp")
        self.assertEqual(link["state"], "discovered")
        self.assertFalse(link.get("reachable", False))

    def test_exchange_projects_into_same_lweb_runtime_as_discovered_only(self):
        ex = ExchangeEvidence()
        result = SimpleNamespace(accepted=True, outcome=SimpleNamespace(applied=True, node_id=8))
        frame = codec.pack_hello(8, codec.CAP_GPS, 0, 1)
        ex.observe(result, frame=frame, transport="ble", via=0, now_ms=1000)
        runtime = LWebMapRuntime(self.engine)
        snapshot = runtime.import_bluebox_exchange(ex)
        node = next(n for n in snapshot["nodes"] if n["id"] == "rp13:8")
        link = next(l for l in snapshot["links"] if l["id"] == "bluebox-heard:0:8:ble")
        self.assertEqual(node["authorization"], "not-authorized")
        self.assertEqual(link["state"], "discovered")
        self.assertTrue(link["directed"])
        self.assertEqual(link["metadata"]["deliveryReceipts"], 0)

    def test_route_nodes_discover_path_then_use_direct_and_confirm(self):
        nodes = {}
        delivered = []
        def sender(node_id):
            def send(raw):
                for other_id, other in list(nodes.items()):
                    if other_id != node_id:
                        other.receive(raw, now_ms=1000)
            return send
        nodes[1] = RouteNode(1, sender(1))
        nodes[2] = RouteNode(2, sender(2), relay_enabled=True)
        nodes[3] = RouteNode(3, sender(3), deliver=lambda src, frame, env: delivered.append((src, frame)))
        frame = codec.pack_hello(1, codec.CAP_GPS, 0, 1)
        first = nodes[1].message(3, frame, 1000)
        self.assertEqual(first["mode"], "flood")
        self.assertEqual(nodes[1].paths[3], [2])
        second = nodes[1].message(3, frame, 2000)
        self.assertEqual(second["mode"], "direct")
        self.assertEqual(nodes[1].paths[3], [2])
        self.assertEqual(len(delivered), 2)

    def test_route_skips_expired_saved_relay_and_warns_on_predicted_cut_vertex(self):
        from lweb.bluebox_adapters import DirectedEvidence
        ex = ExchangeEvidence()
        ex.links[(1, 2, "lora")] = DirectedEvidence(1, 2, "lora", heard=1, last_heard_ms=10)
        ex.links[(2, 3, "lora")] = DirectedEvidence(2, 3, "lora", heard=1, last_heard_ms=10)
        ex.links[(2, 4, "ble")] = DirectedEvidence(2, 4, "ble", heard=1, last_heard_ms=10)
        sent = []
        router = RouteNode(1, sent.append, exchange=ex)
        router.paths[9] = [2]
        result = router.message(9, codec.pack_hello(1, codec.CAP_GPS, 0, 1), 100)
        self.assertEqual(result["mode"], "flood")
        self.assertTrue(result["skipped_direct"])
        self.assertIn("single point of failure", result["warning"])

    def test_route_retry_reuses_transaction_id_and_destination_deduplicates(self):
        sent = []
        node = RouteNode(1, sent.append, timeout_ms=1000, flood_tries=2)
        frame = codec.pack_hello(4, codec.CAP_GPS, 0, 1)
        first = node.message(4, frame, 0)
        second = node.tick(1000)[0]
        self.assertEqual(first["msg_id"], second["msg_id"])
        self.assertEqual(RouteEnvelope.unpack(sent[0]).message_id,
                         RouteEnvelope.unpack(sent[1]).message_id)
        delivered = []
        reports = []
        destination = RouteNode(4, reports.append, deliver=lambda src, payload, env: delivered.append(payload))
        data = RouteEnvelope(ROUTE_FLOOD, 1, 4, first["msg_id"], 4, [], frame=frame).pack()
        destination.receive(data, now_ms=100)
        destination.receive(data, now_ms=200)
        self.assertEqual(delivered, [frame])
        self.assertEqual(len(reports), 2)

    def test_report_same_marker_and_report_path(self):
        same = RouteEnvelope(ROUTE_REPORT, 9, 1, 4, 2, [], None, b"")
        self.assertIsNone(RouteEnvelope.unpack(same.pack()).forward_path)
        path = RouteEnvelope(ROUTE_REPORT, 9, 1, 5, 2, [], [2, 3], b"")
        self.assertEqual(RouteEnvelope.unpack(path.pack()).forward_path, [2, 3])

    def test_ble_carousel_hydrates_complete_page_and_rejects_test_company_id(self):
        with self.assertRaises(ValueError):
            build_ble_advert(codec.pack_hello(7, codec.CAP_FAX, 0, 0), 1, 0, company_id=0xFFFF)
        company = 0x1234  # test fixture only; production must use an authorized assigned ID
        frames = [codec.pack_hello(7, codec.CAP_FAX, 0, 0)]
        rows = [bytes([r]) * 10 for r in range(60)]
        frames += [codec.pack_fax_delta(r, rows[r]) for r in range(60)]
        hydrator = BLEFaxHydrator()
        result = None
        for seq, frame in enumerate(frames):
            advert = build_ble_advert(frame, 21, seq, company_id=company)
            result = hydrator.hear(advert, company_id=company, sender_hint=7)
        self.assertEqual(result, b"".join(rows))
        # Reusing a page number with a new HELLO generation must not return stale content.
        newer = [codec.pack_hello(7, codec.CAP_FAX, 0, 1)]
        newer_rows = [bytes([255-r]) * 10 for r in range(60)]
        newer += [codec.pack_fax_delta(r, newer_rows[r]) for r in range(60)]
        for seq, frame in enumerate(newer):
            advert = build_ble_advert(frame, 21, seq, company_id=company)
            result = hydrator.hear(advert, company_id=company, sender_hint=7)
        self.assertEqual(result, b"".join(newer_rows))

    def test_switchboard_requires_exact_receiver_baseline_confirmation(self):
        sb = FaxSwitchboard(7, self.anchors, codec.CAP_FAX)
        first = bytes(600)
        p1 = sb.plan_image(8, first)
        self.assertEqual(p1.kind, "snapshot")
        self.assertTrue(sb.confirm(8, framebuffer_hash(first)))
        second = bytearray(first)
        second[0] = 1
        p2 = sb.plan_image(8, bytes(second))
        self.assertEqual(p2.kind, "sparse")
        self.assertFalse(sb.confirm(8, framebuffer_hash(first)))
        p3 = sb.plan_image(8, bytes(second))
        self.assertEqual(p3.kind, "snapshot")

    def test_audio_fsk_round_trip_preserves_canonical_frame(self):
        frame = codec.pack_hello(11, codec.CAP_GPS, 123, 99)
        self.assertEqual(audio_demodulate_pcm(audio_modulate_pcm(frame)), frame)

    def test_switchboard_position_uses_keyframe_until_transport_bound(self):
        sb = FaxSwitchboard(7, self.anchors, codec.CAP_GPS | codec.CAP_TABLE)
        lat, lon = 339872400, -1184491600
        self.assertEqual(sb.plan_position(8, lat, lon).kind, "keyframe")
        sb.bind_peer_transport(8, table_hash=sb.anchor_hash, session_bound=True)
        self.assertEqual(sb.plan_position(8, lat, lon).kind, "table-pointer")
        sb.bind_peer_transport(8, table_hash=0, session_bound=True)
        self.assertEqual(sb.plan_position(8, lat, lon).kind, "keyframe")

    def test_audio_frame_enters_existing_runtime(self):
        frame = codec.pack_hello(12, codec.CAP_GPS, 0, 1)
        runtime = LWebMapRuntime(self.engine)
        result = audio_receive_into_runtime(audio_modulate_pcm(frame), runtime=runtime,
                                            now_ms=1000, endpoint=("audio", "peer-12"), via=0)
        self.assertTrue(result.engine_result.accepted)
        self.assertIs(runtime._bluebox_scout.engine, self.engine)

    def test_audio_wake_is_attention_only_and_payload_round_trips(self):
        frame = codec.pack_hello(12, codec.CAP_GPS, 0, 1)
        payload = audio_modulate_pcm(frame)
        silence_gap = bytes(2 * (48000 * 40 // 1000))
        combined = audio_seize_tone() + silence_gap + payload
        signals = SignalChannel()
        self.assertEqual(audio_receive_pcm(combined, signals=signals), frame)
        self.assertEqual([e["kind"] for e in signals.events], ["seize", "release"])
        with self.assertRaisesRegex(ValueError, "talk-off"):
            audio_receive_pcm(payload + audio_seize_tone(ms=100))

    def test_exchange_keeps_reported_paths_distinct_and_predicts_cut_vertices(self):
        from lweb.bluebox_adapters import DirectedEvidence
        ex = ExchangeEvidence()
        ex.links[(1, 2, "lora")] = DirectedEvidence(1, 2, "lora", heard=1, last_heard_ms=10)
        ex.links[(2, 3, "lora")] = DirectedEvidence(2, 3, "lora", heard=1, last_heard_ms=10)
        ex.links[(2, 4, "ble")] = DirectedEvidence(2, 4, "ble", heard=1, last_heard_ms=10)
        self.assertEqual(ex.articulation_points(), [2])
        before = len(ex.links)
        self.assertTrue(ex.observe_path([1, 2, 3], now_ms=20))
        self.assertEqual(len(ex.links), before)
        self.assertEqual(ex.snapshot()["reported_paths"][0]["evidence"], "unverified-route-report")

    def test_exchange_score_never_invents_delivery_reliability(self):
        ex = ExchangeEvidence()
        result = SimpleNamespace(accepted=True, outcome=SimpleNamespace(applied=True, node_id=8))
        ex.observe(result, frame=codec.pack_hello(8, codec.CAP_RELAY, 0, 60),
                   transport="lora", via=0, now_ms=1000)
        score = ex.score(8, 1000)
        self.assertIsNone(score["delivery_reliability"])
        self.assertEqual(ex.role(8, 1000), "leaf")

    def test_ble_complete_snapshot_hydrates_existing_runtime_framebuffer(self):
        company = 0x1234
        image = bytes((i * 17) & 255 for i in range(600))
        frames = [codec.pack_hello(7, codec.CAP_FAX, codec.anchors_crc32(self.anchors), 1)]
        frames += [codec.pack_fax_delta(r, image[r*10:(r+1)*10]) for r in range(60)]
        runtime = LWebMapRuntime(self.engine)
        hydrator = BLEFaxHydrator()
        result = None
        for seq, frame in enumerate(frames):
            advert = build_ble_advert(frame, 31, seq, company_id=company)
            result = hydrator.hear_into_runtime(advert, company_id=company, runtime=runtime,
                                                now_ms=1000, endpoint=("ble", "peer-7"), via=0)
        self.assertEqual(result["image"], image)
        node = next(n for n in runtime.snapshot()["nodes"] if n["id"] == "rp13:7")
        self.assertEqual(node["framebuffer"]["hex"], image.hex())

    def test_ble_same_page_can_repeat_without_stale_completion(self):
        company = 0x1234
        frames = [codec.pack_hello(7, codec.CAP_FAX, 0, 1)]
        rows = [bytes([r]) * 10 for r in range(60)]
        frames += [codec.pack_fax_delta(r, rows[r]) for r in range(60)]
        hydrator = BLEFaxHydrator()
        result = None
        for seq, frame in enumerate(frames):
            result = hydrator.hear(build_ble_advert(frame, 22, seq, company_id=company),
                                   company_id=company, sender_hint=7)
        self.assertEqual(result, b"".join(rows))
        result = None
        for seq, frame in enumerate(frames):
            result = hydrator.hear(build_ble_advert(frame, 22, seq, company_id=company),
                                   company_id=company, sender_hint=7)
        self.assertEqual(result, b"".join(rows))

    def test_bell_content_lookup_round_trips_through_two_shared_runtimes(self):
        from random import Random
        runtime_a = LWebMapRuntime(self.engine)
        from rp13_engine import UnifiedRP13Engine
        runtime_b = LWebMapRuntime(UnifiedRP13Engine(self.anchors))
        a = BellService(runtime_a, 1, rng=Random(1))
        b = BellService(runtime_b, 2, rng=Random(2))
        endpoint_a, endpoint_b = ("udp", "node-a"), ("udp", "node-b")
        for frame in a.beacon(1000):
            b.hear(frame, now_ms=1000, transport="udp", endpoint=endpoint_a, via=1)
        for frame in b.beacon(1000):
            a.hear(frame, now_ms=1000, transport="udp", endpoint=endpoint_b, via=2)
        content = b"Bell content delivered over canonical WEB frames" * 3
        sigil = b.offer(content)
        ask = a.ring(sigil, 1100, wait_ms=1000)
        replies = b.hear(ask, now_ms=1200, transport="udp", endpoint=endpoint_a, via=1)
        self.assertTrue(replies)
        for frame in replies:
            a.hear(frame, now_ms=1300, transport="udp", endpoint=endpoint_b, via=2)
        done = a.settle(1400, force=True)
        self.assertEqual(done[0]["outcomes"][2], "HAVE")
        self.assertEqual(done[0]["content"], content)

    def test_bell_constellation_manifest_reassembles_full_content(self):
        original = bytes((i * 31) & 255 for i in range(12000))
        root, mapping = bell_constellation(original)
        self.assertIn(root, mapping)
        self.assertEqual(bell_assemble(mapping[root], mapping), original)

    def test_bell_store_uses_full_digest_and_checks_reassembly(self):
        store = BellContentStore(max_items=4, max_bytes=4096)
        content = b"hello " * 300
        digest = store.offer(content)
        self.assertEqual(len(digest), 64)
        self.assertEqual(BellContentStore.assemble(digest, store.chunks(digest, chunk_bytes=100)), content)
        with self.assertRaises(ValueError):
            BellContentStore.assemble(digest, [b"tampered"])

    def test_content_digest_is_full_sha256(self):
        self.assertEqual(len(content_digest(b"payload")), 64)

if __name__ == "__main__":
    unittest.main()
