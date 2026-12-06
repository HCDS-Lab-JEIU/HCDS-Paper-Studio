from pathlib import Path
import sys

# Editable examples, agent guidance and tools sit beside the portable launcher.
# PyInstaller's internal library directory and the working directory can differ.
FROZEN = getattr(sys, "frozen", False)
ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parents[1]
