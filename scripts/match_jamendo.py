"""Search each Spotify liked song on Jamendo and report which ones exist there.

    python scripts/match_jamendo.py "<path to spotify_all_liked_songs_complete.csv>"

A Spotify song counts as found when a Jamendo result has
  - the same artist (after normalisation), and
  - a title that is at least 85 % similar.
Output: data/jamendo_matches.csv (one row per Spotify song, matched or not).
"""
import csv
import os
import re
import sys
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
CLIENT_ID = os.environ["JAMENDO_CLIENT_ID"]
API = "https://api.jamendo.com/v3.0/tracks/"
OUT = ROOT / "data" / "jamendo_matches.csv"
TITLE_MIN_SIMILARITY = 0.85


def normalise(text: str) -> str:
    """'Beyoncé - Halo (Remastered)' -> 'beyonce halo'."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"\(.*?\)|\[.*?\]|feat\..*|ft\..*| - .*", "", text)  # drop (Remix), feat., " - Live"
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def search_jamendo(artist: str, title: str) -> list:
    params = {"client_id": CLIENT_ID, "format": "json", "limit": 10, "search": f"{artist} {title}"}
    for attempt in range(3):
        try:
            r = requests.get(API, params=params, timeout=15)
            r.raise_for_status()
            return r.json().get("results", [])
        except requests.RequestException:
            time.sleep(2 * (attempt + 1))
    return []


def best_match(artist: str, title: str, results: list):
    a, t = normalise(artist), normalise(title)
    best, best_sim = None, 0.0
    for r in results:
        if normalise(r["artist_name"]) != a:
            continue
        sim = SequenceMatcher(None, t, normalise(r["name"])).ratio()
        if sim > best_sim:
            best, best_sim = r, sim
    return (best, best_sim) if best_sim >= TITLE_MIN_SIMILARITY else (None, best_sim)


def main(spotify_csv: str) -> None:
    songs = list(csv.DictReader(open(spotify_csv, encoding="utf-8")))
    OUT.parent.mkdir(exist_ok=True)
    found = 0
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["spotify_track_id", "artist", "title", "found", "title_similarity",
                    "jamendo_id", "jamendo_artist", "jamendo_title", "download_allowed", "license"])
        for i, s in enumerate(songs, 1):
            m, sim = best_match(s["artist_name"], s["track_name"],
                                search_jamendo(s["artist_name"], s["track_name"]))
            found += m is not None
            w.writerow([s["track_id"], s["artist_name"], s["track_name"], m is not None, round(sim, 2),
                        m and m["id"], m and m["artist_name"], m and m["name"],
                        m and m["audiodownload_allowed"], m and m["license_ccurl"]])
            print(f"\r{i}/{len(songs)}  trouvés: {found}", end="", flush=True)
            time.sleep(0.1)  # be polite to the API
    print(f"\n\n{found}/{len(songs)} titres trouvés sur Jamendo ({100 * found / len(songs):.1f}%)")
    print(f"Détails: {OUT}")


if __name__ == "__main__":
    main(sys.argv[1])
