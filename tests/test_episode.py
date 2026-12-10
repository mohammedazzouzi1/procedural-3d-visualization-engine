import copy
import unittest
from pathlib import Path

from viz_engine.episode import load_episode, validate_episode


class EpisodeTests(unittest.TestCase):
    def setUp(self):
        self.episode = {
            "id": "example",
            "title": "Example mechanism",
            "voice": "mock",
            "speed": 1,
            "lines": [{"id": "opening", "text": "A hinge rotates.", "pause_after": 0}],
        }

    def test_validates_all_example_episodes(self):
        scenes = Path(__file__).resolve().parents[1] / "scenes"
        names = ("pin_tumbler", "zipper", "freewheel")
        for name in names:
            with self.subTest(scene=name):
                episode = load_episode(scenes / name / "episode.json")
                self.assertEqual(episode["id"], name)
                self.assertEqual(episode["voice"], "mock")
                self.assertIn(sum(line["text"].endswith(".") for line in episode["lines"]), range(2, 5))

    def test_rejects_malformed_top_level_fields(self):
        for field, value in (("id", "../bad"), ("title", " "), ("voice", 1),
                             ("speed", True), ("speed", 0), ("speed", float("inf")), ("lines", [])):
            with self.subTest(field=field, value=value):
                with self.assertRaisesRegex(ValueError, field):
                    validate_episode(self.episode | {field: value})

    def test_rejects_duplicate_line_ids(self):
        self.episode["lines"] *= 2
        with self.assertRaisesRegex(ValueError, "duplicate"):
            validate_episode(self.episode)

    def test_requires_nonempty_text_and_finite_nonnegative_pause(self):
        for field, value in (("id", None), ("text", ""), ("pause_after", -0.1),
                             ("pause_after", float("nan")), ("pause_after", "0.1")):
            with self.subTest(field=field, value=value):
                episode = copy.deepcopy(self.episode)
                episode["lines"][0][field] = value
                with self.assertRaisesRegex(ValueError, field):
                    validate_episode(episode)
