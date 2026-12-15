# How audio recognition works: theory and this implementation

This guide explains, step by step, how a song is recognised from a short, noisy clip.
Each step lists the theory behind it, the parameters this project uses, and the code that
implements it. All figures are produced by [make_figures.py](make_figures.py) using the
project's own code, so they show what the system actually does.

---

## 0. What problem are we solving?

**Audio fingerprinting** (or *audio identification*) means finding the **exact recording**
a query clip comes from. It is one of several related tasks in Music Information Retrieval (MIR):

| Task | Question | Same recording? | Typical method |
|---|---|---|---|
| **Audio identification** (this project) | *Which recording is this?* | yes | spectral-peak landmarks, sub-band energy bits |
| Version / cover detection | *Is this a cover or a live version of song X?* | no | chroma or CQT features, learned embeddings |
| Query by humming | *Which song has this melody?* | no | pitch contours |
| Music similarity / recommendation | *What sounds like this?* | no | timbre or genre embeddings |

A good fingerprint should have these properties (Cano et al., 2005):

1. **Robustness**: it still matches after noise, compression, EQ, volume changes or recording through a phone microphone.
2. **Discriminability**: different recordings produce different fingerprints, so there are few false positives.
3. **Granularity**: a few seconds of audio are enough.
4. **Compactness and search speed**: millions of songs can be searched in milliseconds.

These four goals pull against each other. Every design choice below trades one against another.

---

## 1. From sound to numbers: sampling

A microphone measures air pressure over time. A computer stores that as **samples** taken
`sr` times per second. The **Nyquist theorem** says a sampling rate `sr` can represent
frequencies up to `sr/2`.

- This project uses `SAMPLE_RATE = 11025` Hz, so it keeps frequencies up to about 5.5 kHz.
- That band holds most of the stable, loud content in music: fundamentals, the main harmonics, and the vocals.
- Higher frequencies are quiet, are the first thing MP3 compression and phone mics remove, and would only make the computation more expensive.
- Every file is also converted to **mono**.

Code: `load_audio()` in [src/fingerprint.py](../src/fingerprint.py).

---

## 2. Spectrogram: which frequencies are present at each moment?

The waveform on its own says little about *which notes* are playing. The **Short-Time Fourier
Transform (STFT)** cuts the signal into short overlapping windows and runs a Fourier transform
on each one. The result is a spectrogram: energy as a function of *time* and *frequency*.

![spectrogram](figures/01_spectrogram.png)

Key parameters ([src/config.py](../src/config.py)):

| Parameter | Value | Meaning |
|---|---|---|
| `N_FFT` | 1024 samples | window length = 93 ms → frequency resolution 11025/1024 ≈ **10.8 Hz per bin** |
| `HOP_LENGTH` | 256 samples | the window moves 23 ms each step → **time resolution ≈ 23 ms** |
| window | Hann | smooth edges reduce spectral leakage |

**The time–frequency trade-off.** A longer window gives sharper frequency detail but blurs
timing, and a shorter window does the opposite (Δt·Δf ≥ constant). The original code used a
4096-sample window (0.37 s), which blurs note onsets. 1024 is a common compromise for this kind
of fingerprinting.

Magnitudes are converted to **decibels**: `20·log10(|X|)`. Our ears hear loudness roughly
logarithmically, and on a log scale a **volume change becomes an additive constant**. Local maxima
don't move when you add a constant, which is why the system is gain-invariant: the `gain-20dB`
row in the benchmark is 100%.

Code: `spectrogram_db()`.

---

## 3. Constellation map: keep only the peaks

This is the central idea of Wang (2003), the paper behind Shazam. Most of the spectrogram is
thrown away, and only the **local maxima**, the points louder than everything around them, are
kept. The resulting scatter plot looks like a star map, hence the name *constellation map*.

![constellation](figures/02_constellation.png)

**Why peaks?** When noise is *added* to music, the loud spectral peaks are the points most
likely to *stay* the loudest in their neighbourhood. Noise mostly fills in the quiet valleys.
So the peak *positions* (time, frequency) survive even when exact amplitudes don't. Amplitudes
are thrown away entirely, which also makes the system ignore EQ and volume.

