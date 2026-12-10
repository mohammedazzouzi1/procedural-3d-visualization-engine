"""Kokoro narration and energy-aligned word timings."""

import json
import math
import re
from pathlib import Path
from typing import Protocol

import numpy as np

from ._audio import SAMPLE_RATE, write_wav

KOKORO_RATE = 24_000
SILENCE = 10 ** (-45 / 20)
_SMALL = (2, 1, 1, 1, 1, 1, 1, 2, 1, 1, 1, 3, 1, 2, 2, 2, 2, 3, 2, 2)
_TENS = (0, 0, 2, 2, 2, 2, 2, 3, 2, 2)
_SCALES = (0, 2, 2, 2, 2, 2, 3)


def _integer_weight(digits):
    if len(digits) > 3 * len(_SCALES) or (len(digits) > 1 and digits[0] == "0"):
        return sum(_SMALL[int(digit)] for digit in digits)
    number = int(digits)
    if number == 0:
        return _SMALL[0]
    weight = 0
    scale = 0
    while number:
        number, group = divmod(number, 1000)
        if group:
            hundreds, remainder = divmod(group, 100)
            weight += _SCALES[scale]
            if hundreds:
                weight += _SMALL[hundreds] + 2
            if remainder:
                tens, units = divmod(remainder, 10)
                weight += _SMALL[remainder] if remainder < 20 else (
                    _TENS[tens] + (_SMALL[units] if units else 0)
                )
        scale += 1
    return weight


def syllable_weight(word):
    """Estimate spoken syllables from vowel groups and English numbers."""
    weight = 0
    for match in re.finditer(r"[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?|[a-z]+", word.lower()):
        token = match[0]
        if token[0].isdigit():
            integer, point, fraction = token.replace(",", "").partition(".")
            weight += _integer_weight(integer)
            if point:
                weight += 1 + sum(_SMALL[int(digit)] for digit in fraction)
            if match.start() and word[match.start() - 1] == "-":
                weight += 2
            if word[match.end():].startswith("%"):
                weight += 2
        else:
            groups = re.findall(r"[aeiouy]+", token)
            silent_e = len(groups) > 1 and groups[-1] == "e" and token.endswith("e")
            weight += len(groups) - (silent_e and not token.endswith("le"))
    return max(1, weight)


def short_time_energy(samples, sample_rate):
    """Return RMS energy in consecutive 10 ms windows."""
    samples = np.asarray(samples, dtype=np.float64)
    if not samples.size:
        return np.empty(0)
    hop = max(1, round(sample_rate * 0.01))
    starts = np.arange(0, len(samples), hop)
    counts = np.minimum(hop, len(samples) - starts)
    return np.sqrt(np.add.reduceat(samples ** 2, starts) / counts)


def _energy_valleys(energy, hop):
    # Preserve flat minima as spans so a boundary can land inside a pause.
    changes = np.flatnonzero(energy[1:] != energy[:-1]) + 1
    edges = np.r_[0, changes, len(energy)]
    valleys = []
    for start, end in zip(edges[1:-2], edges[2:-1]):
        if energy[start - 1] > energy[start] < energy[end]:
            valleys.append((start * hop, (end - 1) * hop))
    return valleys


def _snap(target, valleys, lower, upper, radius):
    candidates = [
        min(max(target, start, lower), end, upper)
        for start, end in valleys
        if max(start, lower) <= min(end, upper)
    ]
    best = min(candidates, key=lambda time: (abs(time - target), time), default=target)
    return best if abs(best - target) <= radius + 1e-12 else min(max(target, lower), upper)


def snap_to_valley(target, energy, hop=0.01, radius=0.06):
    """Snap a nominal boundary to its nearest local energy minimum."""
    return _snap(target, _energy_valleys(np.asarray(energy), hop), 0, math.inf, radius)


def distribute_words(text, samples, sample_rate, start=0.0):
    """Return weighted word intervals in the trimmed line's time bounds."""
    words = text.split()
    if not words:
        return []
    duration = len(samples) / sample_rate
    hop = max(1, round(sample_rate * 0.01)) / sample_rate
    energy = short_time_energy(samples, sample_rate)
    voiced = np.flatnonzero(energy >= SILENCE)
    weights = np.array([syllable_weight(word) for word in words])
    fractions = np.cumsum(weights[:-1]) / weights.sum()

    if voiced.size:
        starts = voiced * hop
        ends = np.minimum(starts + hop, duration)
        cumulative = np.cumsum(ends - starts)
        targets = fractions * cumulative[-1]
        indices = np.searchsorted(cumulative, targets, side="right")
        nominal = ends[indices] - (cumulative[indices] - targets)
        first, last = starts[0], ends[-1]
    else:
        nominal = fractions * duration
        first, last = 0.0, duration

    valleys = _energy_valleys(energy, hop)
    anchors = [first, *nominal, last]
    boundaries = [first]
    for index, target in enumerate(nominal, 1):
        lower = min(target, math.nextafter(boundaries[-1], math.inf))
        upper = max(target, math.nextafter(anchors[index + 1], -math.inf))
        boundaries.append(_snap(target, valleys, lower, upper, 0.06))
    boundaries.append(last)
    return [
        {"w": word, "start": float(start + left), "end": float(start + right)}
        for word, left, right in zip(words, boundaries[:-1], boundaries[1:])
    ]


