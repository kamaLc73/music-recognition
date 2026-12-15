import argparse
import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from mutagen import File as MutagenFile
from tqdm import tqdm

from .config import DATA_DIR, DB_PATH, SUPPORTED_EXTS
from .db import add_track, connect, init_db, is_indexed, stats
from .fingerprint import fingerprint_file


def read_metadata(path: Path) -> Tuple[str, str]:
    try:
        audio = MutagenFile(path, easy=True)
        if audio and audio.tags:
            title = (audio.tags.get("title") or [""])[0]
            artist = (audio.tags.get("artist") or [""])[0]
            return (title or path.stem, artist)
    except Exception:
        pass
    return (path.stem, "")


def list_audio_files(folder: Path) -> List[Path]:
    return sorted(p for p in folder.rglob("*") if p.suffix.lower() in SUPPORTED_EXTS)


def _work(path: str):
    hashes, duration = fingerprint_file(path)
    title, artist = read_metadata(Path(path))
    return path, title, artist, duration, hashes


def index_files(
    files: Sequence[Path],
    db_path: Path = DB_PATH,
    reset: bool = False,
    workers: Optional[int] = None,
) -> None:
    conn = connect(db_path)
    init_db(conn, reset=reset)

    todo = [str(p.resolve()) for p in files]
    todo = [p for p in todo if not is_indexed(conn, p)]
    if not todo:
        print("Nothing new to index.")
        return

    workers = workers or max(1, (os.cpu_count() or 2) - 1)
    errors = 0
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_work, p) for p in todo]
        for fut in tqdm(as_completed(futures), total=len(futures), desc="Indexing"):
            try:
                path, title, artist, duration, hashes = fut.result()
            except Exception as exc:  # corrupt / unreadable file
                errors += 1
                tqdm.write(f"Skip (error): {exc}")
                continue
            if len(hashes) == 0:
                errors += 1
                tqdm.write(f"Skip (no hashes): {path}")
                continue
            add_track(conn, title, artist, path, duration, hashes)

    n_tracks, n_fp = stats(conn)
    size_mb = Path(db_path).stat().st_size / 1e6
    print(f"Done. {n_tracks} tracks, {n_fp:,} hashes, {size_mb:.1f} MB, {errors} skipped.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Index a folder of audio files")
    parser.add_argument("folder", nargs="?", default=str(DATA_DIR), help="Path to audio folder")
    parser.add_argument("--db", default=str(DB_PATH), help="SQLite database path")
    parser.add_argument("--limit", type=int, default=None, help="Max number of files to index")
    parser.add_argument("--workers", type=int, default=None, help="Parallel processes")
    parser.add_argument("--reset", action="store_true", help="Drop existing database contents first")
    args = parser.parse_args()

    files = list_audio_files(Path(args.folder))
    if args.limit is not None:
        files = files[: args.limit]
    if not files:
        print("No audio files found.")
        return
    index_files(files, db_path=Path(args.db), reset=args.reset, workers=args.workers)


if __name__ == "__main__":
    main()
