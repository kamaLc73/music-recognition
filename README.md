# SoundMatch — music recognition with audio fingerprints

A Shazam-style song identifier built from scratch: landmark fingerprints, an SQLite
inverted index, offset-histogram matching, and a web app to manage your library and
identify songs from the microphone or a file.

## How it works

1. **Spectrogram** — audio is resampled to 11 025 Hz mono and turned into a log-magnitude STFT.
2. **Constellation map** — keep only local maxima that stand out from their neighbourhood,
   capped at ~30 peaks per second.
3. **Hashes** — each peak (anchor) is paired with nearby later peaks; `(f1, f2, Δt)` is packed
   into one integer and stored with the anchor time.
4. **Index** — `hash → (song, time)` rows in SQLite, indexed on `hash`.
5. **Matching** — look up every hash of the query clip, then for each song count how many
   hits agree on the same `song_time − clip_time`. A real match is one tall spike in that
   histogram; its position tells *where* in the song the clip comes from.
6. **Decision** — accept the best song only if it has enough aligned hashes and clearly beats
   the runner-up.

The web app draws steps 2 and 5 for every query (constellation map + offset histogram).
A longer walkthrough is in [docs/how-recognition-works.md](docs/how-recognition-works.md).

## Project layout

| Path | Role |
|---|---|
| [src/config.py](src/config.py) | All parameters (STFT, peak picking, hashing, matching) |
| [src/fingerprint.py](src/fingerprint.py) | Audio loading, spectrogram, peaks, hashes |
| [src/db.py](src/db.py) | SQLite schema and queries |
| [src/recognize.py](src/recognize.py) | Offset alignment, ranking, confidence |
| [src/library.py](src/library.py) | Add / remove songs (duplicate detection) |
| [src/index.py](src/index.py) | CLI: index a whole folder |
| [src/api.py](src/api.py) | FastAPI backend + serves the web app |
| [web/](web/) | Frontend (HTML/CSS/JS, no build step) |
| [src/evaluate.py](src/evaluate.py) | Benchmark under noise / filtering / speed changes |
| [tests/](tests/) | End-to-end tests on synthetic audio |

## Setup

```powershell
py -3.12 -m venv env
.\env\Scripts\python -m pip install -r requirements.txt
```

MP3, WAV, FLAC and OGG are decoded directly; M4A/AAC needs [ffmpeg](https://ffmpeg.org) on the PATH.

## Run the web app

```powershell
.\env\Scripts\python -m src.api
```

Open <http://localhost:8000>, go to **Library → Add songs** (name files `Artist - Title.mp3`
or use tagged files), then **Identify** with the microphone or by dropping a clip.

Data lives in `data/` (git-ignored): `data/fingerprints.sqlite` and the uploaded audio in
`data/library/`. Override with the `MR_DB` and `MR_LIBRARY` environment variables.

## Command line

```powershell
.\env\Scripts\python -m src.index "C:\path\to\music"                       # index a folder
.\env\Scripts\python -m src.recognize "C:\path\to\clip.wav" --start 10 --duration 5
.\env\Scripts\python -m src.evaluate "C:\path\to\music" --n-index 500 --n-holdout 50
```

Re-index with `--reset` after changing fingerprint parameters (the schema version guards this).

## Tests

```powershell
.\env\Scripts\python -m pytest -q
```

## Roadmap

- [x] Audio identification (landmark fingerprints)
- [ ] Dataset of real vocal songs
- [ ] Cover / version detection (chroma features)
- [ ] Query by humming (melody contour)
- [ ] Similarity / recommendation (embeddings)
- [ ] One pipeline combining the four
