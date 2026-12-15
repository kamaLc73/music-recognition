"""Benchmark recognition on degraded clips.

Splits a folder into an indexed set and a held-out set (songs NOT in the DB, used to
measure false positives), then queries random clips under several degradations.

    python -m src.evaluate data/fma/fma_small --n-index 1000 --n-holdout 100 --queries 100
"""
import argparse
import random
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.signal import butter, resample, sosfilt

from .config import DATA_DIR, SAMPLE_RATE
from .db import connect, init_db
from .fingerprint import load_audio
from .index import index_files, list_audio_files
from .recognize import recognize_audio

RNG = np.random.default_rng(0)


def add_noise(y, snr_db, kind="white"):
    noise = RNG.standard_normal(len(y)).astype(np.float32)
    if kind == "pink":  # 1/f spectrum, closer to room / crowd noise
        spec = np.fft.rfft(noise)
        spec /= np.sqrt(np.arange(1, len(spec) + 1))
        noise = np.fft.irfft(spec, n=len(y)).astype(np.float32)
    p_sig = np.mean(y**2) + 1e-12
    p_noise = np.mean(noise**2) + 1e-12
    return y + noise * np.sqrt(p_sig / (p_noise * 10 ** (snr_db / 10)))


def phone(y):
    sos = butter(4, [300, 3400], btype="band", fs=SAMPLE_RATE, output="sos")
    return sosfilt(sos, y).astype(np.float32)


def speed(y, factor):
    return resample(y, int(len(y) / factor)).astype(np.float32)


DEGRADATIONS = {
    "clean": lambda y: y,
    "gain-20dB": lambda y: y * 0.1,
    "white 10dB": lambda y: add_noise(y, 10),
    "white 5dB": lambda y: add_noise(y, 5),
    "white 0dB": lambda y: add_noise(y, 0),
    "pink 5dB": lambda y: add_noise(y, 5, "pink"),
    "pink 0dB": lambda y: add_noise(y, 0, "pink"),
    "phone+pink 5dB": lambda y: add_noise(phone(y), 5, "pink"),
    "speed +2%": lambda y: speed(y, 1.02),
}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder")
    p.add_argument("--db", default=str(DATA_DIR / "eval.sqlite"))
    p.add_argument("--n-index", type=int, default=500)
    p.add_argument("--n-holdout", type=int, default=50)
    p.add_argument("--queries", type=int, default=100, help="positive queries (tracks in DB)")
    p.add_argument("--clip", type=float, nargs="+", default=[3.0, 5.0, 10.0])
    p.add_argument("--deg", nargs="+", default=list(DEGRADATIONS), help="degradations to test")
    p.add_argument("--seed", type=int, default=0)
    args = p.parse_args()

    files = list_audio_files(Path(args.folder))
    random.Random(args.seed).shuffle(files)
    indexed, holdout = files[: args.n_index], files[args.n_index : args.n_index + args.n_holdout]

    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    index_files(indexed, db_path=Path(args.db))
    conn = connect(Path(args.db))
    init_db(conn)
    path_to_id = {p: i for i, p in conn.execute("SELECT id, path FROM tracks")}

    rnd = random.Random(args.seed + 1)
    positives = rnd.sample(indexed, min(args.queries, len(indexed)))
    queries = [(f, True) for f in positives] + [(f, False) for f in holdout]

    # stats[(deg, clip)] -> counters
    st = defaultdict(lambda: defaultdict(float))
    for qi, (f, is_pos) in enumerate(queries, 1):
        print(f"\rquery {qi}/{len(queries)}", end="", flush=True)
        truth = path_to_id.get(str(f.resolve())) if is_pos else None
        if is_pos and truth is None:
            continue  # failed to index
        try:
            y = load_audio(str(f))
        except Exception:
            continue
        for clip in args.clip:
            n = int(clip * SAMPLE_RATE)
            if len(y) <= n:
                continue
            a = rnd.randrange(0, len(y) - n)
            seg = y[a : a + n]
            for deg in args.deg:
                res = recognize_audio(conn, DEGRADATIONS[deg](seg))
                s = st[(deg, clip)]
                s["ms"] += res.seconds * 1000
                s["runs"] += 1
                if is_pos:
                    s["pos"] += 1
                    ids = [c.track_id for c in res.candidates]
                    if res.matched and ids[0] == truth:
                        s["correct"] += 1
                    elif res.matched:
                        s["wrong"] += 1
                    if ids and ids[0] == truth:
                        s["rank1"] += 1
                    if truth in ids:
                        s["top5"] += 1
                else:
                    s["neg"] += 1
                    s["fp"] += res.matched
    print()

    pct = lambda a, b: f"{100 * a / b:6.1f}%" if b else "    - "
    print(f"\n{'degradation':<16}{'clip':>6} {'correct':>8} {'rank1':>8} {'top5':>8} {'wrong':>8} {'FP(neg)':>8} {'ms':>6}")
    for deg in args.deg:
        for clip in args.clip:
            s = st.get((deg, clip))
            if not s:
                continue
            print(
                f"{deg:<16}{clip:>5.0f}s {pct(s['correct'], s['pos'])} {pct(s['rank1'], s['pos'])} {pct(s['top5'], s['pos'])} "
                f"{pct(s['wrong'], s['pos'])} {pct(s['fp'], s['neg'])} {s['ms'] / s['runs']:6.0f}"
            )


if __name__ == "__main__":
    main()
