"""Demo entry point for the W07 security evaluation report."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "run_security_scenarios.py"


if __name__ == "__main__":
    raise SystemExit(subprocess.call([sys.executable, str(SCRIPT)], cwd=ROOT))