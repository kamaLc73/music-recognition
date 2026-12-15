"""Adding and removing songs from the UI.

Uploaded audio is stored in LIBRARY_DIR under a content hash, so the exact same file is
never stored twice. Before indexing, the song is first *recognized* against the library:
if it already matches an existing track (same recording, different file), it is refused.
"""
import hashlib
import re
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from .config import DUPLICATE_MIN_CONFIDENCE, LIBRARY_DIR, SAMPLE_RATE, SUPPORTED_EXTS
from .db import add_track, delete_track, get_track, lookup
from .fingerprint import find_peaks, generate_hashes, load_audio, spectrogram_db
from .index import read_metadata
from .recognize import decide, rank_candidates


class LibraryError(ValueError):
    """Raised for user-facing problems (bad file, duplicate, ...)."""

    def __init__(self, message: str, status: int = 400, existing_id: Optional[int] = None):
        super().__init__(message)
        self.status = status
        self.existing_id = existing_id


@dataclass
class AddedSong:
    track_id: int
    title: str
    artist: str
    duration: float
    n_hashes: int


def guess_title_artist(path: Path, filename: str) -> Tuple[str, str]:
    """Tags first; otherwise parse 'Artist - Title.mp3'; otherwise the bare file name."""
    tag_title, tag_artist = read_metadata(path)
    if tag_title and tag_title != path.stem:  # read_metadata falls back to the stem
        return tag_title.strip(), (tag_artist or "").strip()
    stem = re.sub(r"_+", " ", Path(filename).stem).strip()
    if " - " in stem:
        artist, title = stem.split(" - ", 1)
        return title.strip() or "Untitled", artist.strip()
    return stem or "Untitled", (tag_artist or "").strip()


def add_song(
    conn: sqlite3.Connection,
    tmp_path: Path,
    filename: str,
    title: str = "",
    artist: str = "",
    library_dir: Path = LIBRARY_DIR,
) -> AddedSong:
    """Fingerprint an audio file and add it to the library (file is copied, not moved)."""
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTS:
        raise LibraryError(f"Unsupported format '{ext or '?'}'. Use: {', '.join(sorted(SUPPORTED_EXTS))}")

    digest = hashlib.sha1(tmp_path.read_bytes()).hexdigest()[:16]
    dest = (library_dir / f"{digest}{ext}").resolve()
    row = conn.execute("SELECT id, title FROM tracks WHERE path = ?", (str(dest),)).fetchone()
    if row:
        raise LibraryError(f"Already in your library as “{row[1]}”", 409, row[0])

    try:
        y = load_audio(str(tmp_path))
    except Exception:
        raise LibraryError("Could not decode this audio file")
    duration = len(y) / SAMPLE_RATE
    if duration < 3:
        raise LibraryError("Song is too short (need at least 3 seconds)")

    hashes = generate_hashes(find_peaks(spectrogram_db(y)))
    if len(hashes) == 0:
        raise LibraryError("No fingerprints found (is the file silent?)")

    # Same recording already indexed under another file?
    cands = rank_candidates(lookup(conn, hashes))
    matched, confidence = decide(cands)
    if matched and confidence >= DUPLICATE_MIN_CONFIDENCE:
        existing = get_track(conn, cands[0].track_id)
        name = existing[0] if existing else f"#{cands[0].track_id}"
        raise LibraryError(f"This recording is already in your library as “{name}”", 409, cands[0].track_id)

    guessed_title, guessed_artist = guess_title_artist(tmp_path, filename)
    title = (title or "").strip() or guessed_title
    artist = (artist or "").strip() or guessed_artist

    library_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(tmp_path, dest)
    try:
        track_id = add_track(conn, title, artist, str(dest), duration, hashes)
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    return AddedSong(track_id, title, artist, duration, int(len(hashes)))


def remove_song(conn: sqlite3.Connection, track_id: int, library_dir: Path = LIBRARY_DIR) -> bool:
    """Delete a track. Its audio file is deleted only if it lives in our library folder."""
    path = delete_track(conn, track_id)
    if path is None:
        return False
    p = Path(path)
    try:
        if p.resolve().parent == library_dir.resolve():
            p.unlink(missing_ok=True)
    except OSError:
        pass  # file in use / already gone: the index entry is removed anyway
    return True
