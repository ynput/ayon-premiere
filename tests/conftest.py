"""Run with ayon-core's client folder on PYTHONPATH:

    PYTHONPATH=<ayon-core>/client python -m pytest tests
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client"))
