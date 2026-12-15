"""Web API + frontend.

    python -m src.api            # http://127.0.0.1:8000

Environment: MR_DB (database path), MR_LIBRARY (folder for uploaded songs), PORT.
"""
import os
import shutil
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import BASE_DIR, DB_PATH, FRAME_SECONDS, N_FFT, SAMPLE_RATE
from .db import SchemaError, connect, get_tracks, init_db, search_tracks, stats, update_track
from .fingerprint import load_audio
from .library import LibraryError, add_song, remove_song
from .recognize import recognize_audio

WEB_DIR = BASE_DIR / "web"
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_PEAKS_RETURNED = 4000  # constellation points sent to the UI

app = FastAPI(title="SoundMatch")


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    try:
        conn = connect(DB_PATH)
        init_db(conn)
    except SchemaError as exc:
        raise HTTPException(503, str(exc))
    except sqlite3.Error as exc:
        raise HTTPException(503, f"Cannot open database {DB_PATH}: {exc}")
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def saved_upload(file: UploadFile) -> Iterator[Path]:
    """Write an upload to a temp file (keeping its extension) and delete it afterwards."""
    suffix = Path(file.filename or "clip.wav").suffix.lower() or ".wav"
    fd, tmp = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as out:
            shutil.copyfileobj(file.file, out, length=1024 * 1024)
        if os.path.getsize(tmp) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "File too large (max 100 MB)")
        if os.path.getsize(tmp) == 0:
            raise HTTPException(400, "Empty file")
        yield Path(tmp)
    finally:
        os.unlink(tmp)


def track_json(row) -> dict:
    tid, title, artist, path, duration, n_hashes = row
    return {
        "id": tid,
        "title": title or "Untitled",
        "artist": artist or "",
        "duration": duration,
        "hashes": n_hashes,
        "available": Path(path).is_file(),
    }


# ---------- library ----------
@app.get("/api/stats")
def get_stats():
    with db() as conn:
        n_tracks, n_hashes = stats(conn)
    return {"tracks": n_tracks, "hashes": n_hashes}


@app.get("/api/tracks")
def list_tracks(q: str = "", offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
    with db() as conn:
        total, rows = search_tracks(conn, q.strip(), offset, limit)
    return {"total": total, "items": [track_json(r) for r in rows]}


@app.post("/api/tracks", status_code=201)
def create_track(file: UploadFile = File(...), title: str = Form(""), artist: str = Form("")):
    with saved_upload(file) as tmp, db() as conn:
        try:
            song = add_song(conn, tmp, file.filename or tmp.name, title, artist)
        except LibraryError as exc:
            raise HTTPException(exc.status, {"message": str(exc), "existing_id": exc.existing_id})
        return track_json(get_tracks(conn, [song.track_id])[0])


class TrackUpdate(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    artist: str = Field("", max_length=300)


@app.patch("/api/tracks/{track_id}")
def edit_track(track_id: int, body: TrackUpdate):
    with db() as conn:
        if not update_track(conn, track_id, body.title.strip(), body.artist.strip()):
            raise HTTPException(404, "Song not found")
        return track_json(get_tracks(conn, [track_id])[0])


@app.delete("/api/tracks/{track_id}", status_code=204)
def delete_track(track_id: int):
    with db() as conn:
        if not remove_song(conn, track_id):
            raise HTTPException(404, "Song not found")


@app.get("/api/tracks/{track_id}/audio")
def track_audio(track_id: int):
    with db() as conn:
        row = conn.execute("SELECT path FROM tracks WHERE id = ?", (track_id,)).fetchone()
    if not row or not Path(row[0]).is_file():
        raise HTTPException(404, "Audio file not found")
    return FileResponse(row[0])


# ---------- recognition ----------
@app.post("/api/recognize")
def recognize(file: UploadFile = File(...)):
    with saved_upload(file) as tmp:
        try:
            y = load_audio(str(tmp))
        except Exception:
            raise HTTPException(400, "Could not decode audio (try WAV, MP3, FLAC or OGG)")
    if len(y) < SAMPLE_RATE:
        raise HTTPException(400, "Clip too short (need at least 1 second)")

    with db() as conn:
        res = recognize_audio(conn, y)
        meta = {r[0]: r for r in get_tracks(conn, [c.track_id for c in res.candidates])}

    peaks = res.peaks
    if len(peaks) > MAX_PEAKS_RETURNED:
        peaks = peaks[np.linspace(0, len(peaks) - 1, MAX_PEAKS_RETURNED).astype(int)]
    hz_per_bin = SAMPLE_RATE / N_FFT

    return {
        "matched": res.matched,
        "confidence": round(res.confidence, 3),
        "query_seconds": round(len(y) / SAMPLE_RATE, 2),
        "n_query_hashes": res.n_query_hashes,
        "n_peaks": int(len(res.peaks)),
        "ms": round(res.seconds * 1000),
        "candidates": [
            {**track_json(meta[c.track_id]), "score": c.score, "hits": c.raw_hits,
             "offset_s": round(c.offset_s, 2)}
            for c in res.candidates
            if c.track_id in meta
        ],
        "explain": {
            "peaks": [[round(t * FRAME_SECONDS, 3), round(f * hz_per_bin)] for t, f in peaks.tolist()],
            "max_hz": SAMPLE_RATE // 2,
            "histogram": res.histogram,
        },
    }


if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")


def main() -> None:
    import uvicorn

    uvicorn.run("src.api:app", host="127.0.0.1", port=int(os.environ.get("PORT", 8000)))


if __name__ == "__main__":
    main()
