"""Point the app at a throwaway database + library folder before `src` is imported."""
import os
import sys
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="soundmatch-tests-"))
os.environ["MR_DB"] = str(_TMP / "test.sqlite")
os.environ["MR_LIBRARY"] = str(_TMP / "library")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
