import hashlib
from typing import Iterable, List, Tuple

import librosa
import numpy as np
from scipy.ndimage import maximum_filter, generate_binary_structure, iterate_structure

from .config import (
    SAMPLE_RATE,
    N_FFT,
    HOP_LENGTH,
    PEAK_NEIGHBORHOOD_SIZE,
    AMP_MIN,
    FAN_VALUE,
    MIN_HASH_TIME_DELTA,
    MAX_HASH_TIME_DELTA,
)


def _get_spectrogram(y: np.ndarray) -> np.ndarray:
    S = np.abs(
        librosa.stft(
            y,
            n_fft=N_FFT,
            hop_length=HOP_LENGTH,
            window="hann",
            center=True,
        )
    )
    return librosa.amplitude_to_db(S, ref=np.max)


def _get_peaks(S_db: np.ndarray) -> List[Tuple[int, int]]:
    neighborhood = generate_binary_structure(2, 1)
    neighborhood = iterate_structure(neighborhood, PEAK_NEIGHBORHOOD_SIZE)
    local_max = maximum_filter(S_db, footprint=neighborhood) == S_db
    amps = S_db[local_max]
    j, i = np.where(local_max)
    peaks = list(zip(i, j, amps))
    peaks = [p for p in peaks if p[2] >= AMP_MIN]
    peaks.sort(key=lambda x: x[0])
    return [(p[0], p[1]) for p in peaks]


def generate_hashes(peaks: List[Tuple[int, int]]) -> Iterable[Tuple[str, int]]:
    for i in range(len(peaks)):
        for j in range(1, FAN_VALUE):
            if i + j < len(peaks):
                t1 = peaks[i][0]
                f1 = peaks[i][1]
                t2 = peaks[i + j][0]
                f2 = peaks[i + j][1]
                dt = t2 - t1
                if MIN_HASH_TIME_DELTA <= dt <= MAX_HASH_TIME_DELTA:
                    h = hashlib.sha1(f"{f1}|{f2}|{dt}".encode("utf-8")).hexdigest()[:20]
                    yield (h, t1)


def fingerprint_from_audio(path: str) -> List[Tuple[str, int]]:
    y, _sr = librosa.load(path, sr=SAMPLE_RATE, mono=True)
    S_db = _get_spectrogram(y)
    peaks = _get_peaks(S_db)
    return list(generate_hashes(peaks))
