from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = BASE_DIR / "fingerprints.sqlite"

# Fingerprinting parameters
SAMPLE_RATE = 11025
N_FFT = 4096
HOP_LENGTH = 512
PEAK_NEIGHBORHOOD_SIZE = 20
AMP_MIN = 10
FAN_VALUE = 10
MIN_HASH_TIME_DELTA = 0
MAX_HASH_TIME_DELTA = 200

SUPPORTED_EXTS = {".wav", ".mp3", ".flac", ".ogg", ".m4a"}
