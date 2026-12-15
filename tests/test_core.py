"""End-to-end checks of fingerprinting, matching and the web API (synthetic audio only)."""
import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.api import app
from src.config import SAMPLE_RATE
from src.fingerprint import find_peaks, fingerprint_audio, generate_hashes, pack_hash, spectrogram_db, unpack_hash
from tests.synth import add_noise, make_song, wav_bytes

SONGS = {seed: make_song(seed) for seed in range(1, 6)}
UNKNOWN = make_song(999)


def clip(y, start_s, dur_s):
    a = int(start_s * SAMPLE_RATE)
    return y[a : a + int(dur_s * SAMPLE_RATE)]


# ---------- fingerprint ----------
def test_hash_roundtrip():
    assert unpack_hash(pack_hash(300, 17, 42)) == (300, 17, 42)


def test_peaks_and_hashes_shapes():
    peaks = find_peaks(spectrogram_db(SONGS[1]))
    assert peaks.ndim == 2 and peaks.shape[1] == 2 and len(peaks) > 100
    assert np.all(np.diff(peaks[:, 0]) >= 0), "peaks must be time-sorted"
    hashes = generate_hashes(peaks)
    assert hashes.shape[1] == 2 and len(hashes) > len(peaks)


def test_silence_has_no_hashes():
    assert len(fingerprint_audio(np.zeros(SAMPLE_RATE * 5, dtype=np.float32))) == 0


# ---------- API ----------
@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        ids = {}
        for seed, y in SONGS.items():
            r = c.post("/api/tracks", files={"file": (f"Artist {seed} - Song {seed}.wav", wav_bytes(y), "audio/wav")})
            assert r.status_code == 201, r.text
            ids[seed] = r.json()["id"]
        c.ids = ids
        yield c


def recognize(client, y):
    r = client.post("/api/recognize", files={"file": ("q.wav", wav_bytes(y), "audio/wav")})
    assert r.status_code == 200, r.text
    return r.json()


def test_library_listing(client):
    data = client.get("/api/tracks").json()
    assert data["total"] == len(SONGS)
    first = data["items"][0]
    assert first["artist"] == "Artist 1" and first["title"] == "Song 1" and first["available"]
    assert client.get("/api/stats").json()["tracks"] == len(SONGS)
    assert client.get("/api/tracks?q=Song 3").json()["total"] == 1


@pytest.mark.parametrize("seed", list(SONGS))
def test_recognizes_clean_clip(client, seed):
    res = recognize(client, clip(SONGS[seed], 12.0, 5.0))
    assert res["matched"]
    best = res["candidates"][0]
    assert best["id"] == client.ids[seed]
    assert abs(best["offset_s"] - 12.0) < 0.2
    assert res["explain"]["peaks"] and res["explain"]["histogram"]


def test_recognizes_noisy_clip(client):
    res = recognize(client, add_noise(clip(SONGS[2], 5.0, 8.0), snr_db=5))
    assert res["matched"] and res["candidates"][0]["id"] == client.ids[2]


def test_unknown_song_not_matched(client):
    assert not recognize(client, clip(UNKNOWN, 3.0, 8.0))["matched"]


def test_duplicate_file_refused(client):
    r = client.post("/api/tracks", files={"file": ("again.wav", wav_bytes(SONGS[1]), "audio/wav")})
    assert r.status_code == 409
    assert r.json()["detail"]["existing_id"] == client.ids[1]


def test_same_recording_other_file_refused(client):
    louder = np.clip(SONGS[4] * 1.5, -1, 1)  # different bytes, same recording
    r = client.post("/api/tracks", files={"file": ("copy.wav", wav_bytes(louder), "audio/wav")})
    assert r.status_code == 409


def test_bad_uploads(client):
    assert client.post("/api/tracks", files={"file": ("x.txt", b"hello", "text/plain")}).status_code == 400
    assert client.post("/api/tracks", files={"file": ("x.wav", b"not audio", "audio/wav")}).status_code == 400
    assert client.post("/api/recognize", files={"file": ("x.wav", b"", "audio/wav")}).status_code == 400
    short = wav_bytes(np.zeros(SAMPLE_RATE // 2, dtype=np.float32))
    assert client.post("/api/recognize", files={"file": ("s.wav", short, "audio/wav")}).status_code == 400


def test_edit_and_delete(client):
    r = client.post("/api/tracks", files={"file": ("tmp.wav", wav_bytes(UNKNOWN), "audio/wav")},
                    data={"title": "Temp", "artist": "Me"})
    assert r.status_code == 201
    tid = r.json()["id"]
    assert client.get(f"/api/tracks/{tid}/audio").status_code == 200

    r = client.patch(f"/api/tracks/{tid}", json={"title": "Renamed", "artist": "Someone"})
    assert r.status_code == 200 and r.json()["title"] == "Renamed"
    assert client.patch(f"/api/tracks/{tid}", json={"title": ""}).status_code == 422

    assert recognize(client, clip(UNKNOWN, 3.0, 8.0))["candidates"][0]["id"] == tid
    assert client.delete(f"/api/tracks/{tid}").status_code == 204
    assert client.delete(f"/api/tracks/{tid}").status_code == 404
    assert client.get(f"/api/tracks/{tid}/audio").status_code == 404
    assert not recognize(client, clip(UNKNOWN, 3.0, 8.0))["matched"]


# ---------- audio formats ----------
@pytest.mark.parametrize("fmt", ["FLAC", "OGG", "MP3"])
def test_load_formats(tmp_path, fmt):
    import soundfile as sf
    from src.fingerprint import load_audio
    p = tmp_path / f"a.{fmt.lower()}"
    sf.write(p, SONGS[1][: 5 * SAMPLE_RATE], SAMPLE_RATE, format=fmt)
    y = load_audio(str(p))
    assert abs(len(y) / SAMPLE_RATE - 5) < 0.2


@pytest.mark.skipif(__import__("shutil").which("ffmpeg") is None, reason="ffmpeg not installed")
def test_load_m4a_via_ffmpeg(tmp_path):
    import subprocess
    import soundfile as sf
    from src.fingerprint import load_audio
    wav, m4a = tmp_path / "a.wav", tmp_path / "a.m4a"
    sf.write(wav, SONGS[1][: 5 * SAMPLE_RATE], SAMPLE_RATE)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(wav), str(m4a)], check=True)
    assert abs(len(load_audio(str(m4a))) / SAMPLE_RATE - 5) < 0.2
