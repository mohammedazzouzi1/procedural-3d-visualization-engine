import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from viz_engine.assemble import build_labels, compose


class CompositionTests(unittest.TestCase):
    def test_labels_use_timed_positions_and_literal_text(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "labels.ass"
            build_labels([{"text": "{Pin}", "start": 0.25, "end": 1.0, "x": 400}], output, {"size": 56})
            script = output.read_text(encoding="utf-8")
        self.assertIn("Style: Default,Arial,56", script)
        self.assertIn(r"0:00:00.25,0:00:01.00,Default,,0,0,0,,{\an8\pos(400,140)}\{Pin\}", script)

    def test_rejects_empty_frame_placeholder_before_encoding(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "frame_0000.png").touch()
            with self.assertRaisesRegex(ValueError, "incomplete PNG"):
                compose(root / "mix.wav", root / "captions.ass", root / "preview.mp4",
                        duration=1, frames=root, frame_count=1)

    def test_solid_background_stages_ass_files_with_fixed_relative_names(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            captions = root / "captions, with spaces.ass"
            captions.write_text("test captions", encoding="utf-8")
            output = root / "preview.mp4"

            def fake_encode(command, *, cwd, **_):
                self.assertIn("color=c=0x20304A:s=270x480:r=30", command)
                self.assertIn("ass=labels.ass,ass=captions.ass", command[command.index("-vf") + 1])
                self.assertEqual((cwd / "captions.ass").read_text(encoding="utf-8"), "test captions")
                Path(command[-1]).write_bytes(b"test encode")
                return subprocess.CompletedProcess(command, 0)

            with patch("viz_engine.assemble.subprocess.run", side_effect=fake_encode):
                compose(root / "mix.wav", captions, output, duration=1.5, size=(270, 480), preview=True)
            self.assertEqual(output.read_bytes(), b"test encode")