How a peak is chosen (`find_peaks()`):

1. **Local maximum** in a rectangle of ±12 bins (±130 Hz) by ±6 frames (±140 ms): `scipy.ndimage.maximum_filter`.
2. **Contrast**: it must stand at least 6 dB above the local mean, so flat regions don't produce fake peaks.
3. **Floor**: it must be within 60 dB of the loudest peak in the clip, which skips silence and fade-outs.
4. **Density cap**: keep at most 30 peaks per second, the strongest ones. This keeps the database size predictable and stops dense passages from dominating.

### Worked experiment: the whitening ablation

An early version **whitened** the spectrogram: it subtracted each frequency bin's median level
so that quiet bands would also produce peaks. The idea sounds sensible, since it spreads peaks
evenly across frequencies. The test below shows it is wrong for noise robustness. Whitening
raises quiet bands to the same level as loud ones, so noise in those bands becomes "peaks"
that the clean song never had.

![robustness](figures/05_robustness.png)

Measured over 10 songs with 5 s clips: the share of query peaks that also exist in the clean
song (within ±1 frame and ±1 bin):

| White-noise SNR | 20 dB | 10 dB | 5 dB | 0 dB |
|---|---|---|---|---|
| whitened | 49% | 24% | 12% | 7% |
| **plain log-magnitude** | **73%** | **44%** | **29%** | **22%** |

Effect on recognition (5 s clips, 50 synthetic songs):

| Condition | whitened | plain |
|---|---|---|
| white noise 5 dB | 44% | **100%** |
| white noise 0 dB | 30% | **98%** |
| pink noise 0 dB | 52% | **88%** |

This is an **ablation study**: you change one component, keep everything else fixed, and measure.
It's the standard way to justify a design choice in a report. Whitening is now off by default
(`WHITEN`, which can be turned back on with the `MR_WHITEN=1` environment variable).

---

## 4. Combinatorial hashing: turn peak pairs into searchable keys

A single peak (one frequency value, about 9 bits) is far too common to identify a song. Wang's
solution is to **pair peaks**. Each peak serves as an **anchor** and is paired with up to
`FAN_VALUE = 8` peaks in a **target zone** just ahead of it in time.

![landmarks](figures/03_landmarks.png)

Each pair becomes one **hash**:

```
hash = (f1, f2, dt)          f1, f2: frequency bins (9 bits each), dt: frames between them (6 bits)
packed into one 24-bit integer:  f1 << 15 | f2 << 6 | dt
stored as (hash, track_id, t1)   t1 = time of the anchor
```

Why this works:

- **Time-shift invariance.** The hash contains only the *relative* time `dt`, never the absolute time. A clip starting at 1:23 produces the same hashes as that part of the full song.
- **Specificity.** About 24 bits per hash instead of about 9 per single peak. Roughly speaking, a lookup returns 2^15 ≈ 30,000 times fewer random candidates.
- **The robustness cost.** A pair only survives if *both* of its peaks survive. If each peak survives with probability *p*, a hash survives with probability ≈ *p²*. With *p* = 0.29 (5 dB noise, from the table above), *p²* ≈ 0.08. So about 8% of query hashes still match exactly. That sounds low, but a 5 s clip makes about 1,000 hashes, which leaves about 80 correct ones. That's plenty, as the next section shows.
- **Fan-out trade-off.** More pairs per anchor give more chances for a pair to survive, but also more storage (linear in `FAN_VALUE`) and more random collisions.

Target zone used here: `dt` from 1 to 63 frames (23 ms to 1.46 s), and |f2 − f1| ≤ 96 bins (about 1 kHz).

Code: `generate_hashes()`.

---

## 5. Search: inverted index plus time alignment

**Indexing.** Every hash of every song goes into a table indexed by hash value (an *inverted
index*, the same structure a text search engine uses for words). See
[src/db.py](../src/db.py), table `fingerprints(hash, track_id, offset)` with an index on `hash`.

