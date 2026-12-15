"""Generate the figures used in docs/how-recognition-works.md from the real pipeline.

    python docs/make_figures.py [path/to/song.wav] [path/to/other_song.wav]
"""
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config import (FRAME_SECONDS, SAMPLE_RATE, TARGET_DF_MAX, TARGET_DT_MAX,
                        TARGET_DT_MIN)
from src.fingerprint import find_peaks, generate_hashes, load_audio, spectrogram_db

OUT = Path(__file__).resolve().parent / "figures"
OUT.mkdir(exist_ok=True)
HZ_PER_BIN = SAMPLE_RATE / 1024
rng = np.random.default_rng(0)

song = sys.argv[1] if len(sys.argv) > 1 else "data/synth/synth_018.wav"
other = sys.argv[2] if len(sys.argv) > 2 else "data/synth/synth_033.wav"
y = load_audio(song)
y_other = load_audio(other)


def noisy(x, snr_db):
    n = rng.standard_normal(len(x)).astype(np.float32)
    return x + n * np.sqrt(np.mean(x**2) / (np.mean(n**2) * 10 ** (snr_db / 10)))


def extent(S):
    return [0, S.shape[1] * FRAME_SECONDS, 0, S.shape[0] * HZ_PER_BIN]


def save(fig, name):
    fig.tight_layout()
    fig.savefig(OUT / name, dpi=130)
    plt.close(fig)
    print("wrote", OUT / name)


# 1. waveform -> spectrogram -------------------------------------------------------
seg = y[: 8 * SAMPLE_RATE]
S = spectrogram_db(seg)
fig, ax = plt.subplots(2, 1, figsize=(10, 6), gridspec_kw={"height_ratios": [1, 2.5]})
ax[0].plot(np.arange(len(seg)) / SAMPLE_RATE, seg, lw=0.4, color="k")
ax[0].set(title="1) Waveform: amplitude over time", xlabel="time (s)", xlim=(0, 8))
ax[1].imshow(S, origin="lower", aspect="auto", extent=extent(S), cmap="magma", vmin=-20, vmax=40)
ax[1].set(title="2) Spectrogram (STFT, log magnitude, whitened): energy per frequency over time",
          xlabel="time (s)", ylabel="frequency (Hz)")
save(fig, "01_spectrogram.png")

# 2. constellation map ---------------------------------------------------------------
P = find_peaks(S)
fig, ax = plt.subplots(1, 2, figsize=(13, 5))
ax[0].imshow(S, origin="lower", aspect="auto", extent=extent(S), cmap="magma", vmin=-20, vmax=40)
ax[0].scatter(P[:, 0] * FRAME_SECONDS, P[:, 1] * HZ_PER_BIN, s=10, c="cyan")
ax[0].set(title="Peaks on top of the spectrogram", xlabel="time (s)", ylabel="frequency (Hz)")
ax[1].scatter(P[:, 0] * FRAME_SECONDS, P[:, 1] * HZ_PER_BIN, s=8, c="k")
ax[1].set(title=f"3) Constellation map: only the peaks are kept ({len(P)} points in 8 s)",
          xlabel="time (s)", ylim=ax[0].get_ylim(), xlim=ax[0].get_xlim())
save(fig, "02_constellation.png")

