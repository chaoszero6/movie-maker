"""One signed-in Chrome, several channels: whose accounts it works with now.

`hold()` is a lock that one channel keeps for a whole posting run or a whole account task, so another channel cannot switch the account in
the middle. A second channel waits. post_evening.sh takes the same lock file with flock and sets CHANNEL_BROWSER_HELD=1 for its children.
`claim()` records the channel that used the browser last: a saved "account ok" counts only while no other channel came after it.
"""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import time
from contextlib import contextmanager
from contextvars import ContextVar

from . import jobprog, paths, registry

HELD = "CHANNEL_BROWSER_HELD"
WAIT_S = 3 * 3600
CONTAINER = "claude-desktop"
CLEAN_STOP = "/usr/local/sbin/claude-desktop-clean-stop.sh"     # closes Chrome first, so the sign-ins are saved
_holding: ContextVar[bool] = ContextVar("channel_browser_held", default=False)        # this thread already has it


def lock_file():
    return paths.CHANNELS / "browser-account.lock"


def _owner_file():
    return paths.CHANNELS / "browser-owner.json"


def last_owner() -> str:
    try:
        return str(json.loads(_owner_file().read_text(encoding="utf-8")).get("channel", ""))
    except (OSError, ValueError, AttributeError):
        return ""


def claim() -> None:
    paths.CHANNELS.mkdir(parents=True, exist_ok=True)
    tmp = _owner_file().with_suffix(".tmp")
    tmp.write_text(json.dumps({"channel": registry.current()["id"], "at": time.strftime("%F %T")}), encoding="utf-8")
    os.replace(tmp, _owner_file())


def still_mine() -> bool:
    """Has no other channel used the browser since this one did?"""
    o = last_owner()
    return o == registry.current()["id"] if o else not registry.multi()


# ---- the container: on only while there is work -------------------------------------------------------------------------
def _docker(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=120)


def start_if_stopped(wait_s: float = 180, settle_s: float = 15) -> bool:
    """Start the browser container when it is stopped. True = this call started it, so the caller stops it afterwards.
    A container that is already running (the owner may be using it) or can't be asked about is left alone."""
    try:
        r = _docker("inspect", "-f", "{{.State.Running}}", CONTAINER)
        if r.returncode or r.stdout.strip() != "false" or _docker("start", CONTAINER).returncode:
            return False
        end = time.time() + wait_s
        while time.time() < end:                              # ready = network up and Chrome running
            if (not _docker("exec", CONTAINER, "getent", "hosts", "www.youtube.com").returncode
                    and not _docker("exec", CONTAINER, "pgrep", "-f", "^/opt/google/chrome/chrome").returncode):
                time.sleep(settle_s)
                break
            time.sleep(5)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def stop_container() -> None:
    try:
        subprocess.run([CLEAN_STOP], capture_output=True, timeout=180)
    except (OSError, subprocess.SubprocessError):
        pass


# ---- who holds a shared lock right now, for the dashboard --------------------------------------------------------------
LOCKS = {"browser": "browser-account.lock", "film": "film.lock"}


def note_holder(kind: str) -> None:
    """Call right after taking the `kind` lock. Separate from claim(): that one is about whose account is open."""
    paths.CHANNELS.mkdir(parents=True, exist_ok=True)
    tmp = paths.CHANNELS / f"{kind}-holder.tmp{os.getpid()}"
    tmp.write_text(json.dumps({"channel": registry.current()["id"], "at": time.strftime("%F %T")}), encoding="utf-8")
    os.replace(tmp, paths.CHANNELS / f"{kind}-holder.json")


def holder(kind: str) -> dict | None:
    """None when the lock is free, else {"channel": id or "" when unknown, "at"}."""
    try:
        with open(paths.CHANNELS / LOCKS[kind], "rb") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fh, fcntl.LOCK_UN)
                return None
            except BlockingIOError:
                pass
    except OSError:
        return None
    try:
        d = json.loads((paths.CHANNELS / f"{kind}-holder.json").read_text(encoding="utf-8"))
        return {"channel": str(d.get("channel", "")), "at": str(d.get("at", ""))}
    except (OSError, ValueError, AttributeError):
        return {"channel": "", "at": ""}


@contextmanager
def hold(wait_s: float = WAIT_S, poll_s: float = 5):
    if os.environ.get(HELD) == "1" or _holding.get():        # the posting run that started us, or our own caller, has the lock
        yield
        return
    paths.CHANNELS.mkdir(parents=True, exist_ok=True)
    with open(lock_file(), "a+") as fh:
        end, told = time.time() + wait_s, False
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() > end:
                    raise TimeoutError("the browser stayed busy with another channel") from None
                if not told:
                    jobprog.step("wait", "Wait for the browser", "running", "another channel or task is using the browser's accounts")
                    told = True
                time.sleep(poll_s)
        if told:
            jobprog.step("wait", "Wait for the browser", "done", "")
        note_holder("browser")
        tok = _holding.set(True)
        started = False
        try:
            started = start_if_stopped()
            yield
        finally:
            if started:
                stop_container()
            _holding.reset(tok)
            fcntl.flock(fh, fcntl.LOCK_UN)