**Lookup.** Every hash from the query is looked up in one batched SQL join. Each hit gives
`(track_id, t_db, t_query)`.

**Time alignment, the key step.** If the clip really comes from song *S* starting at time *T*,
then for every *true* match `t_db − t_query = T`. All true matches agree on the same offset.
Random collisions are spread over all offsets. So for each candidate song we build a
**histogram of `t_db − t_query`** and look at its highest bar:

![matching](figures/04_matching.png)

Left: the correct song gives a sharp peak of 24 aligned hashes at the true position (12 s).
Right: a different song still gets random hits (23), but they don't line up, so its highest bar is only 2.

**Why random hits don't add up (back-of-envelope).**

- FMA Small has about 8,000 songs × 30 s × about 215 hashes/s ≈ 52 M stored hashes.
- With 2^24 ≈ 16.8 M possible hash values, a random query hash hits about 3 database rows by chance.
- A 5 s query (about 1,000 hashes) therefore gets about 3,000 random hits, spread over 8,000 songs × about 1,300 possible offsets.
- That's about 0.0003 per histogram bin. The ~80 true aligned hits stand out by orders of magnitude.

Real hash values are *not* uniformly distributed, because some intervals and pitches are very
common. That's why hashes with more than `MAX_HASH_HITS = 200` database hits are ignored as
uninformative. This is the same idea as stop-words and IDF in text retrieval.

Code: `rank_candidates()` and `_aligned_score()` in [src/recognize.py](../src/recognize.py). Offsets
within ±1 frame are merged (`OFFSET_TOLERANCE`) because peak positions can shift slightly.

---

## 6. Decision: match or no match?

The search *always* produces a best candidate, even for a song that isn't in the database. The
system therefore has to decide whether that candidate is trustworthy. This is a
**hypothesis test**: H0 = "the query is not in the database".

Current rule (`decide()`):

- score (aligned hashes) ≥ `MIN_ALIGNED = 8`, **and**
- score ≥ `MIN_RATIO = 2` × the runner-up's score.

Every threshold trades two errors against each other:

- **Missed match** (false negative): the song is in the database, but the system says "no match".
- **False positive**: the system names the wrong song, or a song that isn't in the database at all.

**Academic practice:** don't pick thresholds by hand. Sweep them and plot a **ROC curve**
(true-match rate vs false-positive rate), then choose an operating point, for example
"≤ 1% false positives". Choose it on a **tuning set** and report the result on a separate
**test set**. Tuning and reporting on the same queries overstates your results.

---

## 7. Evaluation methodology

[src/evaluate.py](../src/evaluate.py) implements the protocol:

1. Shuffle the dataset with a fixed seed so runs are reproducible.
2. **Index** N songs and **hold out** M songs that are never indexed. The held-out songs measure false positives.
3. For each query song, cut a random clip of 3, 5 or 10 s and apply a **degradation**: white or pink noise at a given SNR, a phone band-pass filter (300–3400 Hz), a gain change, or a +2% speed change.
4. Report:

| Metric | Definition |
|---|---|
| correct | the system says "match" and names the right song (the user-visible accuracy) |
| rank1 | the right song is ranked first, whether or not the system was confident (ranking quality) |
| top5 | the right song is among the 5 candidates |
| wrong | the system says "match" but names the wrong song |
| FP(neg) | the system says "match" for a song that isn't in the database |

**SNR (signal-to-noise ratio)** is `10·log10(P_signal / P_noise)` in dB. At 0 dB the noise is as loud as the music.

