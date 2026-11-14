#!/usr/bin/env python3
"""Superseded by make_film.py; kept so the old entry point still works.

    python3 start_generation.py stories/<slug> [make_film.py options]

is the same as

    python3 make_film.py stories/<slug> --only clips --only assemble [options]

i.e. validate the plan, render the clips and stitch them, without generating
any images.
"""
import subprocess
import sys
from pathlib import Path

if __name__ == "__main__":
    make_film = Path(__file__).resolve().parent / "make_film.py"
    sys.exit(subprocess.call([sys.executable, str(make_film), *sys.argv[1:],
                              "--only", "clips", "--only", "assemble"]))