# 3. anchor + target zone ---------------------------------------------------------------
fig, ax = plt.subplots(figsize=(10, 5))
ax.scatter(P[:, 0] * FRAME_SECONDS, P[:, 1] * HZ_PER_BIN, s=8, c="0.6")
anchor = P[len(P) // 3]
t1, f1 = anchor
zone = (P[:, 0] >= t1 + TARGET_DT_MIN) & (P[:, 0] <= t1 + TARGET_DT_MAX) & (np.abs(P[:, 1] - f1) <= TARGET_DF_MAX)
targets = P[zone][:8]
ax.add_patch(plt.Rectangle(((t1 + TARGET_DT_MIN) * FRAME_SECONDS, (f1 - TARGET_DF_MAX) * HZ_PER_BIN),
                           (TARGET_DT_MAX - TARGET_DT_MIN) * FRAME_SECONDS, 2 * TARGET_DF_MAX * HZ_PER_BIN,
                           fill=True, alpha=0.12, color="tab:green", label="target zone"))
for t2, f2 in targets:
    ax.plot([t1 * FRAME_SECONDS, t2 * FRAME_SECONDS], [f1 * HZ_PER_BIN, f2 * HZ_PER_BIN], c="tab:green", lw=1)
ax.scatter([t1 * FRAME_SECONDS], [f1 * HZ_PER_BIN], s=80, c="tab:red", zorder=3, label="anchor")
ax.scatter(targets[:, 0] * FRAME_SECONDS, targets[:, 1] * HZ_PER_BIN, s=30, c="tab:green", zorder=3)
t2, f2 = targets[0]
ax.annotate(f"hash = (f1={f1}, f2={f2}, dt={t2 - t1})  stored with time t1={t1}",
            (t2 * FRAME_SECONDS, f2 * HZ_PER_BIN), xytext=(10, 25), textcoords="offset points",
            fontsize=9, arrowprops=dict(arrowstyle="->"))
ax.set(title="4) Landmarks: each anchor is paired with peaks in a zone ahead of it",
       xlabel="time (s)", ylabel="frequency (Hz)",
       xlim=((t1 - 40) * FRAME_SECONDS, (t1 + 110) * FRAME_SECONDS),
       ylim=(max(0, (f1 - 2 * TARGET_DF_MAX) * HZ_PER_BIN), (f1 + 2 * TARGET_DF_MAX) * HZ_PER_BIN))
ax.legend(loc="upper right")
save(fig, "03_landmarks.png")

# 4. matching: scatter + offset histogram ---------------------------------------------------
db_true = generate_hashes(find_peaks(spectrogram_db(y)))
db_other = generate_hashes(find_peaks(spectrogram_db(y_other)))
start = 12.0
q = noisy(y[int(start * SAMPLE_RATE): int((start + 5) * SAMPLE_RATE)], 5)
qh = generate_hashes(find_peaks(spectrogram_db(q)))


def pairs(db):
    idx = {}
    for h, t in db:
        idx.setdefault(int(h), []).append(int(t))
    return np.array([(qt, dt) for h, qt in qh for dt in idx.get(int(h), [])]).reshape(-1, 2)


fig, ax = plt.subplots(2, 2, figsize=(12, 8))
for col, (name, db) in enumerate([("correct song", db_true), ("different song", db_other)]):
    m = pairs(db)
    ax[0, col].scatter(m[:, 0] * FRAME_SECONDS, m[:, 1] * FRAME_SECONDS, s=6)
    ax[0, col].set(title=f"5) Matching hashes vs {name} ({len(m)} hits)",
                   xlabel="time in query clip (s)", ylabel="time in database song (s)")
    off = (m[:, 1] - m[:, 0]) * FRAME_SECONDS
    ax[1, col].hist(off, bins=np.arange(-35, 35, FRAME_SECONDS * 2), color="tab:blue")
    ax[1, col].set(title="6) Histogram of (db time - query time)", xlabel="offset (s)", ylabel="hashes")
ax[1, 0].annotate(f"peak at ~{start:.0f}s = where the clip starts", (start, 0), xytext=(-25, 40),
                  textcoords="offset points", arrowprops=dict(arrowstyle="->"))
save(fig, "04_matching.png")

# 5. robustness: which peaks survive noise ----------------------------------------------------
clean_seg = y[int(start * SAMPLE_RATE): int((start + 5) * SAMPLE_RATE)]
fig, ax = plt.subplots(1, 3, figsize=(15, 4.2), sharey=True)
Pc = find_peaks(spectrogram_db(clean_seg))
setc = {tuple(p) for p in Pc}
for a, snr in zip(ax, [20, 5, 0]):
    Pn = find_peaks(spectrogram_db(noisy(clean_seg, snr)))
    # a peak "survives" if one exists within +/-1 frame and +/-1 bin
    surv = np.array([any((p[0] + dt, p[1] + df) in setc for dt in (-1, 0, 1) for df in (-1, 0, 1)) for p in Pn])
    a.scatter(Pc[:, 0] * FRAME_SECONDS, Pc[:, 1] * HZ_PER_BIN, s=14, facecolors="none", edgecolors="0.6", label="clean peaks")
    a.scatter(Pn[surv, 0] * FRAME_SECONDS, Pn[surv, 1] * HZ_PER_BIN, s=8, c="tab:green", label="survived")
    a.scatter(Pn[~surv, 0] * FRAME_SECONDS, Pn[~surv, 1] * HZ_PER_BIN, s=8, c="tab:red", label="new (noise)")
    a.set(title=f"7) White noise at {snr} dB SNR: {surv.mean():.0%} of peaks survive", xlabel="time (s)")
ax[0].set_ylabel("frequency (Hz)")
ax[0].legend(loc="upper right", fontsize=8)
save(fig, "05_robustness.png")