**Report uncertainty.** With n = 100 queries, a measured 90% has a 95% confidence interval of
roughly ±6%. A difference of 2–3% between two settings is not meaningful at that n. Use more
queries, or a paired test (McNemar's test) on the same queries.

---

## 8. Known limits and alternative methods

| Limitation | Why | Method that addresses it |
|---|---|---|
| **Speed or pitch change** (remixes, DJ sets, radio speed-up): this system scores 0% at +2% speed | `f1`, `f2` and `dt` all shift, so every hash changes | **Panako** (Six & Leman, 2014): triplets of peaks with *ratios* of time and frequency differences, which don't change under scaling. **Quad-based fingerprints** (Sonnleitner & Widmer, 2016). |
| **Very heavy noise or reverb** | few peaks survive (*p²* becomes small) | **Neural audio fingerprinting** (Chang et al., 2021): a CNN trained with contrastive learning to map clean and degraded 1 s segments to nearby vectors, searched with approximate nearest neighbours (FAISS). Clearly more robust, but needs GPU training. |
| **Bit-error-tolerant matching** | — | **Philips / Haitsma–Kalker (2002)**: 32-bit sub-band energy-difference codes per frame, matched by Hamming distance. A classic alternative to peaks. |
| **Covers and live versions** | a different recording means different peaks | Chroma or CQT features with learned embeddings (e.g. ByteCover). This is a different task (§0). |

**Suggested path for a report:**

1. Tune the landmark system properly on FMA, with an ROC curve and ablations of peak density, fan-out, target zone and clip length.
2. Implement one alternative, either Panako-style triplets for speed changes or Haitsma–Kalker as a classic baseline.
3. Compare both on the *same* protocol.
4. Optionally, add a small neural fingerprint as the modern baseline.

---

## 9. Map of the code

| Step | Function | File |
|---|---|---|
| load and resample | `load_audio` | [src/fingerprint.py](../src/fingerprint.py) |
| STFT and dB | `spectrogram_db` | same |
| constellation | `find_peaks` | same |
| landmark hashes | `generate_hashes` | same |
| store and index | `add_track`, `lookup` | [src/db.py](../src/db.py) |
| alignment and ranking | `rank_candidates`, `_aligned_score` | [src/recognize.py](../src/recognize.py) |
| decision | `decide` | same |
| benchmark | `main` | [src/evaluate.py](../src/evaluate.py) |
| all parameters | — | [src/config.py](../src/config.py) |

## 10. Exercises to build intuition

1. Set `PEAKS_PER_SECOND` to 10 and then to 60. Re-index, re-run the benchmark, and plot accuracy against database size.
2. Set `FAN_VALUE` to 3, 8 and 15. How do accuracy at 0 dB SNR, false positives and search time change?
3. Change `N_FFT` to 512 and 2048 (re-index each time). Which degradations get better or worse, and why (§2)?
4. Set `OFFSET_TOLERANCE = 0`. What happens to scores for noisy queries?
5. Sweep `MIN_ALIGNED` from 3 to 20 and plot the ROC curve from the `correct` and `FP(neg)` columns.

---

## References

- Wang, A. (2003). *An Industrial-Strength Audio Search Algorithm.* Proc. ISMIR. The Shazam paper, and the basis of this project.
- Haitsma, J., & Kalker, T. (2002). *A Highly Robust Audio Fingerprinting System.* Proc. ISMIR.
- Cano, P., Batlle, E., Kalker, T., & Haitsma, J. (2005). *A Review of Audio Fingerprinting.* Journal of VLSI Signal Processing, 41(3), 271–284.
- Ellis, D. P. W. (2009–2014). *Robust Landmark-Based Audio Fingerprinting* (audfprint), LabROSA, Columbia University. A reference Python implementation.
- Six, J., & Leman, M. (2014). *Panako – A Scalable Acoustic Fingerprinting System Handling Time-Scale and Pitch Modification.* Proc. ISMIR.
- Sonnleitner, R., & Widmer, G. (2016). *Robust Quad-Based Audio Fingerprinting.* IEEE/ACM Trans. Audio, Speech, and Language Processing, 24(3).
- Chang, S., et al. (2021). *Neural Audio Fingerprint for High-Specific Audio Retrieval Based on Contrastive Learning.* Proc. ICASSP.
- Defferrard, M., Benzi, K., Vandergheynst, P., & Bresson, X. (2017). *FMA: A Dataset for Music Analysis.* Proc. ISMIR.
- Müller, M. (2021). *Fundamentals of Music Processing* (2nd ed.), Springer. Chapter 7 covers audio identification. The free FMP notebooks that accompany the book are excellent for learning.
