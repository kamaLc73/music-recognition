import argparse
from pathlib import Path
from typing import Tuple

from mutagen import File as MutagenFile
from tqdm import tqdm

from .config import DATA_DIR, SUPPORTED_EXTS
from .db import connect, init_db, insert_fingerprints, insert_track
from .fingerprint import fingerprint_from_audio


def _read_metadata(path: Path) -> Tuple[str, str]:
    try:
        audio = MutagenFile(path)
        if not audio:
            return (path.stem, "")
        title = ""
        artist = ""
        if audio.tags:
            title = str(audio.tags.get("TIT2", "") or audio.tags.get("title", "") or "")
            artist = str(audio.tags.get("TPE1", "") or audio.tags.get("artist", "") or "")
        return (title or path.stem, artist)
    except Exception:
        return (path.stem, "")


def index_folder(folder: Path, limit: int | None = None, skip_errors: bool = True) -> None:
    conn = connect()
    init_db(conn)

    audio_files = [p for p in folder.rglob("*") if p.suffix.lower() in SUPPORTED_EXTS]
    if limit is not None:
        audio_files = audio_files[:limit]
    if not audio_files:
        print("No audio files found.")
        return

    for path in tqdm(audio_files, desc="Indexing"):
        title, artist = _read_metadata(path)
        track_id = insert_track(conn, title, artist, str(path))
        try:
            hashes = fingerprint_from_audio(str(path))
            insert_fingerprints(conn, track_id, hashes)
        except Exception as exc:
            if skip_errors:
                print(f"Skip (error): {path} -> {exc}")
                continue
            raise

    print("Indexing completed.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Index a folder of audio files")
    parser.add_argument("folder", nargs="?", default=str(DATA_DIR), help="Path to audio folder")
    parser.add_argument("--limit", type=int, default=None, help="Max number of files to index")
    parser.add_argument(
        "--no-skip-errors",
        action="store_true",
        help="Stop on first error instead of skipping",
    )
    args = parser.parse_args()
    index_folder(Path(args.folder), limit=args.limit, skip_errors=not args.no_skip_errors)


if __name__ == "__main__":
    main()
