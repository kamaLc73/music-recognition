Songs Recognition App using Audio Fingerprinting

This project is a starter for **Shazam‑style exact song identification** using audio fingerprinting.
RAG/Graph RAG is **not** used for recognition; it can be added later to enrich metadata.

## How it works (high level)
1) Convert audio to a spectrogram.
2) Detect spectral peaks.
3) Build hash pairs from peaks (like Shazam).
4) Store hashes in SQLite.
5) Query a clip and align hashes by offset to find the best match.

## Project structure
- [src/fingerprint.py](src/fingerprint.py) — fingerprint extraction
- [src/db.py](src/db.py) — SQLite storage
- [src/index.py](src/index.py) — index a music folder
- [src/recognize.py](src/recognize.py) — recognize a query file
- [requirements.txt](requirements.txt) — Python dependencies

## Setup
1) Create a virtual environment and install dependencies.
2) Put your audio files in a folder (any of: mp3, wav, flac, ogg, m4a).

## Download a learning dataset (FMA Small)
This will download **FMA Small** (8k tracks) and create a manifest:

```bash
python -m src.download_fma
```

Audio will be in:

```
data/fma/fma_small
```

## Index your library
Run the indexer to build the fingerprint database:

```bash
python -m src.index "C:\\path\\to\\your\\music"
```

## Recognize a song
Use a short clip from a song:

```bash
python -m src.recognize "C:\\path\\to\\query.wav"
```

## Notes
- This is a **starter** implementation for learning.
- Recognition quality depends on audio quality and database coverage.
- For production, consider ANN search (FAISS) and more robust fingerprints.

## Next steps (optional)
- Add a REST API (FastAPI)
- Add a UI
- Add RAG for metadata enrichment after recognition