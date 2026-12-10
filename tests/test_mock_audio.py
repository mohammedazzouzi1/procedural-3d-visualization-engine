import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

from viz_engine.pipeline._audio import write_wav
from viz_engine.pipeline.mix import mix
from viz_engine.pipeline.tts import MockTTS, synth_script


class MockAudioTests(unittest.TestCase):
    def test_mock_writes_deterministic_audible_samples_and_word_timings(self):
        lines = [{"text": "A hinge rotates.", "pause_after": 0.12}]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first, second = root / "first.wav", root / "second.wav"
            timing = synth_script(lines, first, root / "timings.json", backend=MockTTS(seed=9))
            synth_script(lines, second, root / "other.json", backend=MockTTS(seed=9))
            self.assertEqual(first.read_bytes(), second.read_bytes())
            with wave.open(str(first), "rb") as wav:
                self.assertEqual(wav.getframerate(), 48000)
                self.assertAlmostEqual(wav.getnframes() / 48000, timing["duration"])
                samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
                self.assertGreater(np.abs(samples).max(), 1000)
        line = timing["lines"][0]
        self.assertEqual([word["w"] for word in line["words"]], ["A", "hinge", "rotates."])
        for word in line["words"]:
            self.assertLess(word["start"], word["end"])
            self.assertGreaterEqual(word["start"], line["start"])
            self.assertLessEqual(word["end"], line["end"])

    def test_offline_mix_retains_stereo_and_tail_without_ffmpeg(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            narration, music, output = (root / name for name in ("voice.wav", "music.wav", "mix.wav"))
            write_wav(narration, np.full(1200, 0.25))
            write_wav(music, np.full(230, 0.1))
            mix(narration, music, [], output, normalize=False)
            with wave.open(str(output), "rb") as wav:
                self.assertEqual((wav.getnchannels(), wav.getnframes()), (2, 73200))
                first = np.frombuffer(wav.readframes(1), dtype="<i2")
        self.assertEqual(first[0], first[1])
        self.assertGreater(first[0], 8000)
