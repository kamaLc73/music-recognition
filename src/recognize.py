import argparse
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

from .config import DATA_DIR
from .db import connect, get_track, init_db, query_hashes
from .fingerprint import fingerprint_from_audio


def _align_matches(matches: List[Tuple[int, int, int]]) -> Tuple[int, int]:
    """
    Returns (best_track_id, best_count) using offset alignment.
    """
    if not matches:
        return (0, 0)

    offset_counter: Dict[Tuple[int, int], int] = defaultdict(int)
    for track_id, db_time, query_time in matches:
        offset = db_time - query_time
        offset_counter[(track_id, offset)] += 1

    (best_track_id, _best_offset), best_count = max(
        offset_counter.items(), key=lambda x: x[1]
    )
    return (best_track_id, best_count)


def recognize_file(path: Path) -> None:
    conn = connect()
    init_db(conn)

    hashes = fingerprint_from_audio(str(path))
    matches = query_hashes(conn, hashes)
    track_id, count = _align_matches(matches)

    if track_id == 0:
        print("No match found.")
        return

    title, artist, stored_path = get_track(conn, track_id)
    print("Match found:")
    print(f"Title: {title}")
    print(f"Artist: {artist}")
    print(f"Path: {stored_path}")
    print(f"Score: {count}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Recognize a song from an audio file")
    parser.add_argument("file", nargs="?", default="", help="Path to audio file")
    args = parser.parse_args()

    if not args.file:
        print(f"Please provide a file path. Example: python -m src.recognize {DATA_DIR}\\sample.wav")
        return

    recognize_file(Path(args.file))


if __name__ == "__main__":
    main()
