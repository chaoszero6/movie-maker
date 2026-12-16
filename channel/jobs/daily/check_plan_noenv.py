#!/usr/bin/env python3
"""check_plan_noenv.py stories/<slug> : run the project's check_plan.py from an account that cannot read .env.

The `director` account has no access to .env (root-only, mode 600) and config.py reads it, so the plain check crashes.
This wrapper makes .env read as empty (the settings that matter for the check are the same as the defaults) and then
runs check_plan.py unchanged. The 04:00 job (root) runs the real check with .env before it renders.

Usage, from anywhere:  PLAN_MAX_FRAMES=243 python3 <repo>/channel/jobs/daily/check_plan_noenv.py stories/<slug>
(run it with data/channel as the current folder, so the relative story path resolves).
"""
import pathlib
import runpy
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2] / "legacy"   # channel/legacy: check_plan.py, config.py
_read = pathlib.Path.read_text


def read_text(self, *a, **k):
    return "" if self.name == ".env" else _read(self, *a, **k)


pathlib.Path.read_text = read_text
sys.path.insert(0, str(ROOT))
sys.argv = [str(ROOT / "check_plan.py")] + sys.argv[1:]
runpy.run_path(str(ROOT / "check_plan.py"), run_name="__main__")
