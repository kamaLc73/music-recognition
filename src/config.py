import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = Path(os.environ.get("MR_DB", DATA_DIR / "fingerprints.sqlite"))
LIBRARY_DIR = Path(os.environ.get("MR_LIBRARY", DATA_DIR / "library"))  # songs added from the UI
SCHEMA_VERSION = 3  # bump whenever fingerprint parameters change

# --- Audio / spectrogram -----------------------------------------------------
SAMPLE_RATE = 11025          # Hz; content above ~5.5 kHz is not needed
N_FFT = 1024                 # ~93 ms window -> 10.8 Hz per bin, 513 bins
HOP_LENGTH = 256             # ~23 ms per frame
FRAME_SECONDS = HOP_LENGTH / SAMPLE_RATE
MIN_FREQ_BIN = 3             # skip DC / sub-bass rumble
MAX_FREQ_BIN = 511           # must fit in 9 bits
WHITEN = os.environ.get("MR_WHITEN", "0") == "1"  # per-bin median removal (hurts noise robustness)

# --- Peak picking (constellation map) ----------------------------------------
PEAK_FREQ_RADIUS = 12        # local-max neighbourhood (bins) above/below
PEAK_TIME_RADIUS = 6         # local-max neighbourhood (frames) before/after
PEAK_MIN_CONTRAST_DB = 6.0   # peak must stand above its local mean by this much
PEAK_FLOOR_DB = 60.0         # ignore anything this far below the clip maximum
PEAKS_PER_SECOND = 30        # density cap: keep only the strongest peaks

# --- Hashing (anchor -> target zone pairs) ------------------------------------
TARGET_DT_MIN = 1            # frames after the anchor where the zone starts
TARGET_DT_MAX = 63           # 6 bits  (~1.46 s)
TARGET_DF_MAX = 96           # max |f2 - f1| in bins (~1 kHz)
FAN_VALUE = 8                # pairs per anchor

# --- Matching ----------------------------------------------------------------
MAX_HASH_HITS = 200          # hashes matching more DB rows than this are noise
CANDIDATE_TRACKS = 50        # tracks rescored with offset alignment
OFFSET_TOLERANCE = 1         # +/- frames merged when counting aligned hashes
MIN_ALIGNED = 8              # absolute minimum aligned hashes for a match
MIN_RATIO = 2.0              # best score must beat runner-up by this factor
TOP_K = 5
DUPLICATE_MIN_CONFIDENCE = 0.5  # adding a song that matches an existing one this well is refused

SUPPORTED_EXTS = {".wav", ".mp3", ".flac", ".ogg", ".m4a"}
