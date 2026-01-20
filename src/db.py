import sqlite3
from pathlib import Path
from typing import Iterable, List, Tuple

from .config import DB_PATH


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS tracks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            artist TEXT,
            path TEXT UNIQUE
        );

        CREATE TABLE IF NOT EXISTS fingerprints (
            hash TEXT NOT NULL,
            track_id INTEGER NOT NULL,
            time INTEGER NOT NULL,
            FOREIGN KEY(track_id) REFERENCES tracks(id)
        );

        CREATE INDEX IF NOT EXISTS idx_fingerprints_hash ON fingerprints(hash);
        CREATE INDEX IF NOT EXISTS idx_fingerprints_track ON fingerprints(track_id);
        """
    )
    conn.commit()


def insert_track(conn: sqlite3.Connection, title: str, artist: str, path: str) -> int:
    cur = conn.cursor()
    cur.execute(
        "INSERT OR IGNORE INTO tracks(title, artist, path) VALUES (?, ?, ?)",
        (title, artist, path),
    )
    conn.commit()
    cur.execute("SELECT id FROM tracks WHERE path = ?", (path,))
    row = cur.fetchone()
    return int(row[0])


def insert_fingerprints(
    conn: sqlite3.Connection, track_id: int, hashes: Iterable[Tuple[str, int]]
) -> None:
    conn.executemany(
        "INSERT INTO fingerprints(hash, track_id, time) VALUES (?, ?, ?)",
        ((h, track_id, t) for h, t in hashes),
    )
    conn.commit()


def query_hashes(
    conn: sqlite3.Connection, hashes: Iterable[Tuple[str, int]]
) -> List[Tuple[int, int, int]]:
    """
    Returns list of (track_id, db_time, query_time) for all matching hashes.
    """
    cur = conn.cursor()
    results: List[Tuple[int, int, int]] = []
    for h, qt in hashes:
        cur.execute("SELECT track_id, time FROM fingerprints WHERE hash = ?", (h,))
        for track_id, db_time in cur.fetchall():
            results.append((track_id, int(db_time), int(qt)))
    return results


def get_track(conn: sqlite3.Connection, track_id: int) -> Tuple[str, str, str]:
    cur = conn.cursor()
    cur.execute("SELECT title, artist, path FROM tracks WHERE id = ?", (track_id,))
    row = cur.fetchone()
    if not row:
        return ("", "", "")
    return (row[0] or "", row[1] or "", row[2] or "")
