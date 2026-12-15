import argparse
import csv
import io
import urllib.request
import zipfile
from pathlib import Path
from typing import Dict

from .config import DATA_DIR

FMA_SMALL_URL = "https://os.unil.cloud.switch.ch/fma/fma_small.zip"
FMA_METADATA_URL = "https://os.unil.cloud.switch.ch/fma/fma_metadata.zip"


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        print(f"Skip download, exists: {dest}")
        return

    print(f"Downloading: {url}")
    with urllib.request.urlopen(url) as response:
        total = int(response.headers.get("Content-Length", 0))
        chunk = 1024 * 1024
        downloaded = 0
        with open(dest, "wb") as f:
            while True:
                data = response.read(chunk)
                if not data:
                    break
                f.write(data)
                downloaded += len(data)
                if total > 0:
                    pct = downloaded * 100 / total
                    print(f"  {pct:.1f}%", end="\r")
    print("Download complete.")


def _extract(zip_path: Path, out_dir: Path) -> None:
    print(f"Extracting: {zip_path}")
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(out_dir)
    print("Extraction complete.")


def _load_tracks_metadata(tracks_csv: Path) -> Dict[str, Dict[str, str]]:
    """
    Loads a lightweight map: track_id -> {title, artist, genre}

    FMA's tracks.csv uses a multi-row header. We combine the first two
    header rows into flattened column names like "track.title".
    """
    result: Dict[str, Dict[str, str]] = {}
    with open(tracks_csv, "r", encoding="utf-8") as f:
        reader = csv.reader(f)

        header_level1 = next(reader)
        header_level2 = next(reader)
        header_level3 = next(reader)

        headers = []
        for i in range(len(header_level1)):
            h1 = header_level1[i].strip()
            h2 = header_level2[i].strip()

            if i == 0 and header_level3[0].strip() == "track_id":
                headers.append("track_id")
            elif h1 and h2:
                headers.append(f"{h1}.{h2}")
            elif h2:
                headers.append(h2)
            else:
                headers.append(f"col_{i}")

        def idx(name: str) -> int:
            return headers.index(name)

        id_i = idx("track_id")
        title_i = idx("track.title")
        artist_i = idx("artist.name")
        genre_i = idx("track.genre_top")

        for row in reader:
            if len(row) <= id_i:
                continue
            track_id = row[id_i]
            if not track_id:
                continue
            result[track_id] = {
                "title": row[title_i] if len(row) > title_i else "",
                "artist": row[artist_i] if len(row) > artist_i else "",
                "genre": row[genre_i] if len(row) > genre_i else "",
            }
    return result


def _build_manifest(audio_root: Path, meta_root: Path, out_csv: Path) -> None:
    tracks_csv = meta_root / "fma_metadata" / "tracks.csv"
    if not tracks_csv.exists():
        print("tracks.csv not found; skipping manifest.")
        return

    meta = _load_tracks_metadata(tracks_csv)

    rows = []
    for audio_file in audio_root.rglob("*.mp3"):
        track_id = audio_file.stem
        info = meta.get(str(int(track_id)), {})  # CSV ids are unpadded ("2" vs "000002")
        rows.append(
            {
                "track_id": track_id,
                "title": info.get("title", ""),
                "artist": info.get("artist", ""),
                "genre": info.get("genre", ""),
                "path": str(audio_file),
            }
        )

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["track_id", "title", "artist", "genre", "path"]
        )
        writer.writeheader()
        writer.writerows(rows)

    print(f"Manifest saved: {out_csv}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Download and organize FMA dataset")
    parser.add_argument("--out", default=str(DATA_DIR / "fma"), help="Output folder")
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    zip_dir = out_dir / "zips"
    audio_zip = zip_dir / "fma_small.zip"
    meta_zip = zip_dir / "fma_metadata.zip"

    _download(FMA_SMALL_URL, audio_zip)
    _download(FMA_METADATA_URL, meta_zip)

    _extract(audio_zip, out_dir)
    _extract(meta_zip, out_dir)

    audio_root = out_dir / "fma_small"
    meta_root = out_dir
    manifest_csv = out_dir / "manifest.csv"
    _build_manifest(audio_root, meta_root, manifest_csv)

    print("Done. Use the audio folder to index:")
    print(f"python -m src.index \"{audio_root}\"")


if __name__ == "__main__":
    main()
