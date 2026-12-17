import unittest

from lweb.scene96 import FRAME_BYTES, Scene96, Sprite
from lweb.scene96_resource import (
    Scene96ResourceError,
    load_scene96_resource,
    publish_scene96_resource,
    register_scene96_schema,
)
from lweb_resource_engine import LWebResourceEngine, ResolvePolicy, ResolveStatus


class Scene96ResourceTests(unittest.TestCase):
    def setUp(self):
        self.resources = LWebResourceEngine()
        self.resources.register_namespace("venice", allow_unsigned=True)
        register_scene96_schema(self.resources)
        self.base = bytes(FRAME_BYTES)
        self.sprites = {"dot": Sprite(1, 1, b"\x80")}
        self.tracks = {"dot-track": {"sprite": "dot", "keyframes": [
            {"frame": 0, "x": 0, "y": 0},
            {"frame": 95, "x": 79, "y": 59},
        ]}}

    def test_scene_round_trips_through_local_resource_engine(self):
        manifest = publish_scene96_resource(
            self.resources, name="lweb://venice/scenes/demo96",
            base_framebuffer=self.base, sprites=self.sprites, tracks=self.tracks,
            revision=1, issued_at=10, publisher="scene96-test",
        )
        loaded = load_scene96_resource(
            self.resources, "lweb://venice/scenes/demo96", now_s=11,
            policy=ResolvePolicy(allow_unverified=True),
        )
        self.assertEqual(loaded.resolution.status, ResolveStatus.FOUND_LOCAL_CURRENT)
        self.assertEqual(loaded.resolution.rid, manifest.rid)
        self.assertEqual(len(list(loaded.scene.render_all())), 96)
        last = loaded.scene.render(95)
        bit = 59 * 80 + 79
        self.assertTrue(last[bit >> 3] & (0x80 >> (bit & 7)))

    def test_scene_loader_rejects_non_scene_resources(self):
        self.resources.publish_local(
            name="lweb://venice/not-a-scene", body=b"hello", revision=1,
            issued_at=10, publisher="test",
        )
        with self.assertRaises(Scene96ResourceError):
            load_scene96_resource(
                self.resources, "lweb://venice/not-a-scene", now_s=11,
                policy=ResolvePolicy(allow_unverified=True),
            )


if __name__ == "__main__":
    unittest.main()
