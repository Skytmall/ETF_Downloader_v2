import sys
from pathlib import Path

ROOT = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1])
CONFIG = ROOT / "config"
RAW = ROOT / ".cache_raw"
DIFF = ROOT / ".cache_diff"
DIAGNOSTICS = ROOT / "diagnostics"

def initialize():
    for folder in (CONFIG, RAW, DIFF, DIAGNOSTICS):
        folder.mkdir(parents=True, exist_ok=True)
