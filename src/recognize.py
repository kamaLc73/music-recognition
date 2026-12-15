"""Matching: hash lookup -> offset alignment -> ranked candidates with confidence."""
import argparse
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Tuple

import numpy as np

from .config import (
    CANDIDATE_TRACKS,
    DB_PATH,
    FRAME_SECONDS,
    MAX_HASH_HITS,
    MIN_ALIGNED,
    MIN_RATIO,
    OFFSET_TOLERANCE,
    SAMPLE_RATE,
    TOP_K,
)
from .db import connect, get_track, init_db, lookup
from .fingerprint import find_peaks, generate_hashes, load_audio, spectrogram_db


@dataclass
class Candidate:
    track_id: int
    score: int            # hashes agreeing on one time offset
    offset_s: float       # where in the track the query starts
    raw_hits: int         # hashes matched regardless of alignment
    title: str = ""
    artist: str = ""
    path: str = ""


@dataclass
class Result:
    matched: bool
    confidence: float                 # 0..1
    candidates: List[Candidate] = field(default_factory=list)
    n_query_hashes: int = 0
    seconds: float = 0.0
    peaks: np.ndarray = field(default_factory=lambda: np.zeros((0, 2), dtype=np.int32))
    histogram: List[Tuple[float, int]] = field(default_factory=list)  # best track: (offset s, votes)

    @property
    def best(self):
        return self.candidates[0] if self.candidates else None


def _aligned_score(db_off: np.ndarray, q_off: np.ndarray):
    """Best (count, offset) of the offset histogram, merging +/- OFFSET_TOLERANCE frames."""
    d = db_off - q_off
    vals, counts = np.unique(d, return_counts=True)
    if OFFSET_TOLERANCE > 0 and len(vals) > 1:
        # For each distinct offset, sum the counts of offsets within the tolerance window.
        lo = np.searchsorted(vals, vals - OFFSET_TOLERANCE, side="left")
        hi = np.searchsorted(vals, vals + OFFSET_TOLERANCE, side="right")
        csum = np.r_[0, np.cumsum(counts)]
        counts = csum[hi] - csum[lo]
    i = int(np.argmax(counts))
    return int(counts[i]), int(vals[i])


def rank_candidates(matches: np.ndarray) -> List[Candidate]:
    if len(matches) == 0:
        return []
    track, db_off, q_off, h = matches.T

    # Drop very common hashes: they hit many tracks and only add noise.
    uh, inv, hcount = np.unique(h, return_inverse=True, return_counts=True)
    keep = hcount[inv] <= MAX_HASH_HITS
    track, db_off, q_off = track[keep], db_off[keep], q_off[keep]
    if track.size == 0:
        return []

    # Cheap pre-filter: only align the tracks with the most raw hits.
    tids, raw = np.unique(track, return_counts=True)
    top = tids[np.argsort(-raw)[:CANDIDATE_TRACKS]]
    raw_by_tid = dict(zip(tids.tolist(), raw.tolist()))

    order = np.argsort(track, kind="stable")
    track, db_off, q_off = track[order], db_off[order], q_off[order]
    bounds = np.searchsorted(track, top, side="left"), np.searchsorted(track, top, side="right")

    cands = []
    for tid, a, b in zip(top.tolist(), *bounds):
        score, off = _aligned_score(db_off[a:b], q_off[a:b])
        cands.append(Candidate(tid, score, off * FRAME_SECONDS, raw_by_tid[tid]))
    cands.sort(key=lambda c: (-c.score, -c.raw_hits))
    return cands


def decide(cands: List[Candidate]):
    if not cands:
        return False, 0.0
    s1 = cands[0].score
    s2 = cands[1].score if len(cands) > 1 else 0
    ratio = s1 / max(s2, 1)
    matched = s1 >= MIN_ALIGNED and ratio >= MIN_RATIO
    # Confidence: how far the winner stands out from the runner-up, damped for tiny scores.
    confidence = (1 - s2 / s1) * min(1.0, s1 / (2 * MIN_ALIGNED)) if s1 else 0.0
    return matched, float(confidence)


def offset_histogram(matches: np.ndarray, track_id: int, bin_s: float = 0.5) -> List[Tuple[float, int]]:
    """Votes per time offset (db_time - query_time) for one track, in bins of `bin_s` seconds.

    A true match shows one tall spike: many hashes agree on where the clip sits in the song.
    """
    sel = matches[:, 0] == track_id
    if not sel.any():
        return []
    d = (matches[sel, 1] - matches[sel, 2]) * FRAME_SECONDS
    bins = np.floor(d / bin_s).astype(np.int64)
    vals, counts = np.unique(bins, return_counts=True)
    return [(round(float(v * bin_s), 2), int(c)) for v, c in zip(vals, counts)]


def recognize_audio(conn: sqlite3.Connection, y: np.ndarray, top_k: int = TOP_K) -> Result:
    t0 = time.perf_counter()
    peaks = find_peaks(spectrogram_db(y))
    hashes = generate_hashes(peaks)
    matches = lookup(conn, hashes)
    cands = rank_candidates(matches)
    matched, conf = decide(cands)
    cands = cands[:top_k]
    for c in cands:
        info = get_track(conn, c.track_id)
        if info:
            c.title, c.artist, c.path = info
    hist = offset_histogram(matches, cands[0].track_id) if cands else []
    return Result(matched, conf, cands, len(hashes), time.perf_counter() - t0, peaks, hist)


def main() -> None:
    parser = argparse.ArgumentParser(description="Recognize a song from an audio file")
    parser.add_argument("file", help="Path to audio clip")
    parser.add_argument("--db", default=str(DB_PATH))
    parser.add_argument("--start", type=float, default=0.0, help="Clip start (s)")
    parser.add_argument("--duration", type=float, default=None, help="Clip length (s)")
    args = parser.parse_args()

    conn = connect(Path(args.db))
    init_db(conn)
    y = load_audio(args.file)
    a = int(args.start * SAMPLE_RATE)
    b = None if args.duration is None else a + int(args.duration * SAMPLE_RATE)
    res = recognize_audio(conn, y[a:b])

    if res.matched:
        best = res.best
        print(f"MATCH  {best.artist} - {best.title}  (confidence {res.confidence:.2f})")
        print(f"       at {best.offset_s:.1f}s in {best.path}")
    else:
        print("No confident match. Closest candidates:")
    print(f"\n{'#':>2} {'score':>6} {'hits':>6} {'offset':>8}  track")
    for i, c in enumerate(res.candidates, 1):
        print(f"{i:>2} {c.score:>6} {c.raw_hits:>6} {c.offset_s:>7.1f}s  {c.artist} - {c.title}")
    print(f"\n{res.n_query_hashes} query hashes, {res.seconds * 1000:.0f} ms")


if __name__ == "__main__":
    main()
