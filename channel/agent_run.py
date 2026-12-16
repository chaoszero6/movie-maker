"""Run a pipeline agent task (frame review, SEO pass) with dsh (a local model through the llm-manager) instead of Claude.

The task is a prompt file; the agent reads and writes files under the channel data folder (cwd) and the browser workspace. The transcript (dsh --json events)
is written to <out>.jsonl as it goes, so the progress watchdog in the scripts sees it grow. Claude runs stay in the scripts (`claude -p`)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from . import paths, poster, settings

PREAMBLE = paths.CODE / "jobs" / "youtube" / "dsh_agent.md"


def cfg(role: str) -> dict:
    d = settings.get(f"llm.{role}.dsh", {}) or {}
    return {"profile": str(d.get("profile") or "headless"), "model": str(d.get("model") or "current"), "effort": str(d.get("effort") or "high")}


def command(role: str) -> list[str]:
    c = cfg(role)
    base = poster.command(c["profile"], c["model"], c["effort"], browser=False)           # ... --patch <model overlay> -
    return base[:-1] + ["--json", "--permission-mode", "workspace-write", "--approval-policy", "never",
                        "--add-dir", str(paths.STORIES), "--add-dir", str(paths.DAILY), "--add-dir", str(paths.WORKSPACE), "-"]


def run(role: str, prompt_file: str, out_base: str, timeout: int = 1800) -> int:
    prompt = PREAMBLE.read_text(encoding="utf-8") + Path(prompt_file).read_text(encoding="utf-8")
    env = paths.env()
    key = settings.secret("dsh_api_key")
    c = poster.cfg()
    if key and poster.ENV_NAME.match(c["key_env"]):
        env[c["key_env"]] = key                                  # environment only
    out, err = Path(out_base + ".jsonl"), Path(out_base + ".err")
    with open(out, "w", encoding="utf-8") as fo, open(err, "w", encoding="utf-8") as fe:
        p = subprocess.Popen(command(role), stdin=subprocess.PIPE, stdout=fo, stderr=fe, env=env, cwd=str(paths.DATA), start_new_session=True, text=True)
        try:
            p.communicate(prompt, timeout=timeout)
        except subprocess.TimeoutExpired:
            import signal
            os.killpg(p.pid, signal.SIGTERM)
            fe.write("\n[dsh agent stopped: timeout]\n")
            return 124
    return p.returncode or 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 1800))
