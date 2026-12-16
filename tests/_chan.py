"""Test helper: point the channel package (and its child processes) at a temp folder."""
from pathlib import Path

from channel import paths


def patch_paths(monkeypatch, tmp: Path) -> Path:
    """`tmp` becomes the main channel's data folder; other channels go to <tmp>-channels."""
    tmp.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(paths, "MAIN_DATA", tmp)
    monkeypatch.setattr(paths, "CHANNELS", tmp.with_name(tmp.name + "-channels"))
    monkeypatch.setenv("CHANNEL_DATA", str(tmp))
    monkeypatch.setenv("CHANNELS_DIR", str(paths.CHANNELS))
    return tmp
