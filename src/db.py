"""SQLite storage: one row per track, one row per (hash, track, anchor time).

The `fingerprints.hash` index is the inverted index: hash -> every place it occurs.
"""
import sqlite3
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np

from .config import DB_PATH, SCHEMA_VERSION

TRACK_COLUMNS = "id, title, artist, path, duration, n_hashes"


class SchemaError(RuntimeError):
    pass


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    conn.execute("PRAGMA cache_size=-200000;")  # ~200 MB page cache
    return conn


def init_db(conn: sqlite3.Connection, reset: bool = False) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    has_tables = conn.execute(
        "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='fingerprints'"
    ).fetchone()[0]
    if reset or (has_tables and version != SCHEMA_VERSION):
        if not reset:
            raise SchemaError(
                f"Database uses fingerprint schema v{version}, code expects v{SCHEMA_VERSION}. "
                "Re-index with --reset (old fingerprints are incompatible)."
            )
        conn.executescript("DROP TABLE IF EXISTS fingerprints; DROP TABLE IF EXISTS tracks;")

    conn.executescript(
        f"""
        CREATE TABLE IF NOT EXISTS tracks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            artist TEXT,
            path TEXT UNIQUE,
            duration REAL,
            n_hashes INTEGER
        );
        CREATE TABLE IF NOT EXISTS fingerprints (
            hash INTEGER NOT NULL,
            track_id INTEGER NOT NULL,
            offset INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_fp_hash ON fingerprints(hash);
        CREATE INDEX IF NOT EXISTS idx_fp_track ON fingerprints(track_id);
        PRAGMA user_version = {SCHEMA_VERSION};
        """
    )
    conn.commit()


def is_indexed(conn: sqlite3.Connection, path: str) -> bool:
    return conn.execute("SELECT 1 FROM tracks WHERE path = ?", (path,)).fetchone() is not None


def add_track(
    conn: sqlite3.Connection,
    title: str,
    artist: str,
    path: str,
    duration: float,
    hashes: np.ndarray,
) -> int:
    """Insert a track and its hashes in one transaction (all or nothing)."""
    with conn:
        cur = conn.execute(
            "INSERT INTO tracks(title, artist, path, duration, n_hashes) VALUES (?, ?, ?, ?, ?)",
            (title, artist, path, duration, int(len(hashes))),
        )
        track_id = int(cur.lastrowid)
        conn.executemany(
            "INSERT INTO fingerprints(hash, track_id, offset) VALUES (?, ?, ?)",
            ((int(h), track_id, int(t)) for h, t in hashes),
        )
    return track_id


def delete_track(conn: sqlite3.Connection, track_id: int) -> Optional[str]:
    """Remove a track and its hashes. Returns the stored audio path, or None if absent."""
    row = conn.execute("SELECT path FROM tracks WHERE id = ?", (track_id,)).fetchone()
    if row is None:
        return None
    with conn:
        conn.execute("DELETE FROM fingerprints WHERE track_id = ?", (track_id,))
        conn.execute("DELETE FROM tracks WHERE id = ?", (track_id,))
    return row[0]


def update_track(conn: sqlite3.Connection, track_id: int, title: str, artist: str) -> bool:
    with conn:
        cur = conn.execute(
            "UPDATE tracks SET title = ?, artist = ? WHERE id = ?", (title, artist, track_id)
        )
    return cur.rowcount > 0


def lookup(conn: sqlite3.Connection, hashes: np.ndarray) -> np.ndarray:
    """
    Batch lookup. Returns int64 array (n, 4): track_id, db_offset, query_offset, hash.
    """
    if len(hashes) == 0:
        return np.zeros((0, 4), dtype=np.int64)
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS q(hash INTEGER, qt INTEGER)")
    conn.execute("DELETE FROM q")
    conn.executemany("INSERT INTO q VALUES (?, ?)", ((int(h), int(t)) for h, t in hashes))
    rows = conn.execute(
        "SELECT f.track_id, f.offset, q.qt, q.hash FROM q JOIN fingerprints f ON f.hash = q.hash"
    ).fetchall()
    conn.execute("DELETE FROM q")
    conn.commit()
    if not rows:
        return np.zeros((0, 4), dtype=np.int64)
    return np.asarray(rows, dtype=np.int64)


def get_track(conn: sqlite3.Connection, track_id: int) -> Optional[Tuple[str, str, str]]:
    row = conn.execute(
        "SELECT title, artist, path FROM tracks WHERE id = ?", (track_id,)
    ).fetchone()
    if not row:
        return None
    return (row[0] or "", row[1] or "", row[2] or "")


def get_tracks(conn: sqlite3.Connection, ids: List[int]) -> List[tuple]:
    """Rows (TRACK_COLUMNS) for the given ids, in no particular order."""
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    return conn.execute(f"SELECT {TRACK_COLUMNS} FROM tracks WHERE id IN ({marks})", ids).fetchall()


def search_tracks(conn: sqlite3.Connection, q: str, offset: int, limit: int) -> Tuple[int, List[tuple]]:
    like = f"%{q}%"
    where = "WHERE title LIKE ? OR artist LIKE ?"
    total = conn.execute(f"SELECT count(*) FROM tracks {where}", (like, like)).fetchone()[0]
    rows = conn.execute(
        f"SELECT {TRACK_COLUMNS} FROM tracks {where} "
        "ORDER BY artist COLLATE NOCASE, title COLLATE NOCASE LIMIT ? OFFSET ?",
        (like, like, limit, offset),
    ).fetchall()
    return total, rows


def stats(conn: sqlite3.Connection) -> Tuple[int, int]:
    n_tracks = conn.execute("SELECT count(*) FROM tracks").fetchone()[0]
    n_fp = conn.execute("SELECT coalesce(sum(n_hashes), 0) FROM tracks").fetchone()[0]
    return n_tracks, n_fp
