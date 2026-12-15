"""Synthetic 'songs' for tests: random melodies with harmonics, unique per seed."""
import io

import numpy as np
import soundfile as sf

from src.config import SAMPLE_RATE


def make_song(seed: int, seconds: float = 30.0, sr: int = SAMPLE_RATE) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(seconds * sr)
    y = np.zeros(n, dtype=np.float32)
    t = np.arange(n) / sr
    pos = 0
    while pos < n:
        length = int(rng.uniform(0.12, 0.4) * sr)
        end = min(n, pos + length)
        env = np.hanning(end - pos).astype(np.float32)
        for _ in range(rng.integers(1, 4)):  # 1-3 simultaneous notes
            f0 = 110 * 2 ** (rng.integers(0, 40) / 12)
            for k, amp in enumerate((1.0, 0.5, 0.25), start=1):
                y[pos:end] += amp * env * np.sin(2 * np.pi * f0 * k * t[pos:end]).astype(np.float32)
        pos = end
    y += 0.01 * rng.standard_normal(n).astype(np.float32)
    return 0.3 * y / np.abs(y).max()


def wav_bytes(y: np.ndarray, sr: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, y, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def add_noise(y: np.ndarray, snr_db: float, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    noise = rng.standard_normal(len(y)).astype(np.float32)
    scale = np.sqrt(np.mean(y**2) / (np.mean(noise**2) * 10 ** (snr_db / 10)))
    return (y + scale * noise).astype(np.float32)
