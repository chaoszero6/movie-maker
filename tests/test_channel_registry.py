"""Several channels: the registry, the per-channel data folder, the settings a new channel starts from, and its two links."""
import json
import threading

import pytest

from channel import paths, registry, settings
from tests._chan import patch_paths


@pytest.fixture
def chan(tmp_path, monkeypatch):
    return patch_paths(monkeypatch, tmp_path / "data")


def test_without_other_channels_there_is_only_the_main_one(chan):
    assert [c["id"] for c in registry.channels()] == ["hahakidstamil"] and not registry.multi()
    assert paths.is_main() and registry.current()["main"]


def test_create_rename_archive_never_delete(chan):
    c = registry.create("Small Penguin Problems")
    assert c["id"] == "small-penguin-problems" and registry.multi()
    with pytest.raises(ValueError):
        registry.create("Small Penguin Problems")
    with pytest.raises(ValueError):
        registry.create("x", "Bad Id")
    registry.update(c["id"], name="Penguin")
    assert registry.channels()[1]["name"] == "Penguin"
    registry.update(c["id"], archived=True)
    assert not registry.multi() and registry.folder(c["id"]).is_dir() and len(registry.channels(archived=True)) == 2
    with pytest.raises(ValueError):
        registry.update("hahakidstamil", archived=True)
    with pytest.raises(KeyError):
        registry.folder("../etc")


def test_each_channel_reads_and_writes_only_its_own_files(chan):
    f = registry.folder(registry.create("Penguin")["id"])
    settings.save({"heal": {"max_attempts": 5}})
    with paths.use(f):
        assert not paths.is_main() and paths.STORIES == f / "stories" and paths.env()["CHANNEL_DATA"] == str(f)
        assert settings.get("heal.max_attempts") == 3
        settings.save({"heal": {"max_attempts": 2}})
    assert settings.get("heal.max_attempts") == 5 and paths.DATA == chan
    assert json.loads((f / "settings.json").read_text())["heal"]["max_attempts"] == 2


def test_the_choice_of_channel_does_not_leak_into_other_threads(chan):
    f, seen = registry.folder(registry.create("Penguin")["id"]), []
    with paths.use(f):
        t = threading.Thread(target=lambda: seen.append(paths.DATA)); t.start(); t.join()
    assert seen == [chan]


def test_a_new_channel_starts_neutral(chan):
    with paths.use(registry.folder(registry.create("Penguin")["id"])):
        s = settings.load()
        assert settings.validate(s) == []
        text = json.dumps({k: s[k] for k in ("accounts", "posting", "about", "moviemaker", "branding", "platforms", "schedule")}, ensure_ascii=False).lower()
        for word in ("haha", "tamil", "kid", "yonivex", "ucn0njnn"):
            assert word not in text.replace("made_for_kids", "")
        assert not any("஀" <= c <= "௿" for c in text)
        assert s["posting"]["made_for_kids"] is False and s["platforms"]["pinterest"] is False and s["schedule"]["post_days"] == []
        assert [settings.platform_state(p) for p in ("instagram", "youtube", "pinterest")] == ["unset", "unset", "off"]
    assert [settings.platform_state(p) for p in ("instagram", "youtube", "pinterest")] == ["on", "on", "on"]


def test_a_broken_settings_or_marker_file_never_turns_into_the_main_channel(chan):
    f = registry.folder(registry.create("Penguin")["id"])
    (f / "settings.json").write_text("{broken"); (f / "channel.json").write_text("{broken")
    with paths.use(f):
        assert not paths.is_main() and settings.get("accounts.instagram.handle") == "" and settings.platform_state("youtube") == "unset"
    (f / "channel.json").unlink()
    assert not paths.is_main(f)


def test_ai_models_keys_and_browser_are_shared_until_changed(chan):
    f = registry.folder(registry.create("Penguin")["id"])
    settings.save({"llm": {"healer": {"model": "claude-haiku-5-5"}}, "accounts": {"browser": {"device_id": "dev-1"}}})
    settings.set_secret("moviemaker_token", "abc")
    with paths.use(f):
        assert settings.get("llm.healer.model") == "claude-haiku-5-5" and settings.get("accounts.browser.device_id") == "dev-1"
        assert settings.secret("moviemaker_token") == "abc" and settings.secrets_masked() == {"moviemaker_token": "set"}
        settings.save({"llm": {"healer": {"model": "claude-opus-5-5"}}})
        assert settings.get("llm.healer.model") == "claude-opus-5-5"
    assert settings.get("llm.healer.model") == "claude-haiku-5-5"


def test_links_give_the_account_fields(chan):
    with paths.use(registry.folder(registry.create("Penguin")["id"])):
        settings.save({"accounts": {"instagram": {"link": "https://www.instagram.com/Small.Penguin/?hl=en"}, "youtube": {"link": "https://www.youtube.com/@SmallPenguin"}}})
        a = settings.get("accounts")
        assert a["instagram"]["handle"] == "small.penguin" and a["instagram"]["profile_url"] == "https://www.instagram.com/small.penguin/"
        assert a["youtube"]["handle"] == "@SmallPenguin" and a["youtube"]["channel_id"] == ""
        assert settings.platform_state("youtube") == "on"
        settings.save({"accounts": {"youtube": {"channel_id": "UC" + "a" * 22}}})                  # found by the account check
        settings.save({"accounts": {"youtube": {"link": "https://www.youtube.com/@SmallPenguin"}}})   # the same link again keeps it
        assert settings.get("accounts.youtube.channel_id") == "UC" + "a" * 22
        settings.save({"accounts": {"youtube": {"link": "https://www.youtube.com/channel/UC" + "b" * 22}}})
        assert settings.get("accounts.youtube.channel_id") == "UC" + "b" * 22 and settings.get("accounts.youtube.handle") == ""
        settings.save({"accounts": {"youtube": {"link": ""}}})
        assert settings.platform_state("youtube") == "unset"
        for bad in ({"instagram": {"link": "https://www.instagram.com/reel/abc"}}, {"youtube": {"link": "https://youtu.be/abc"}}, {"instagram": {"link": "https://evil.example/x"}}):
            with pytest.raises(ValueError):
                settings.save({"accounts": bad})
