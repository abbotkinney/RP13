import unittest

from lweb.scene96 import FRAME_BYTES, FRAME_COUNT, Scene96, Sprite


def bit(frame, x, y):
    index = y * 80 + x
    return bool(frame[index >> 3] & (0x80 >> (index & 7)))


class Scene96Tests(unittest.TestCase):
    def setUp(self):
        # A 2x2 diagonal sprite: 10 / 01.
        self.sprite = Sprite(2, 2, bytes((0b10010000,)))
        self.base = bytes(FRAME_BYTES)

    def test_renders_exactly_96_frames_and_interpolates(self):
        scene = Scene96(self.base, {"cursor": self.sprite}, {
            "cursor-track": {
                "sprite": "cursor",
                "keyframes": [
                    {"frame": 0, "x": 0, "y": 0},
                    {"frame": 95, "x": 10, "y": 0},
                ],
            },
        })
        frames = list(scene.render_all())
        self.assertEqual(len(frames), FRAME_COUNT)
        self.assertTrue(bit(frames[0], 0, 0))
        self.assertTrue(bit(frames[0], 1, 1))
        self.assertTrue(bit(frames[48], 5, 0))
        self.assertTrue(bit(frames[95], 10, 0))
        self.assertFalse(bit(frames[95], 0, 0))

    def test_visibility_is_held_until_next_keyframe(self):
        scene = Scene96(self.base, {"cursor": self.sprite}, {
            "cursor-track": {
                "sprite": "cursor",
                "keyframes": [
                    {"frame": 0, "x": 4, "y": 4, "visible": True},
                    {"frame": 20, "x": 4, "y": 4, "visible": False},
                ],
            },
        })
        self.assertTrue(bit(scene.render(19), 4, 4))
        self.assertFalse(bit(scene.render(20), 4, 4))

    def test_clips_sprites_at_canvas_edges(self):
        scene = Scene96(self.base, {"cursor": self.sprite}, {
            "cursor-track": {
                "sprite": "cursor",
                "keyframes": [{"frame": 0, "x": 79, "y": 59}],
            },
        })
        frame = scene.render(0)
        self.assertTrue(bit(frame, 79, 59))
        self.assertEqual(len(frame), FRAME_BYTES)

    def test_rejects_invalid_frame_and_noncanonical_sprite_padding(self):
        with self.assertRaises(ValueError):
            Scene96(self.base, {"bad": Sprite(1, 1, b"\x80")}, {
                "x": {"sprite": "bad", "keyframes": [{"frame": 96, "x": 0, "y": 0}]}
            })
        with self.assertRaises(ValueError):
            Sprite(1, 1, b"\x81")
        scene = Scene96(self.base, {"cursor": self.sprite}, {
            "cursor-track": {"sprite": "cursor", "keyframes": [{"frame": 0, "x": 0, "y": 0}]}
        })
        with self.assertRaises(ValueError):
            scene.render(96)


if __name__ == "__main__":
    unittest.main()
