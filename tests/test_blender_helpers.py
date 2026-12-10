import math
import unittest

from viz_engine.blender import NarrationTiming, box_parameters, cylinder_rotation, sample_frames
from viz_engine.blender.timing import ease, seg, smooth_crossings
from viz_engine.blender.toolkit import mat


class NarrationTimingTests(unittest.TestCase):
    def setUp(self):
        text = "Turn, then turn."
        self.episode = {"lines": [{"id": "motion", "text": text}]}
        self.timings = {"lines": [{"text": text, "start": 0.25, "end": 1.5, "words": [
            {"w": "Turn,", "start": 0.32, "end": 0.64},
            {"w": "then", "start": 0.64, "end": 0.95},
            {"w": "turn.", "start": 0.95, "end": 1.45},
        ]}]}

    def test_line_edges_and_repeated_word_prefix_map_to_frames(self):
        cues = NarrationTiming(self.episode, self.timings, fps=24)
        self.assertEqual(cues.L("motion"), 0.25)
        self.assertEqual(cues.L("motion", "end", frame=True), 36)
        self.assertEqual(cues.W("motion", "TURN"), 0.32)
        self.assertEqual(cues.W("motion", "turn", nth=1, frame=True), 23)
        with self.assertRaisesRegex(ValueError, "missing word cue"):
            cues.W("motion", "turn", nth=2)

    def test_timing_rejects_mismatched_narration(self):
        with self.assertRaises(ValueError):
            NarrationTiming(self.episode, {"lines": []})
        with self.assertRaisesRegex(ValueError, "stale"):
            NarrationTiming(self.episode, {"lines": [{"text": "Different line"}]})


class GeometryTests(unittest.TestCase):
    def test_box_dimensions_and_center_come_from_bounds(self):
        self.assertEqual(box_parameters(-4, 2, 1, 5, 0, 2), ((-1, 3, 1), (6, 4, 2)))
        with self.assertRaises(ValueError):
            box_parameters(1, 0, 0, 1, 0, 1)

    def test_cylinder_axes(self):
        self.assertEqual(cylinder_rotation("x"), (0, math.pi / 2, 0))
        self.assertEqual(cylinder_rotation("Y"), (math.pi / 2, 0, 0))
        self.assertEqual(cylinder_rotation("Z"), (0, 0, 0))

    def test_preview_samples_cover_the_range(self):
        frames = sample_frames(0, 299, 24)
        self.assertEqual((frames[0], frames[-1], len(set(frames))), (0, 299, 24))
        self.assertEqual(sample_frames(3, 4, 24), [3, 4])
        self.assertEqual(sample_frames(8, 8, 24), [8])

    def test_smoothstep_crossing_times_match_the_animation(self):
        times = smooth_crossings((2, 0), (6, 10), [0, 5, 8, 10, 11])
        self.assertEqual(len(times), 2)
        self.assertAlmostEqual(times[0], 4)
        for time, position in zip(times, (5, 8), strict=True):
            self.assertAlmostEqual(10 * ease((time - 2) / 4), position)
            self.assertAlmostEqual(seg(time, [(2, 0), (6, 10)]), position)

    def test_toolkit_imports_without_blender(self):
        with self.assertRaisesRegex(RuntimeError, "requires Blender"):
            mat("Test material", (0, 0, 0))