def _trim_silence(samples, sample_rate):
    audible = np.flatnonzero(np.abs(samples) >= SILENCE)
    if not audible.size:
        return samples[:0]
    pad = round(0.03 * sample_rate)
    return samples[max(0, audible[0] - pad): audible[-1] + 1 + pad]


def _upsample(samples):
    if not samples.size:
        return samples
    # Windowed-sinc interpolation at the half-sample positions.
    offsets = np.arange(-15, 17) - 0.5
    kernel = np.sinc(offsets) * np.hamming(len(offsets))
    kernel /= kernel.sum()
    padded = np.pad(samples, (15, 16), mode="edge")
    output = np.empty(2 * len(samples))
    output[::2] = samples
    output[1::2] = np.convolve(padded, kernel, mode="valid")
    return output


class TTSBackend(Protocol):
    """Provide one line of mono samples at 24 kHz."""

    def synthesize(self, text: str, voice: str, speed: float) -> np.ndarray: ...


class KokoroTTS:
    """Local Kokoro inference using caller-supplied model and voice files."""

    def __init__(self, model_path, voices_path):
        self.model_path = Path(model_path)
        self.voices_path = Path(voices_path)
        self._model = None

    def synthesize(self, text, voice, speed):
        if self._model is None:
            from kokoro_onnx import Kokoro

            self._model = Kokoro(str(self.model_path), str(self.voices_path))
        result, rate = self._model.create(text, voice=voice, speed=speed, lang="en-us")
        if rate != KOKORO_RATE:
            raise ValueError(f"expected {KOKORO_RATE} Hz Kokoro audio, got {rate}")
        return np.asarray(result, dtype=np.float64)


class MockTTS:
    """Offline stand-in that emits deterministic synthetic tones and breath noise."""

    def __init__(self, seed=0):
        self.seed = seed

    def synthesize(self, text, voice, speed):
        rng = np.random.default_rng(self.seed)
        segments = []
        for index, word in enumerate(text.split()):
            count = max(1, round(KOKORO_RATE * (0.12 + 0.105 * syllable_weight(word)) / speed))
            t = np.arange(count) / KOKORO_RATE
            pitch = 115 + 7 * (index % 4)
            phase = 2 * np.pi * (pitch * t + 11 * t ** 2)
            envelope = np.sin(np.pi * (np.arange(count) + 0.5) / count) ** 0.55
            tone = 0.22 * np.sin(phase) + 0.09 * np.sin(2 * phase) + 0.04 * np.sin(3 * phase)
            segments.append(envelope * (tone + 0.016 * rng.standard_normal(count)))
            gap = 0.08 if word.endswith((",", ";", ":")) else 0.025
            segments.append(np.zeros(round(KOKORO_RATE * gap / speed)))
        return np.concatenate(segments) if segments else np.empty(0)


def synth_script(lines, out_wav, timings_json, voice="mock", speed=1.0, *, backend=None):
    """Write narration and word timings using an offline mock by default."""
    if not math.isfinite(speed) or speed <= 0:
        raise ValueError("speed must be positive and finite")
    backend = MockTTS() if backend is None else backend
    segments = []
    timings = []
    cursor = 0
    for line in lines:
        text = line["text"]
        pause = float(line.get("pause_after", 0.12))
        if not math.isfinite(pause) or pause < 0:
            raise ValueError("pause_after must be nonnegative and finite")
        samples = np.empty(0)
        if text.strip():
            result = backend.synthesize(text, voice, speed)
            samples = _trim_silence(np.asarray(result, dtype=np.float64), KOKORO_RATE)

        start = cursor / SAMPLE_RATE
        rendered = _upsample(samples)
        cursor += len(rendered)
        end = cursor / SAMPLE_RATE
        words = distribute_words(text, samples, KOKORO_RATE, start)
        for word in words:
            word["start"] = min(word["start"], end)
            word["end"] = min(word["end"], end)
        timings.append({
            "text": text, "start": start, "end": end, "words": words,
        })
        pause_samples = round(pause * SAMPLE_RATE)
        segments.extend((rendered, np.zeros(pause_samples)))
        cursor += pause_samples

    document = {"duration": cursor / SAMPLE_RATE, "lines": timings}
    write_wav(out_wav, np.concatenate(segments) if segments else np.empty(0))
    timings_json = Path(timings_json)
    timings_json.parent.mkdir(parents=True, exist_ok=True)
    timings_json.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return document
