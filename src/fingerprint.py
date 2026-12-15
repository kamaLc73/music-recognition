"""Shazam-style landmark fingerprinting.

1. Log-magnitude STFT (optionally whitened per frequency band, see config.WHITEN).
2. Constellation map: 2-D local maxima that stand out from their surroundings,
   capped to a fixed density so loud passages do not dominate.
3. Each anchor peak is paired with up to FAN_VALUE peaks in a target zone ahead of it;
   (f1, f2, dt) is packed into one 24-bit integer hash, stored with the anchor time.
"""
import shutil
import subprocess
from typing import Tuple

import librosa
import numpy as np
from scipy.ndimage import maximum_filter, uniform_filter

from .config import (
    FAN_VALUE,
    HOP_LENGTH,
    MAX_FREQ_BIN,
    MIN_FREQ_BIN,
    N_FFT,
    PEAK_FLOOR_DB,
    PEAK_FREQ_RADIUS,
    PEAK_MIN_CONTRAST_DB,
    PEAK_TIME_RADIUS,
    PEAKS_PER_SECOND,
    SAMPLE_RATE,
    TARGET_DF_MAX,
    TARGET_DT_MAX,
    TARGET_DT_MIN,
    WHITEN,
)

FRAMES_PER_SECOND = SAMPLE_RATE / HOP_LENGTH


def _load_with_ffmpeg(path: str) -> np.ndarray:
    """Decode anything ffmpeg understands (e.g. M4A/AAC) to mono float32 at SAMPLE_RATE."""
    exe = shutil.which("ffmpeg")
    if exe is None:
        raise RuntimeError("This format needs ffmpeg installed (https://ffmpeg.org)")
    out = subprocess.run(
        [exe, "-nostdin", "-loglevel", "error", "-i", path, "-f", "f32le", "-ac", "1",
         "-ar", str(SAMPLE_RATE), "-"],
        capture_output=True, check=True, timeout=300,
    )
    return np.frombuffer(out.stdout, dtype=np.float32).copy()


def load_audio(path: str) -> np.ndarray:
    """Mono float32 audio at SAMPLE_RATE. libsndfile first (WAV/FLAC/OGG/MP3), then ffmpeg."""
    try:
        y, _ = librosa.load(path, sr=SAMPLE_RATE, mono=True)
    except Exception:
        y = _load_with_ffmpeg(path)
    if y.size == 0:
        raise ValueError("No audio samples decoded")
    return y.astype(np.float32)


def spectrogram_db(y: np.ndarray) -> np.ndarray:
    """Log-magnitude spectrogram (freq x time), whitened per frequency bin."""
    S = np.abs(librosa.stft(y, n_fft=N_FFT, hop_length=HOP_LENGTH, window="hann", center=True))
    S_db = 20.0 * np.log10(S + 1e-10)
    # Whitening: remove each bin's typical level so bass doesn't swallow all peaks.
    # A per-bin offset doesn't move a 2-D local max much, so query and DB stay consistent.
    if WHITEN:
        S_db -= np.median(S_db, axis=1, keepdims=True)
    return S_db


def find_peaks(S_db: np.ndarray) -> np.ndarray:
    """Returns peaks as an int array of shape (n, 2): columns (time_frame, freq_bin), time-sorted."""
    S = S_db[: MAX_FREQ_BIN + 1]
    size = (2 * PEAK_FREQ_RADIUS + 1, 2 * PEAK_TIME_RADIUS + 1)
    is_max = maximum_filter(S, size=size, mode="constant", cval=-np.inf) == S
    contrast = S - uniform_filter(S, size=size, mode="nearest")
    mask = is_max & (contrast >= PEAK_MIN_CONTRAST_DB)
    mask[:MIN_FREQ_BIN] = False

    f, t = np.nonzero(mask)
    if f.size == 0:
        return np.zeros((0, 2), dtype=np.int32)
    amp = S[f, t]

    # Floor relative to the strongest peak (rejects silence / fade-outs).
    keep = amp >= amp.max() - PEAK_FLOOR_DB
    f, t, amp = f[keep], t[keep], amp[keep]

    # Density cap: in each 1-second block keep only the strongest PEAKS_PER_SECOND.
    block = (t / FRAMES_PER_SECOND).astype(np.int64)
    order = np.lexsort((-amp, block))  # by block, then by descending amplitude
    f, t, block = f[order], t[order], block[order]
    starts = np.r_[0, np.flatnonzero(np.diff(block)) + 1]
    rank = np.arange(block.size) - np.repeat(starts, np.diff(np.r_[starts, block.size]))
    sel = rank < PEAKS_PER_SECOND
    f, t = f[sel], t[sel]

    order = np.lexsort((f, t))
    return np.stack([t[order], f[order]], axis=1).astype(np.int32)


def pack_hash(f1: int, f2: int, dt: int) -> int:
    return (f1 << 15) | (f2 << 6) | dt


def unpack_hash(h: int) -> Tuple[int, int, int]:
    return (h >> 15) & 0x1FF, (h >> 6) & 0x1FF, h & 0x3F


def generate_hashes(peaks: np.ndarray) -> np.ndarray:
    """Returns int64 array of shape (n, 2): columns (hash, anchor_time)."""
    n = len(peaks)
    if n < 2:
        return np.zeros((0, 2), dtype=np.int64)
    t = peaks[:, 0].astype(np.int64)
    f = peaks[:, 1].astype(np.int64)
    out_h, out_t = [], []
    # Peaks are time-sorted, so each anchor's zone is a contiguous window.
    lo = np.searchsorted(t, t + TARGET_DT_MIN, side="left")
    hi = np.searchsorted(t, t + TARGET_DT_MAX, side="right")
    for i in range(n):
        j = np.arange(lo[i], hi[i])
        if j.size == 0:
            continue
        j = j[np.abs(f[j] - f[i]) <= TARGET_DF_MAX]
        j = j[:FAN_VALUE]  # nearest in time first
        if j.size == 0:
            continue
        dt = t[j] - t[i]
        out_h.append((f[i] << 15) | (f[j] << 6) | dt)
        out_t.append(np.full(j.size, t[i]))
    if not out_h:
        return np.zeros((0, 2), dtype=np.int64)
    return np.stack([np.concatenate(out_h), np.concatenate(out_t)], axis=1)


def fingerprint_audio(y: np.ndarray) -> np.ndarray:
    return generate_hashes(find_peaks(spectrogram_db(y)))


def fingerprint_file(path: str) -> Tuple[np.ndarray, float]:
    """Returns (hashes, duration_seconds)."""
    y = load_audio(path)
    return fingerprint_audio(y), len(y) / SAMPLE_RATE
