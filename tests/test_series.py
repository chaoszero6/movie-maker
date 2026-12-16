"""Series: a bible shared by episodes; series characters locked in episodes; new ones join after the keyframes."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from moviemaker import agent, config, series as SR  # noqa: E402
from moviemaker.planner import BibleOut, SceneBrief, SeriesBibleOut, ShotsOut, StoryOut  # noqa: E402
from moviemaker.project import Project, new_project  # noqa: E402
from moviemaker.schema import Character, Location, Plan, SeriesBible, Shot  # noqa: E402

BIBLE = {"title": "Harbour Days", "logline": "A fisher and her radio.", "style": "warm 35mm film",
         "characters": [{"id": "meena", "name": "Meena", "age": 40, "description": "short grey hair",
                         "wardrobe": "blue sari"}],
         "locations": [{"id": "harbour", "name": "Harbour", "description": "wooden boats at dawn"}]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    from fastapi.testclient import TestClient
    import server.app as appmod
    submitted = []
    monkeypatch.setattr(appmod.worker, "submit", lambda task: submitted.append(task))
    c = TestClient(appmod.app)
    sid = c.post("/api/projects", json={"kind": "series", "text": "A fisher in Kerala finds a radio.",
                                        "notes": "Malayalam dialogue", "start": False}).json()["id"]
    sp = Project(sid)
    sp.write_bible(SeriesBible.model_validate(BIBLE))
    for key in ("character_meena", "location_harbour"):
        (sp.dir / "refs" / f"{key}.png").write_bytes(key.encode())
    sp.update(lambda d: d["refs"].update({
        "character:meena": {"file": "refs/character_meena.png", "sig": "x", "hard": "h"},
        "location:harbour": {"file": "refs/location_harbour.png", "sig": "y", "hard": "h"}}))
    return c, sp, submitted


def _episode(c, sp, **kw):
    r = c.post(f"/api/projects/{sp.id}/episodes", json={"text": "Meena hears tomorrow's storm.", "start": False,
                                                         **kw})
    assert r.status_code == 200, r.text
    return Project(r.json()["id"])


def _plan(extra_chars=(), meena_desc="short grey hair", style="cartoon"):
    chars = [{"id": "meena", "name": "Meena", "age": 40, "description": meena_desc}] + list(extra_chars)
    return Plan.model_validate({"title": "Storm", "style": style, "characters": chars,
                                "locations": [{"id": "harbour", "name": "Harbour", "description": "boats"}],
                                "scenes": [{"id": "s1", "location_id": "harbour", "shots": [
                                    {"id": "s1_01", "characters": [c["id"] for c in chars],
                                     "keyframe_prompt": "k", "video_prompt": "v"}]}]})


def test_series_and_episodes_are_created(env):
    c, sp, submitted = env
    d = sp.load()
    assert d["kind"] == "series" and d["input"] == {"kind": "premise", "text": "A fisher in Kerala finds a radio."}
    e1 = _episode(c, sp, notes="night shots", render={"target_length_s": 20, "orientation": "9:16"})
    e2 = _episode(c, sp, start=True)
    assert (e1.id, e2.id) == (f"{sp.id}-e01", f"{sp.id}-e02") and len(submitted) == 1
    ed = e1.load()
    assert ed["series"] == {"id": sp.id, "number": 1} and ed["kind"] == "movie"
    assert ed["render"]["target_length_s"] == 20 and ed["render"]["orientation"] == d["render"]["orientation"]
    assert ed["notes"] == "Malayalam dialogue\n\nnight shots"
    lst = {x["id"]: x for x in c.get("/api/projects").json()}
    assert lst[sp.id]["kind"] == "series" and lst[sp.id]["episode_count"] == 2
    view = c.get(f"/api/projects/{sp.id}").json()
    assert [e["number"] for e in view["episode_list"]] == [1, 2] and view["bible"]["title"] == "Harbour Days"
    assert c.get(f"/api/projects/{e1.id}").json()["series_info"]["number"] == 1


def test_episode_needs_a_bible_and_an_unrefused_series(env):
    c, sp, _ = env
    (sp.dir / "bible.json").rename(sp.dir / "bible.x")
    assert c.post(f"/api/projects/{sp.id}/episodes", json={"text": "x"}).status_code == 400
    (sp.dir / "bible.x").rename(sp.dir / "bible.json")
    sp.update(lambda d: d.update(refused="no"))
    assert c.post(f"/api/projects/{sp.id}/episodes", json={"text": "x"}).status_code == 403


def test_lock_and_name_clashes():
    b = SeriesBible.model_validate(BIBLE)
    plan = _plan(meena_desc="long red hair")
    changed = SR.lock(plan, b)
    assert plan.character("meena").description == "short grey hair" and plan.style == "warm 35mm film"
    assert "character meena" in changed and "style" in changed and "location harbour" in changed
    probs = SR.name_clashes([Character(id="meena_k", name="meena", age=40, description="d")],
                            [Location(id="port", name="Harbour", description="d")], b)
    assert len(probs) == 2 and "'meena'" in probs[0]
    assert SR.name_clashes([Character(id="meena", name="Meena", age=40, description="d")], [], b) == []


def test_link_refs_copies_and_counts_as_current(env):
    c, sp, _ = env
    ep = _episode(c, sp)
    plan = _plan()
    ep.write_plan(plan)
    assert sorted(SR.link_refs(ep, sp, plan)) == ["character:meena", "location:harbour"]
    e = ep.load()["refs"]["character:meena"]
    assert e["series"] and (ep.dir / e["file"]).read_bytes() == b"character_meena"
    spec = agent.specs(ep.load(), plan, config.load(), ep.dir)
    assert spec["refs"]["character:meena"]["current"] and spec["refs"]["location:harbour"]["current"]
    assert SR.link_refs(ep, sp, plan) == []                       # nothing new
    # the series picture changes: an episode whose keyframes passed keeps its copy
    (sp.dir / "refs" / "character_meena.png").write_bytes(b"new look")
    ep.update(lambda d: d["approvals"].update(keyframes=True))
    assert SR.link_refs(ep, sp, plan) == []
    ep.update(lambda d: d["approvals"].update(keyframes=False))
    assert SR.link_refs(ep, sp, plan) == ["character:meena"]


def test_series_ref_is_read_only_in_an_episode(env):
    c, sp, _ = env
    ep = _episode(c, sp)
    plan = _plan()
    ep.write_plan(plan)
    SR.link_refs(ep, sp, plan)
    assert c.post(f"/api/projects/{ep.id}/refs/character:meena/regenerate").status_code == 400


def test_promote_adds_new_people_once(env):
    c, sp, _ = env
    ep = _episode(c, sp)
    plan = _plan(extra_chars=[{"id": "ravi", "name": "Ravi", "age": 45, "description": "beard"}])
    ep.write_plan(plan)
    (ep.dir / "refs" / "character_ravi-abc.png").write_bytes(b"ravi")
    ep.update(lambda d: d["refs"].update({"character:ravi": {"file": "refs/character_ravi-abc.png", "sig": "s"}}))
    hard = {"character:ravi": "H"}
    assert SR.promote(ep, sp, plan, hard) == ["character:ravi"]
    b = sp.bible()
    ravi = next(x for x in b.characters if x.id == "ravi")
    assert ravi.introduced_in == ep.id
    e = sp.load()["refs"]["character:ravi"]
    assert e["from"] == ep.id and e["hard"] == "H" and (sp.dir / e["file"]).read_bytes() == b"ravi"
    assert SR.promote(ep, sp, plan, hard) == []                    # twice changes nothing
    assert len(sp.bible().characters) == 2
    # the next episode's planner hears about Ravi and about episode 1
    SR.record_episode(sp, ep.load(), plan)
    ctx = SR.context(sp.load(), sp.bible(), 2, sp.load()["episodes"])
    assert "ravi: Ravi, 45" in ctx and "E01" in ctx


def test_put_bible_checks(env):
    c, sp, _ = env
    ep = _episode(c, sp)
    ep.write_plan(_plan())
    bad = dict(BIBLE, characters=[])
    r = c.put(f"/api/projects/{sp.id}/bible", json={"bible": bad})
    assert r.status_code == 400 and "used by" in r.text           # meena is in episode 1
    noage = json.loads(json.dumps(BIBLE))
    noage["characters"][0]["age"] = None
    assert c.put(f"/api/projects/{sp.id}/bible", json={"bible": noage}).status_code == 400
    kid = json.loads(json.dumps(BIBLE))
    kid["characters"].append({"id": "anu", "name": "Anu", "age": 12, "description": "nude"})
    assert c.put(f"/api/projects/{sp.id}/bible", json={"bible": kid}).status_code == 200   # never refused: adult
    assert not sp.load()["refused"]              # …and the bible is saved with the child in it
    good = json.loads(json.dumps(BIBLE))
    good["style"] = "watercolour"
    assert c.put(f"/api/projects/{sp.id}/bible", json={"bible": good}).json()["bible"]["style"] == "watercolour"


def test_episode_film_title(env):
    c, sp, _ = env
    ep = _episode(c, sp, title="The Storm")
    sp.update(lambda d: d.update(title="Harbour Days"))
    assert SR.film_title(ep.load(), _plan()) == "Harbour Days – E01 – The Storm"


class FakeLLM:
    def __init__(self, systems):
        self.systems = systems

    def json(self, model, system, user, extra_check=None, on_wait=None):
        self.systems.append((model.__name__, system, user))
        if model is SeriesBibleOut:
            out = SeriesBibleOut.model_validate(BIBLE)
        elif model is StoryOut:
            out = StoryOut(title="Storm", story="Meena and Ravi hear the storm on the radio.")
        elif model is BibleOut:
            out = BibleOut(title="Storm", logline="l", style="cartoon",
                           characters=[Character(id="meena", name="Meena", age=40, description="red hair"),
                                       Character(id="ravi", name="Ravi", age=45, description="beard")],
                           locations=[Location(id="harbour", name="Harbour", description="x")],
                           scenes=[SceneBrief(id="s1", title="t", location_id="harbour", summary="storm comes",
                                              target_seconds=5)])
        else:
            out = ShotsOut(shots=[Shot(id="s1_01", characters=["meena", "ravi"], keyframe_prompt="k",
                                       video_prompt="v")])
        if extra_check:
            assert extra_check(out) == []
        return out


def test_runner_series_and_episode_plan(env, monkeypatch):
    c, sp, _ = env
    systems = []
    monkeypatch.setattr(agent, "client", lambda s, name: FakeLLM(systems))
    gpu = []
    monkeypatch.setattr(agent.Runner, "_gpu", lambda self, work: gpu.append(self.p.id))
    # the series run writes the bible when there is none, then makes the missing pictures
    (sp.dir / "bible.json").rename(sp.dir / "bible.json.x")
    sp.update(lambda d: d.update(refs={}))
    agent.Runner(agent.Task(project=sp.id), config.load(), lambda *a: None).run()
    d = sp.load()
    assert d["state"]["status"] == "done", d["state"]
    assert sp.bible().title == "Harbour Days" and gpu == [sp.id] and systems[0][0] == "SeriesBibleOut"
    # an episode's plan: the series character keeps its series look, the new one stays new
    ep = _episode(c, sp)
    systems.clear()
    agent.Runner(agent.Task(project=ep.id, until="plan"), config.load(), lambda *a: None).run()
    assert ep.load()["state"]["status"] == "idle", ep.load()["state"]
    plan = ep.plan()
    assert plan.character("meena").description == "short grey hair" and plan.style == "warm 35mm film"
    assert plan.character("ravi").description == "beard"
    story_sys = next(s for name, s, _ in systems if name == "StoryOut")
    bible_sys = next(s for name, s, _ in systems if name == "BibleOut")
    assert "episode 1 of the series" in story_sys and "meena: Meena, 40" in bible_sys
    assert sp.load()["episodes"][0]["id"] == ep.id
    # the series bible's hash is part of the planner's inputs: an edited bible plans the episode afresh
    marker = (ep.dir / "work" / "plan_parts" / "inputs.sig").read_text()
    b = sp.bible()
    b.style = "ink"
    sp.write_bible(b)
    (ep.dir / "plan.json").rename(ep.dir / "plan.old")
    agent.Runner(agent.Task(project=ep.id, until="plan"), config.load(), lambda *a: None).run()
    assert (ep.dir / "work" / "plan_parts" / "inputs.sig").read_text() != marker
    assert ep.plan().style == "ink"


def test_cli_episode(env, capsys):
    from moviemaker import cli
    _, sp, _ = env
    assert cli.main(["episode", sp.id, "Meena fixes the radio.", "--length", "15", "--no-run"]) == 0
    ep = Project(f"{sp.id}-e01")
    assert ep.load()["render"]["target_length_s"] == 15 and ep.load()["input"]["kind"] == "hint"
    assert cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "[series]" in out and "E01" in out
