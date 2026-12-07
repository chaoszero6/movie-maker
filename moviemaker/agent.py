"""The agent: story or hint -> plan -> refs -> keyframes (+ review) -> clips -> '<Film Title>.mp4'.

Every output carries a signature of everything that made it (prompt, models, LoRAs, sizes, seeds, the
signatures of its inputs). A stage redoes exactly the outputs whose signature changed, so editing a shot, a
setting or a model redoes only what depends on it, and `impact()` can say what a change will redo before it
is applied. Pinned outputs (approved, uploaded by the user, or made by a one-off redo) are kept unless their
size changes. Old versions are never overwritten: every output file carries its signature in its name.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import queue
import random
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import guides as G
from . import assemble as asm
from . import config, rating, resources, series as SR, sound, workflows
from .comfy import Cancelled, Comfy, ComfyError
from .gpu import GPUBusy, Manager, session
from .keyframes import (GraphRefused, character_prompt, image_job, keyframe_prompt, keyframe_refs,
                        location_prompt)
from .llm import LLMAborted, LLMError, LLMRefused, client
from .planner import Guides, make_plan, needs_story, write_series_bible, write_story
from .project import Project, film_filename, file_hash, sig, unique_path
from .resources import ResourceLow

log = logging.getLogger("moviemaker.agent")
from .render import clip_job, clip_mode, next_shot, patch_job, poster, ref2va_prompt
from .reviewer import Op, classify, director, review_keyframe
from .schema import Plan, Shot, frames_for, plan_problems

Emit = Callable[[str, str, dict], None]   # (project id, kind, data)


class Stop(Exception):
    """Paused, cancelled or waiting at a checkpoint (not an error)."""

    def __init__(self, status: str, message: str = ""):
        super().__init__(message)
        self.status = status
        self.message = message


class Refused(Exception):
    def __init__(self, message: str, sticky: bool = False):
        super().__init__(message)
        self.sticky = sticky


def _h(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


# =========================================================================================== specs
def _seed(data: dict, target: str) -> tuple[int, str]:
    """(seed, the seed's part of the signature)."""
    off = int(data.get("seed_offsets", {}).get(target, 0))
    if data["render"].get("seed_mode") == "random":
        return random.randrange(2 ** 31), f"random:{off}"
    base = int(data["render"].get("base_seed", 1234))
    return (base + int(_h(target)[:8], 16) + off * 7919) % (2 ** 31), f"fixed:{base}:{off}"


def stage_models(data: dict, stage: str, shot: Shot | None = None, once: dict | None = None) -> dict:
    m = copy.deepcopy(data["models"][stage])
    ov = getattr(shot.overrides, f"{stage}_models", None) if shot is not None and hasattr(
        shot.overrides, f"{stage}_models") else None
    for src in (ov.model_dump() if ov else None, (once or {}).get(stage)):
        if src:
            if src.get("unet"):
                m["unet"] = src["unet"]
            if src.get("loras") is not None:
                m["loras"] = src["loras"]
    return m


def _image_extra_loras(data: dict) -> list[dict]:
    if data["render"].get("qwen_turbo"):
        t = data["models"].get("qwen_turbo_lora") or {}
        if t.get("name"):
            return [{"name": t["name"], "strength": float(t.get("strength", 1.0)), "enabled": True}]
    return []


def _triggers(loras: list[dict], library: dict) -> str:
    words = [library.get(l["name"], {}).get("triggers", "").strip() for l in loras if l.get("enabled", True)]
    return ", ".join(w for w in words if w)


def is_current(entry: dict | None, spec: dict, pdir: Path) -> bool:
    if not entry or not entry.get("file") or not (pdir / entry["file"]).is_file():
        return False
    if entry.get("series"):       # a series picture copied into an episode: the series decides its size
        return True
    if entry.get("pinned") or entry.get("user"):
        return entry.get("hard") == spec["hard"]
    return entry.get("sig") == spec["sig"]


def _dep_sig(entry: dict | None, spec: dict, pdir: Path, with_file: bool = False) -> str:
    """The signature downstream outputs depend on: the kept output's when it is current, else the new one's.

    with_file adds the kept file's name, so a picked candidate or a patched clip makes what follows stale. Only for
    stages whose dependants are made in a later stage (keyframe → clip, clip → film): references and keyframes
    are made in the same rounds, where a keyframe's signature must not change once its references exist."""
    if is_current(entry, spec, pdir):
        return f"{entry.get('sig')}|{entry.get('file')}" if with_file else entry.get("sig") or spec["sig"]
    return spec["sig"]


def _qwen(r: dict) -> tuple:
    return (int(r.get("qwen_steps", 30)), float(r.get("qwen_cfg", 4.0)), r.get("qwen_sampler", "euler"),
            r.get("qwen_scheduler", "simple"), int(r.get("qwen_ref_resolution", 1024)))


def ref_specs(data: dict, plan: Plan, settings: dict, pdir: Path, once: dict | None = None) -> dict:
    """The character sheets and location plates a plan (or a series bible) needs: key -> spec."""
    r = data["render"]
    lib = settings.get("lora_library", {})
    once = once or {}
    out = {}
    neg = r.get("qwen_negative", "")
    q = _qwen(r)
    extra = _image_extra_loras(data)
    for kind, items in (("character", plan.characters), ("location", plan.locations)):
        for it in items:
            key = f"{kind}:{it.id}"
            o = once.get(key, {})
            models = stage_models(data, kind, once=o.get("models"))
            prompt = character_prompt(plan, it) if kind == "character" else location_prompt(plan, it)
            prompt = "\n".join(x for x in (prompt, _triggers(models["loras"] + extra, lib)) if x)
            size = (1024, 1024) if kind == "character" else workflows.keyframe_size(r)
            seed, seed_sig = _seed(data, key)
            spec = {"key": key, "kind": kind, "id": it.id, "label": it.name, "prompt": prompt, "models": models,
                    "extra_loras": extra, "size": size, "seed": seed, "q": q, "negative": neg}
            spec["sig"] = sig("ref", prompt, models, extra, size, q, neg, seed_sig)
            spec["hard"] = sig(size)
            entry = data["refs"].get(key)
            spec["current"] = is_current(entry, spec, pdir)
            spec["dep"] = _dep_sig(entry, spec, pdir)
            out[key] = spec
    return out


def specs(data: dict, plan: Plan, settings: dict, pdir: Path, once: dict | None = None) -> dict:
    """Everything the film needs, with signatures and whether the stored output is current."""
    r = data["render"]
    lib = settings.get("lora_library", {})
    once = once or {}
    out = {"refs": ref_specs(data, plan, settings, pdir, once), "keyframes": {}, "clips": {}, "film": None}
    neg = r.get("qwen_negative", "")
    q = _qwen(r)
    extra = _image_extra_loras(data)

    # -- keyframes
    ksize = workflows.keyframe_size(r)
    for scene, shot in plan.shots():
        target = f"keyframe:{shot.id}"
        o = once.get(target, {})
        st = data["shots"].get(shot.id, {})
        models = stage_models(data, "keyframe", shot, o.get("models"))
        fix = st.get("fix") or {}
        text = fix["prompt"] if fix.get("for") == _h(shot.keyframe_prompt) else shot.keyframe_prompt
        refs = keyframe_refs(plan, scene, shot)
        prompt = keyframe_prompt(plan, scene, shot, text, _triggers(models["loras"] + extra, lib))
        seed, seed_sig = _seed(data, target)
        n = max(1, min(4, int(r.get("keyframe_candidates", 1))))
        spec = {"key": target, "shot": shot.id, "prompt": prompt, "text": text, "models": models,
                "extra_loras": extra, "size": ksize, "seed": seed, "q": q, "negative": neg, "refs": refs,
                "candidates": n}
        spec["sig"] = sig("kf", prompt, [out["refs"][k]["dep"] for k, _ in refs], models, extra, ksize, q, neg,
                          seed_sig, n)
        spec["hard"] = sig(ksize)
        entry = st.get("keyframe")
        spec["current"] = is_current(entry, spec, pdir)
        spec["dep"] = _dep_sig(entry, spec, pdir, with_file=True)
        out["keyframes"][shot.id] = spec

    # -- clips
    size1 = workflows.pass1_size(r)
    for scene, shot in plan.shots():
        target = f"clip:{shot.id}"
        o = once.get(target, {})
        mode = clip_mode(plan, scene, shot, r.get("clip_mode", "auto"))
        p1 = stage_models(data, "video_pass1", shot, o.get("models"))
        p2m = stage_models(data, "video_pass2", shot, o.get("models"))
        p2_on = shot.overrides.pass2_enabled if shot.overrides.pass2_enabled is not None else r.get("pass2_enabled")
        p2 = dict(p2m, enabled=bool(p2_on), scale=float(r.get("pass2_scale", 1.0)),
                  steps=int(r.get("pass2_steps", 4)),
                  denoise=float(shot.overrides.pass2_denoise if shot.overrides.pass2_denoise is not None
                                else r.get("pass2_denoise", 0.35)),
                  inherit_loras=bool(r.get("pass2_inherit_loras", True)))
        prompt = shot.video_prompt
        refs = []
        if mode == "ref2va":
            refs = [(k, lbl) for k, lbl in keyframe_refs(plan, scene, shot)][:9]
            prompt = ref2va_prompt([lbl for _, lbl in refs], prompt)
        loras = p1["loras"] + (p2m["loras"] if p2["enabled"] else [])
        prompt = "\n".join(x for x in (prompt, _triggers(loras, lib)) if x)
        first = shot.id if mode in ("i2va", "fl2va") else None
        nxt = next_shot(plan, shot) if mode == "fl2va" else None
        frames = frames_for(shot.duration_s)
        seed, seed_sig = _seed(data, target)
        seed2, _ = _seed(data, target + ":p2")
        if shot.overrides.seed is not None:
            seed, seed_sig = int(shot.overrides.seed), f"set:{shot.overrides.seed}"
        deps = [out["keyframes"][first]["dep"] if first else None,
                out["keyframes"][nxt.id]["dep"] if nxt else None,
                [out["refs"][k]["dep"] for k, _ in refs]]
        render_keys = ("sampler", "scheduler", "pass1_steps", "ref_image_size")
        spec = {"key": target, "shot": shot.id, "scene": scene.id, "mode": mode, "prompt": prompt, "p1": p1,
                "p2": p2, "size": size1, "frames": frames, "first": first, "last": nxt.id if nxt else None,
                "refs": refs, "seed": seed, "seed2": seed2,
                "final_size": workflows.final_size(r, p2["enabled"])}
        spec["sig"] = sig("clip", mode, prompt, frames, deps, p1, p2, size1, {k: r.get(k) for k in render_keys},
                          seed_sig)
        spec["hard"] = sig(size1, spec["final_size"], frames)
        entry = data["shots"].get(shot.id, {}).get("clip")
        spec["current"] = is_current(entry, spec, pdir)
        spec["dep"] = _dep_sig(entry, spec, pdir, with_file=True)
        out["clips"][shot.id] = spec

    # -- film
    out_keys = ("transition", "crossfade_s", "title_card", "title_card_s", "audio", "music_volume", "output_resize",
                "codec", "crf")
    music = r.get("music_file") or ""
    music_sig = file_hash(pdir / music) if music and (pdir / music).is_file() else ""
    parts = [[out["clips"][s.id]["dep"] for _, s in plan.shots()], {k: r.get(k) for k in out_keys},
             data.get("title") or plan.title, music_sig, workflows.output_size(r)]
    sound_sig = sound.film_sig(data, plan, settings, pdir)
    if sound_sig:                 # the default sound adds nothing, so films made before the sound layers stay current
        parts.append(sound_sig)
    film = {"sig": sig("film", *parts)}
    entry = data.get("film") or {}
    film["current"] = bool(entry.get("sig") == film["sig"] and entry.get("file")
                           and (pdir / entry["file"]).is_file())
    out["film"] = film
    return out


def impact(data: dict, plan: Plan | None, settings: dict, pdir: Path) -> dict:
    """What a run would redo now: counts and ids per stage. For a series, `plan` is its bible as a plan, and only
    the reference pictures count."""
    if data.get("kind") == "series":
        if plan is None:
            return {"plan": True, "refs": [], "keyframes": [], "clips": [], "sound": [], "film": False}
        return {"plan": False, "refs": [k for k, s in ref_specs(data, plan, settings, pdir).items() if not s["current"]],
                "keyframes": [], "clips": [], "sound": [], "film": False}
    if plan is None:
        return {"plan": True, "refs": [], "keyframes": [], "clips": [], "sound": [], "film": True}
    sp = specs(data, plan, settings, pdir)
    return {"plan": False,
            "refs": [k for k, s in sp["refs"].items() if not s["current"]],
            "keyframes": [k for k, s in sp["keyframes"].items() if not s["current"]],
            "clips": [k for k, s in sp["clips"].items() if not s["current"]],
            "sound": [k for k, s in sound.asset_specs(data, plan, settings, pdir).items() if not s["current"]],
            "film": not sp["film"]["current"]}


# =========================================================================================== restart
RESTART_STAGES = ("story", "plan", "refs", "keyframes", "clips")


def _kept_upload(entry: dict | None, keep_uploads: bool) -> bool:
    return bool(keep_uploads and entry and entry.get("user"))


def restart_scope(data: dict, stage: str, keep_uploads: bool = True) -> dict:
    """What restart_from(stage) would make again, from what exists now."""
    if stage not in RESTART_STAGES:
        raise ValueError(f"restart from one of: {', '.join(RESTART_STAGES)}")
    i = RESTART_STAGES.index(stage)
    shots = data.get("shots") or {}
    early = i <= 1                       # a new story or plan: nothing made from the old plan is kept
    return {
        "story": i == 0,
        "plan": i <= 1,
        "refs": [k for k, e in (data.get("refs") or {}).items() if early or (i <= 2 and not _kept_upload(e, keep_uploads))],
        "keyframes": [sid for sid, st in shots.items() if st.get("keyframe") and
                      (early or (i <= 3 and not _kept_upload(st["keyframe"], keep_uploads)))],
        "clips": [sid for sid, st in shots.items() if st.get("clip")],
    }


def restart_from(project: Project, stage: str, *, new_seeds: bool = True, keep_uploads: bool = True) -> dict:
    """Make the film again from `stage` on: story, plan, refs (character sheets and location plates), keyframes
    or clips. That stage and every later one start fresh; earlier ones are kept.

    Nothing is deleted. The old story and plan are renamed to *.old; images and clips stay in their folders and
    are only forgotten by the project. With new_seeds, every forgotten image and clip gets a new seed, so the
    same prompt does not give the same picture back. With keep_uploads, images the user uploaded are kept
    (except from story or plan, where they belonged to the old plan). Sound layers and the film are made again
    only where they depend on what changed; an earlier film is never overwritten.

    The caller must make sure no run of this project is in progress."""
    data = project.load()
    scope = restart_scope(data, stage, keep_uploads)
    i = RESTART_STAGES.index(stage)
    t = int(time.time())
    moved = []
    if i == 0 and (project.dir / "story.txt").is_file():
        dst = unique_path(project.dir, f"story.{t}", ".txt.old")
        (project.dir / "story.txt").rename(dst)
        moved.append(dst.name)               # a hint is expanded again; a written story is copied back from the input
    if i <= 1:
        if (project.dir / "bible.json").is_file():      # a series: its bible is written again from the premise
            dst = unique_path(project.dir, f"bible.{t}", ".json.old")
            (project.dir / "bible.json").rename(dst)
            moved.append(dst.name)
        if (project.dir / "plan.json").is_file():
            dst = unique_path(project.dir, f"plan.{t}", ".json.old")
            (project.dir / "plan.json").rename(dst)
            moved.append(dst.name)
        parts = project.dir / "work" / "plan_parts"
        if parts.is_dir():                       # the planner reuses finished scenes: set them aside too
            dst = unique_path(project.dir / "work", f"plan_parts.{t}", ".old")
            parts.rename(dst)
            moved.append(f"work/{dst.name}")

    def fn(d):
        offs = d.setdefault("seed_offsets", {})

        def bump(target: str) -> None:
            if new_seeds:
                offs[target] = int(offs.get(target, 0)) + 1
        for key in scope["refs"]:
            d["refs"].pop(key, None)
            bump(key)
        for sid in scope["keyframes"]:
            st = d["shots"].get(sid) or {}
            st.pop("keyframe", None)
            st.pop("review_tries", None)
            st.pop("fix", None)
            bump(f"keyframe:{sid}")
        for sid in scope["clips"]:
            (d["shots"].get(sid) or {}).pop("clip", None)
            bump(f"clip:{sid}")
            bump(f"clip:{sid}:p2")
        if i <= 1:
            d["refs"], d["shots"] = {}, {}
            d["approvals"]["plan"] = False
        if i <= 3:
            d["approvals"]["keyframes"] = False
            if isinstance(d.get("series"), dict):
                d["series"].pop("refs_locked", None)
        d["state"].update(stage="intake" if i <= 1 else ("keyframes" if i <= 3 else "clips"), status="idle",
                          message=f"restarting from the {stage}", error="", progress=None)
    project.update(fn)
    parts = [f"{len(scope['refs'])} reference images", f"{len(scope['keyframes'])} keyframes",
             f"{len(scope['clips'])} clips"]
    project.log(f"restart from the {stage}: forgot {', '.join(parts)}"
                + (f"; set aside {', '.join(moved)}" if moved else "")
                + ("" if new_seeds else " (same seeds)"))
    return dict(scope, moved=moved)


# =========================================================================================== plan edits
def apply_ops(plan: Plan, ops: list[Op]) -> Plan:
    p = Plan.model_validate(plan.model_dump(mode="json"))
    for op in ops:
        if op.op == "update_shot":
            _, sh = p.shot(op.shot_id)
            allowed = {"duration_s", "characters", "location_id", "keyframe_prompt", "video_prompt",
                       "continuous_with_next"}
            data = sh.model_dump(mode="json") | {k: v for k, v in op.fields.items() if k in allowed}
            new = Shot.model_validate(data)
            for sc in p.scenes:
                sc.shots = [new if s.id == sh.id else s for s in sc.shots]
        elif op.op == "add_shot":
            sc = next(s for s in p.scenes if s.id == op.scene_id)
            new = Shot.model_validate(op.shot or {})
            idx = len(sc.shots) if not op.after_shot_id else [s.id for s in sc.shots].index(op.after_shot_id) + 1
            sc.shots.insert(idx, new)
        elif op.op == "delete_shot":
            for sc in p.scenes:
                sc.shots = [s for s in sc.shots if s.id != op.shot_id]
        elif op.op == "move_shot":
            _, sh = p.shot(op.shot_id)
            for sc in p.scenes:
                sc.shots = [s for s in sc.shots if s.id != sh.id]
            sc = next(s for s in p.scenes if s.id == op.scene_id)
            idx = len(sc.shots) if not op.after_shot_id else [s.id for s in sc.shots].index(op.after_shot_id) + 1
            sc.shots.insert(idx, sh)
        elif op.op == "update_scene":
            sc = next(s for s in p.scenes if s.id == op.scene_id)
            for k in ("title", "location_id", "time_of_day", "summary"):
                if k in op.fields:
                    setattr(sc, k, op.fields[k])
        elif op.op == "update_character":
            c = p.character(op.character_id)
            for k in ("name", "description", "wardrobe", "voice"):     # never the age
                if k in op.fields:
                    setattr(c, k, op.fields[k])
        elif op.op == "update_location":
            loc = p.location(op.location_id)
            for k in ("name", "description"):
                if k in op.fields:
                    setattr(loc, k, op.fields[k])
        elif op.op == "update_plan":
            for k in ("title", "logline", "style"):
                if k in op.fields:
                    setattr(p, k, op.fields[k])
    return p


# =========================================================================================== runner
@dataclass
class Task:
    project: str
    until: Optional[str] = None            # None | "plan" | "keyframes"
    once: dict = field(default_factory=dict)  # one-off model overrides: {target: {"models": {stage: {...}}}}
    pin: list = field(default_factory=list)   # targets to pin after this run (one-off redos)


class Runner:
    def __init__(self, task: Task, settings: dict, emit: Emit):
        self.task = task
        self.p = Project(task.project)
        self.settings = settings
        self.emit_raw = emit
        self.cancel = threading.Event()
        self.pause = threading.Event()
        self.comfy: Comfy | None = None
        self.job: dict = {}

    # ---------------------------------------------------------------------------------------- plumbing
    def emit(self, kind: str, data: dict) -> None:
        self.emit_raw(self.p.id, kind, data)

    def log(self, msg: str, level: str = "info") -> None:
        ev = self.p.log(msg, level)
        self.emit("log", ev)

    def state(self, **kw) -> dict:
        def fn(d):
            d["state"].update(kw)
        data = self.p.update(fn)
        self.emit("state", {"state": data["state"]})
        return data

    def data(self) -> dict:
        return self.p.load()

    def check_stop(self) -> None:
        if self.cancel.is_set():
            raise Stop("cancelled", "cancelled")
        if self.pause.is_set():
            raise Stop("paused", "paused")

    def llm(self, role: str):
        d = self.data()
        name = d["llm"].get(role) or self.settings["llm"].get(role)
        if not name:
            raise LLMError(f"no {role} LLM profile chosen")
        return client(self.settings, name)

    # -------------------------------------------------------------------------------------------- run
    def run(self) -> None:
        d = self.data()
        if d.get("refused"):
            self.state(status="refused", message=d["refused"])
            return
        self.state(status="running", error="", message="")
        try:
            self._run()
        except Stop as s:
            self.state(status=s.status, message=s.message, progress=None)
            self.log(f"stopped: {s.message or s.status}")
        except Refused as r:
            sticky, why = r.sticky, str(r)

            def fn(d):
                if sticky:
                    d["refused"] = why
            self.p.update(fn)
            self.state(status="refused", message=str(r), progress=None)
            self.log(f"refused: {r}", "error")
        except Cancelled:
            self.state(status="cancelled", message="cancelled", progress=None)
            self.log("cancelled")
        except ResourceLow as e:
            self.state(status="paused", message=str(e), progress=None)
            self.log(str(e), "error")
        except LLMAborted as e:          # rejected on the llm-manager page: stop here, Resume tries again
            self.state(status="cancelled", message=f"{e}. Press Resume to try again.", progress=None)
            self.log(str(e), "error")
        except (LLMError, ComfyError, GPUBusy, GraphRefused, RuntimeError, ValueError) as e:
            self.state(status="error", error=str(e), progress=None)
            self.log(str(e), "error")
        except Exception as e:  # noqa: BLE001 - an unexpected bug: keep the traceback in the log
            self.state(status="error", error=f"{type(e).__name__}: {e}", progress=None)
            self.log(traceback.format_exc(), "error")
        finally:
            self.emit("job", {"job": None})

    def _series(self):
        """(series project, its bible) for an episode, else (None, None)."""
        sp = SR.series_of(self.data())
        if sp is None:
            return None, None
        return sp, sp.bible()

    def _run(self) -> None:
        if self.data().get("kind") == "series":
            return self._run_series()
        if SR.series_id(self.data()) and self._series()[1] is None:
            raise RuntimeError("this episode's series is missing or has no bible yet")
        # 1. intake
        d = self.data()
        story = self.p.story()
        if not story.strip():
            self.state(stage="intake", message="writing the story")
            text = d["input"]["text"]
            if needs_story(d["input"]["kind"], text, int(d["agent"].get("hint_words", 120))):
                allow = self._guides_allowed_before_cast(text)
                film = G.project_conf(d)["film"]
                extra = G.block(film, "story", allow)
                if allow and any((G.get(i) or {}).get("rating") == "adult" for i in film):
                    extra += G.ADULT_RULE
                extra += self._series_context(SR.STORY_RULE)
                out = write_story(self.llm("planner"), text, d.get("notes", ""), d["render"], self.log, extra=extra)
                story = out.story
                if not d.get("title"):
                    self.p.update(lambda x: x.update(title=out.title))
            else:
                story = text
            self.p.write_story(story)
            self.log("story ready")
        self.check_stop()

        # 2. plan
        plan = self.p.plan()
        if plan is None:
            self.state(stage="plan", message="planning")
            plan = self._make_plan(story)
            sp, bible = self._series()
            if bible is not None:
                changed = SR.lock(plan, bible)
                if changed:
                    self.log("kept the series version of: " + ", ".join(changed))
            self.p.write_plan(plan)
            self.log(f"plan ready: {len(plan.characters)} characters, {len(plan.locations)} locations, "
                     f"{len(plan.shots())} shots")
            self.emit("plan", {})
        if not self.data().get("title"):
            self.p.update(lambda x: x.update(title=plan.title))
        sp, bible = self._series()
        if sp is not None:
            SR.record_episode(sp, self.data(), plan)
        self._rate(plan, story)
        if self.task.until == "plan":
            raise Stop("idle", "plan ready")
        d = self.data()
        if d["run_mode"] == "pause_after_plan_and_keyframes" and not d["approvals"]["plan"]:
            raise Stop("waiting_approval", "approve the plan to continue")

        # 3/4. refs + keyframes, then review (rounds)
        self._content_gate(plan, story)
        if sp is not None and not (self.data().get("series") or {}).get("refs_locked"):
            linked = SR.link_refs(self.p, sp, plan)
            if linked:
                self.log(f"using the series pictures of {', '.join(linked)}")
        self._images(plan, story)
        if self.task.until == "keyframes":
            raise Stop("idle", "keyframes ready")
        d = self.data()
        if d["run_mode"] in ("pause_after_keyframes", "pause_after_plan_and_keyframes") and \
                not d["approvals"]["keyframes"]:
            raise Stop("waiting_approval", "approve the keyframes to start the video render")
        if sp is not None:
            self._promote(sp, plan)

        # 5. clips, then the review fixes that patch or trim frames inside clips
        self._content_gate(plan, story)
        self._clips(plan)
        self._fixes(plan)
        self._sound(plan)
        # 6. film
        self._film(plan)
        self._sound_fixes_done()
        self.state(stage="film", status="done", message="film ready", progress=None)

    # ------------------------------------------------------------------------------------------- series
    def _series_context(self, rule: str) -> str:
        sp, bible = self._series()
        if bible is None:
            return ""
        sd = sp.load()
        return SR.context(sd, bible, int(self.data()["series"]["number"]), sd.get("episodes", [])) + rule

    def _promote(self, sp: Project, plan: Plan) -> None:
        """The keyframes passed: the episode's new characters and places join the series, and this episode stops
        following later changes to the series pictures."""
        sd = sp.load()
        bible = sp.bible()
        hard = {k: s["hard"] for k, s in ref_specs(sd, plan, self.settings, sp.dir).items()} if bible else {}
        done = SR.promote(self.p, sp, plan, hard)
        if done:
            self.log(f"joined the series: {', '.join(done)}")
            self.emit_raw(sp.id, "project", {})
        self.p.update(lambda d: d["series"].update(refs_locked=True))

    def _run_series(self) -> None:
        """A series: premise -> bible (style, cast, places) -> their reference pictures. Episodes do the rest."""
        d = self.data()
        bible = self.p.bible()
        premise = d["input"]["text"]
        reason = rating.refusal(None, premise, d.get("notes", ""))
        if reason:
            raise Refused(reason, sticky=True)
        if bible is None:
            self.state(stage="plan", message="writing the series bible")
            bible = write_series_bible(self.llm("planner"), premise, d.get("title", ""), d.get("notes", ""),
                                       d["render"], self.log)
            self.p.write_bible(bible)
            self.log(f"series bible ready: {len(bible.characters)} characters, {len(bible.locations)} locations")
            self.emit("plan", {})
        if not self.data().get("title"):
            self.p.update(lambda x: x.update(title=bible.title))
        plan = bible.as_plan()
        self._content_gate(plan, premise)
        self.check_stop()
        refs = [s for s in ref_specs(self.data(), plan, self.settings, self.p.dir, self.task.once).values()
                if not s["current"]]
        if refs:
            self.state(stage="refs", message=f"{len(refs)} reference images to make")
            self._gpu(lambda: self._make_images(plan, refs, []))
        self.state(stage="refs", status="done", message="cast ready — add an episode", progress=None)

    # ------------------------------------------------------------------------------------------- plan
    def _make_plan(self, story: str) -> Plan:
        d = self.data()
        parts = self.p.dir / "work" / "plan_parts"
        parts.mkdir(parents=True, exist_ok=True)
        sp, series_bible = self._series()
        sig_now = _h(story + d.get("notes", "") + json.dumps(d["render"], sort_keys=True) +
                     config.prompt_text("planner") + config.prompt_text("shot_prompt_guide") + G.signature(d) +
                     json.dumps(G.project_conf(d), sort_keys=True) + SR.bible_sig(series_bible))
        marker = parts / "inputs.sig"
        if not marker.is_file() or marker.read_text() != sig_now:
            for f in parts.glob("*.json"):
                f.rename(f.with_suffix(".old"))
            marker.write_text(sig_now)
        bible = json.loads((parts / "bible.json").read_text()) if (parts / "bible.json").is_file() else None
        done = {f.stem[6:]: json.loads(f.read_text())["shots"] for f in parts.glob("scene_*.json")}

        def save_part(name: str, obj: dict) -> None:
            (parts / f"{name}.json").write_text(json.dumps(obj, ensure_ascii=False, indent=1))
            self.check_stop()

        # stop early when the story itself is refused, before the planner works on it
        reason = rating.refusal(None, story, d.get("notes", ""))
        if reason:
            raise Refused(reason, sticky=True)
        conf = G.project_conf(d)
        gd = Guides(film=conf["film"], pool=G.pool(d), allow_adult=self._guides_allowed_before_cast(story),
                    vet=lambda sketch: self._vet_cast(sketch, story))
        more = (lambda b: SR.name_clashes(b.characters, b.locations, series_bible)) if series_bible else None
        return make_plan(self.llm("planner"), story, d.get("title", ""), d.get("notes", ""), d["render"],
                         self.log, existing_bible=bible, done_scenes=done, save_part=save_part, guides=gd,
                         series_extra=self._series_context(SR.PLAN_RULE), more_check=more,
                         series_bible=series_bible)

    # ------------------------------------------------------------------------------------------ guides
    def _guides_allowed_before_cast(self, text: str) -> bool:
        """Adult guides may be read only when nothing so far points to a minor. With an adult film guide and a
        minor in the material, the film is refused: the adult guide is never sent."""
        d = self.data()
        if not G.any_adult(d, include_pool=True):
            return False
        if rating.has_minor(None, text, d.get("notes", "")):
            if G.any_adult(d):
                raise Refused("this film uses an adult guide, and the story or notes mention a minor", sticky=True)
            self.log("adult scene guides left out: the story or notes mention a minor")
            return False
        return True

    def _vet_cast(self, sketch: Plan, story: str) -> bool:
        """Given the cast: True when adult guides may be used (every character 18+ with a stated age)."""
        d = self.data()
        if not G.any_adult(d, sketch, include_pool=True):
            return False
        value, reasons = rating.rate(sketch, story, d.get("notes", ""))
        if value == "adult":
            return True
        if G.any_adult(d):           # a film-wide adult guide with a cast that is not all adults
            minor = rating.has_minor(sketch, story, d.get("notes", ""))
            raise Refused("this film uses an adult guide, but not every character is an adult with a stated age"
                          + (f" ({'; '.join(reasons[:3])})" if reasons else ""), sticky=minor)
        return False

    def _rate(self, plan: Plan, story: str) -> str:
        d = self.data()
        reason = rating.refusal(plan, story, d.get("notes", ""))
        if reason:
            raise Refused(reason, sticky=True)
        value, reasons = rating.rate(plan, story, d.get("notes", ""))
        if value != "adult" and G.any_adult(d, plan):
            raise Refused("an adult guide is attached to this film, but not every character is an adult with a "
                          "stated age; remove the guide or fix the cast", sticky=rating.has_minor(plan, story,
                                                                                               d.get("notes", "")))
        if value != d.get("rating") or reasons != d.get("rating_reasons"):
            self.p.update(lambda x: x.update(rating=value, rating_reasons=reasons))
            self.log(f"rating: {value}" + (f" ({'; '.join(reasons[:3])})" if reasons else ""))
        return value

    def _content_gate(self, plan: Plan, story: str) -> None:
        """All-ages projects: strong words block; every text not yet checked goes through the classifier."""
        if self._rate(plan, story) == "adult":
            return
        d = self.data()
        minor = rating.has_minor(plan, story, d.get("notes", ""))
        texts = [("story", story), ("directing notes", d.get("notes", ""))] + plan.all_text()
        texts += [(f"shot {sid} revised keyframe prompt", st["fix"]["prompt"])
                  for sid, st in d["shots"].items() if st.get("fix")]
        strong = rating.content_problems(texts)
        if strong:
            raise Refused("this film is rated all-ages and the text has sexual content: " + "; ".join(strong[:4]),
                          sticky=minor)
        ok = set(d.get("content_ok", []))
        todo = [(w, t) for w, t in texts if t and t.strip() and _h(t) not in ok]
        if not todo:
            return
        self.state(message=f"checking {len(todo)} texts for an all-ages audience")
        llm = self.llm("planner")
        flagged = []
        for i in range(0, len(todo), 40):
            batch = todo[i:i + 40]
            verdict = classify(llm, [t for _, t in batch], self.log)
            for f in verdict.flagged:
                if 0 <= f.index < len(batch):
                    flagged.append(f"{batch[f.index][0]}: {f.reason}")
            bad = {f.index for f in verdict.flagged}
            ok |= {_h(t) for j, (_, t) in enumerate(batch) if j not in bad}
        self.p.update(lambda x: x.update(content_ok=sorted(ok)))
        if flagged:
            raise Refused("this film is rated all-ages and the content check flagged: " + "; ".join(flagged[:4]) +
                          ". Edit the flagged text to continue.", sticky=minor)

    # ----------------------------------------------------------------------------------------- images
    def _check_graph(self, graph: dict) -> list[str]:
        probs = workflows.missing_models(graph, self.comfy.object_info())
        lib = rating.seed_library(copy.deepcopy(self.settings.get("lora_library", {})))
        bad = rating.check_graph_loras(graph, self.data().get("rating") or "all_ages", lib)
        probs += [f"LoRA {n} is rated mature; this film is all-ages" for n in bad]
        return probs

    def _on_comfy(self, kind: str, data: dict) -> None:
        if kind == "preview":
            self.emit("preview", dict(data, job=self.job))
        elif kind == "progress":
            self.job["step"], self.job["total"] = data.get("value"), data.get("max")
            if data.get("pass_label"):
                self.job["pass"] = data["pass_label"]
            self.emit("progress", {"job": self.job})

    def _set_job(self, **job) -> None:
        resources.require(self.settings)   # every ComfyUI job starts only when there is disk and RAM to spare
        self.job = dict(job, started=time.time())
        self.emit("job", {"job": self.job})

    def _gpu(self, work: Callable[[], None]) -> None:
        c = self.settings["connections"]
        before = self.data()["state"].get("message", "")
        resources.require(self.settings)
        self.state(message="waiting for the GPU")
        with session(c["gpu_lock_file"], Manager(c["llm_manager_url"]), self.log):
            self.comfy = Comfy(c["comfy_url"])
            self.comfy.guard = resources.Guard(self.settings)
            self.state(message=before or "rendering")
            work()

    def _images(self, plan: Plan, story: str) -> None:
        max_redo = int(self.data()["agent"].get("max_redo", 2))
        for round_ in range(max_redo + 2):
            d = self.data()
            sp = specs(d, plan, self.settings, self.p.dir, self.task.once)
            refs = [s for s in sp["refs"].values() if not s["current"]]
            kfs = [s for s in sp["keyframes"].values() if not s["current"]]
            if refs or kfs:
                self.state(stage="keyframes" if not refs else "refs",
                           message=f"{len(refs)} reference images, {len(kfs)} keyframes to make")
                self._gpu(lambda: self._make_images(plan, refs, kfs))
            if not self._review(plan, round_ < max_redo):
                break

    def _make_images(self, plan: Plan, refs: list[dict], kfs: list[dict]) -> None:
        total = len(refs) + len(kfs)
        done = 0
        sub = f"moviemaker/{self.p.id}"
        for s in refs:
            self.check_stop()
            self.state(stage="refs", progress={"done": done, "total": total})
            self._set_job(kind="ref", target=s["key"], label=f"{s['kind']} sheet: {s['label']}")
            out = self.p.dir / "refs" / f"{s['key'].replace(':', '_')}-{s['sig'][:8]}.png"
            image_job(self.comfy, models=s["models"], prompt=s["prompt"], negative=s["negative"], refs=[],
                      size=s["size"], steps=s["q"][0], cfg=s["q"][1], sampler=s["q"][2], scheduler=s["q"][3],
                      seed=s["seed"], ref_resolution=s["q"][4], extra_loras=s["extra_loras"], out=out,
                      label=self.job["label"], on_event=self._on_comfy, check_graph=self._check_graph, subfolder=sub)
            pinned = s["key"] in self.task.pin

            def fn(d, s=s, out=out, pinned=pinned):
                d["refs"][s["key"]] = {"file": self.p.rel(out), "sig": s["sig"], "hard": s["hard"],
                                       "pinned": pinned, "user": False, "t": time.time()}
            self.p.update(fn)
            self.emit("asset", {"target": s["key"], "file": self.p.rel(out)})
            self.log(f"made {self.job['label']}")
            done += 1
        # keyframes need the refs' files: read them fresh
        for s in kfs:
            self.check_stop()
            self.state(stage="keyframes", progress={"done": done, "total": total})
            d = self.data()
            ref_files = [self.p.dir / d["refs"][k]["file"] for k, _ in s["refs"] if k in d["refs"]]
            files = []
            for c in range(s["candidates"]):
                self._set_job(kind="keyframe", target=s["key"],
                              label=f"keyframe {s['shot']}" + (f" ({c + 1}/{s['candidates']})"
                                                               if s["candidates"] > 1 else ""))
                out = self.p.dir / "keyframes" / f"{s['shot']}-{s['sig'][:8]}" \
                                                 f"{'' if c == 0 else f'-c{c + 1}'}.png"
                image_job(self.comfy, models=s["models"], prompt=s["prompt"], negative=s["negative"],
                          refs=ref_files, size=s["size"], steps=s["q"][0], cfg=s["q"][1], sampler=s["q"][2],
                          scheduler=s["q"][3], seed=s["seed"] + c, ref_resolution=s["q"][4],
                          extra_loras=s["extra_loras"], out=out, label=self.job["label"], on_event=self._on_comfy,
                          check_graph=self._check_graph, subfolder=sub)
                files.append(self.p.rel(out))
            pinned = s["key"] in self.task.pin

            def fn(d, s=s, files=files, pinned=pinned):
                st = d["shots"].setdefault(s["shot"], {})
                st["keyframe"] = {"file": files[0], "candidates": files, "sig": s["sig"], "hard": s["hard"],
                                  "pinned": pinned, "user": False, "review": None, "prompt": s["prompt"],
                                  "t": time.time()}
            self.p.update(fn)
            self.emit("asset", {"target": s["key"], "file": files[0]})
            self.log(f"made keyframe {s['shot']}")
            done += 1
        self.state(progress=None)

    def _review(self, plan: Plan, may_redo: bool) -> bool:
        """Review new keyframes. True when a keyframe was sent back to be made again."""
        d = self.data()
        if not d["agent"].get("review_keyframes"):
            return False
        name = d["llm"].get("reviewer")
        prof = self.settings["llm"]["profiles"].get(name or "")
        if not prof or not prof.get("vision"):
            return False
        llm = client(self.settings, name)
        redo = False
        for scene, shot in plan.shots():
            d = self.data()
            st = d["shots"].get(shot.id, {})
            kf = st.get("keyframe")
            if not kf or kf.get("review") or kf.get("user") or kf.get("pinned"):
                continue
            self.check_stop()
            self.state(stage="review", message=f"reviewing keyframe {shot.id}")
            ref_files = [(lbl, self.p.dir / d["refs"][k]["file"]) for k, lbl in keyframe_refs(plan, scene, shot)
                         if k in d["refs"]]
            best = None
            for i, f in enumerate(kf.get("candidates") or [kf["file"]]):
                try:
                    rv = review_keyframe(llm, image=self.p.dir / f, refs=ref_files, prompt=kf.get("prompt", ""),
                                         style=plan.style, log=self.log)
                except LLMRefused as e:
                    self.log(f"review of {shot.id} declined by the model: {e}", "warn")
                    rv = None
                if rv and (best is None or rv.score > best[1].score):
                    best = (i, rv)
            if best is None:
                continue
            i, rv = best
            ph = _h(shot.keyframe_prompt)
            tries = st.get("review_tries", {}).get(ph, 0)

            def fn(d, shot=shot, i=i, rv=rv, ph=ph, tries=tries):
                s2 = d["shots"][shot.id]
                k2 = s2["keyframe"]
                k2["review"] = rv.model_dump()
                if i and k2.get("candidates"):
                    k2["file"] = k2["candidates"][i]
                if not rv.passed and may_redo:
                    s2.setdefault("review_tries", {})[ph] = tries + 1
                    if rv.revised_prompt:
                        s2["fix"] = {"for": ph, "prompt": rv.revised_prompt}
                    d.setdefault("seed_offsets", {})[f"keyframe:{shot.id}"] = \
                        d.get("seed_offsets", {}).get(f"keyframe:{shot.id}", 0) + 1
            if not rv.passed and may_redo and tries < int(d["agent"].get("max_redo", 2)):
                self.p.update(fn)
                self.log(f"keyframe {shot.id} scored {rv.score}/10 — making it again: {'; '.join(rv.problems[:2])}")
                redo = True
            else:
                may = may_redo and tries < int(d["agent"].get("max_redo", 2))

                def keep(d, shot=shot, i=i, rv=rv):
                    k2 = d["shots"][shot.id]["keyframe"]
                    k2["review"] = rv.model_dump()
                    if i and k2.get("candidates"):
                        k2["file"] = k2["candidates"][i]
                self.p.update(keep)
                self.log(f"keyframe {shot.id}: {rv.score}/10" + ("" if rv.passed else
                         (" (kept; out of retries)" if not may else "")))
            self.emit("asset", {"target": f"keyframe:{shot.id}"})
        return redo

    # ------------------------------------------------------------------------------------------ clips
    def _clips(self, plan: Plan) -> None:
        d = self.data()
        sp = specs(d, plan, self.settings, self.p.dir, self.task.once)
        missing = [s for s in sp["keyframes"].values() if not s["current"]]
        todo = [s for s in sp["clips"].values() if not s["current"]]
        if missing and any(c["first"] or c["last"] for c in todo):
            raise RuntimeError(f"keyframes are missing for {', '.join(m['shot'] for m in missing[:5])}")
        if not todo:
            return
        self.state(stage="clips", message=f"{len(todo)} clips to render")
        self._gpu(lambda: self._make_clips(todo))

    def _make_clips(self, todo: list[dict]) -> None:
        sub = f"moviemaker/{self.p.id}"
        timeout = float(self.settings["connections"].get("clip_timeout_s", 7200))
        for n, s in enumerate(todo):
            self.check_stop()
            self.state(stage="clips", progress={"done": n, "total": len(todo)})
            d = self.data()
            kf = lambda sid: self.p.dir / d["shots"][sid]["keyframe"]["file"]  # noqa: E731
            first = kf(s["first"]) if s["first"] else None
            last = kf(s["last"]) if s["last"] else None
            refs = [self.p.dir / d["refs"][k]["file"] for k, _ in s["refs"] if k in d["refs"]]
            self._set_job(kind="clip", target=s["key"], label=f"clip {s['shot']} ({s['mode']}, "
                          f"{s['frames']} frames)", **{"pass": "pass 1"})
            out = self.p.dir / "clips" / f"{s['shot']}-{s['sig'][:8]}.mp4"
            path, _ = clip_job(self.comfy, mode=s["mode"], prompt=s["prompt"], frames=s["frames"], size=s["size"],
                               first=first, last=last, refs=refs, p1=s["p1"], p2=s["p2"], render=d["render"],
                               seed=s["seed"], seed2=s["seed2"], previews=d.get("previews"), out=out,
                               label=self.job["label"], on_event=self._on_comfy, check_graph=self._check_graph,
                               subfolder=sub, timeout=timeout)
            still = poster(path, path.with_suffix(".jpg"))
            pinned = s["key"] in self.task.pin

            def fn(d, s=s, path=path, still=still, pinned=pinned):
                d["shots"].setdefault(s["shot"], {})["clip"] = {
                    "file": self.p.rel(path), "poster": self.p.rel(still) if still else "", "sig": s["sig"],
                    "hard": s["hard"], "pinned": pinned, "user": False, "mode": s["mode"], "t": time.time()}
            self.p.update(fn)
            self.emit("asset", {"target": s["key"], "file": self.p.rel(path)})
            self.log(f"rendered clip {s['shot']}")
        self.state(progress=None)

    # ------------------------------------------------------------------------------------------ fixes
    def _fixes(self, plan: Plan) -> None:
        """Review fixes waiting to run: 'patch' regenerates frames a..b of a clip (fl2va pinned to the clip's own
        frames at both ends) and splices them in; 'trim' cuts frames out. Later frames go first, so earlier
        frame numbers stay valid."""
        d = self.data()
        todo = [f for f in d.get("fixes_pending", []) if f.get("action") in ("patch", "trim")]
        if not todo:
            return
        todo.sort(key=lambda f: (f["shot_id"], -int(f["start_frame"])))
        patches = [f for f in todo if f["action"] == "patch"]
        self.state(stage="fixes", message=f"{len(patches)} patches, {len(todo) - len(patches)} trims")
        if patches:
            self._gpu(lambda: self._run_fixes(plan, todo))
        else:
            self._run_fixes(plan, todo)

    def _run_fixes(self, plan: Plan, todo: list[dict]) -> None:
        sub = f"moviemaker/{self.p.id}"
        for n, f in enumerate(todo):
            self.check_stop()
            self.state(progress={"done": n, "total": len(todo)})
            d = self.data()
            clip = d["shots"].get(f["shot_id"], {}).get("clip")
            if not clip:
                self._fix_done(f, "skipped", "the shot has no clip")
                continue
            src = self.p.dir / clip["file"]
            tag = _h(json.dumps(f, sort_keys=True))[:8]
            out = self.p.dir / "clips" / f"{f['shot_id']}-fix-{tag}.mp4"
            if f["action"] == "trim":
                a, b = int(f["start_frame"]), int(f["end_frame"])
                self.log(f"trimming frames {a}-{b} of {f['shot_id']}")
                asm.splice(src, a, b, out, segment=None)
                info = {"a": a, "b": b}
            else:
                sp = specs(d, plan, self.settings, self.p.dir)["clips"][f["shot_id"]]
                self._set_job(kind="patch", target=f"clip:{f['shot_id']}",
                              label=f"patch {f['shot_id']} frames {f['start_frame']}-{f['end_frame']}",
                              **{"pass": "pass 1"})
                out, info = patch_job(self.comfy, clip=src, a=int(f["start_frame"]), b=int(f["end_frame"]),
                                      prompt=f["prompt"], keep=f.get("keep", "both"), spec=sp, render=d["render"],
                                      previews=d.get("previews"), out=out, work=self.p.dir / "work" / "fixes",
                                      label=self.job["label"], on_event=self._on_comfy,
                                      check_graph=self._check_graph, subfolder=sub,
                                      timeout=float(self.settings["connections"].get("clip_timeout_s", 7200)))
            still = poster(out, out.with_suffix(".jpg"))

            def fn(x, f=f, out=out, still=still, info=info, src=src):
                c = x["shots"][f["shot_id"]]["clip"]
                c.setdefault("history", []).append(c["file"])
                # not pinned: the patched file keeps the clip's signature, so editing the shot later renders it
                # fresh (the patches belong to that render)
                c.update(file=self.p.rel(out), poster=self.p.rel(still) if still else c.get("poster", ""))
                c.setdefault("fixes", []).append({"id": f["id"], "action": f["action"], **info})
            self.p.update(fn)
            self._fix_done(f, "done", "")
            self.emit("asset", {"target": f"clip:{f['shot_id']}", "file": self.p.rel(out)})
            self.log(f"{f['action']} done: {f['shot_id']} frames {info.get('a')}-{info.get('b')}")
        self.state(progress=None)

    def _sound_fixes_done(self) -> None:
        """Sound and re-voice fixes from the review are in the film once it is written."""
        def fn(x):
            done = x.pop("fixes_sound", [])
            ids = {f.get("comment_id") for f in done}
            x.setdefault("fixes_done", []).extend(dict(f, status="done", note="", t=time.time()) for f in done)
            for c in x.get("review", {}).get("comments", []):
                if c["id"] in ids and c["status"] == "fixing":
                    c["status"] = "fixed"
        self.p.update(fn)

    def _fix_done(self, f: dict, status: str, note: str) -> None:
        def fn(x):
            x["fixes_pending"] = [g for g in x.get("fixes_pending", []) if g["id"] != f["id"]]
            x.setdefault("fixes_done", []).append(dict(f, status=status, note=note, t=time.time()))
            still = {g.get("comment_id") for g in x["fixes_pending"]}
            for c in x.get("review", {}).get("comments", []):
                if c["id"] == f.get("comment_id"):
                    if status == "done":
                        c["status"] = "fixed"
                    elif c["id"] not in still:
                        c["status"] = "open"          # the fix failed: the comment needs another plan
        self.p.update(fn)

    # ------------------------------------------------------------------------------------------- film
    # ------------------------------------------------------------------------------------------ sound
    def _sound(self, plan: Plan) -> None:
        d = self.data()
        spec = sound.effective(d)
        if sound.is_default(spec) and not spec.get("review_stems"):
            return
        film_rating = d.get("rating") or "all_ages"
        problems = sound.check_content(spec, film_rating) + sound.check_models(self.settings, film_rating)
        if problems:
            raise Refused("sound: " + "; ".join(problems))
        todo = [a for a in sound.asset_specs(d, plan, self.settings, self.p.dir).values() if not a["current"]]
        if not todo:
            return
        for kind in {a["kind"] for a in todo}:
            sound.require_engine(self.settings, {"stem": "separator", "narration": "narration", "sfx": "sfx",
                                                 "revoice": "narration"}[kind])
        self.state(stage="sound", message=f"{len(todo)} sounds to make", progress={"done": 0, "total": len(todo)})
        self._gpu(lambda: self._make_sounds(todo))

    def _make_sounds(self, todo: list[dict]) -> None:
        d = self.data()
        m = d.get("models", {}).get("sound") or self.settings["models"]["sound"]
        work = self.p.dir / "work" / "sound"
        folder = self.p.dir / "sound"
        prefix = f"moviemaker/{self.p.id}/sound"
        for i, a in enumerate(todo):
            self.check_stop()
            self.state(progress={"done": i, "total": len(todo)})
            key = {"stem": f"stem:{a.get('shot')}", "narration": f"narration:{(a.get('item') or {}).get('id')}",
                   "sfx": f"sfx:{(a.get('item') or {}).get('id')}",
                   "revoice": f"revoice:{(a.get('item') or {}).get('shot')}"}[a["kind"]]
            tag = key.replace(":", "_")
            record: dict = {"sig": a["sig"], "t": time.time()}
            if a["kind"] == "stem":
                self._set_job(kind="sound", target=a["shot"], label=f"separate the voices of {a['shot']}")
                wav = sound.extract_audio(self.p.dir / a["clip"], work / f"{tag}.wav")
                g, v_id, r_id = workflows.separate(audio=self.comfy.upload(wav, "moviemaker/sound"),
                                                   model=m["separator"], prefix=f"{prefix}/{tag}")
                entry = self.comfy.run(g, self._on_comfy, label=self.job["label"])
                for nid, field, name in ((v_id, "file", "voices"), (r_id, "rest", "rest")):
                    files = self.comfy.outputs(entry, nid)
                    if not files:
                        raise ComfyError(f"{self.job['label']}: ComfyUI returned no {name} track")
                    dst = folder / f"{tag}-{name}-{a['sig'][:8]}{Path(files[0]['filename']).suffix}"
                    self.comfy.download(files[0], dst)
                    record[field] = self.p.rel(dst)
            elif a["kind"] == "narration":
                n = a["item"]
                v = dict(n.get("voice") or {})
                self._set_job(kind="sound", target=n["id"], label=f"narration {n['id']}")
                ref = None
                if v.get("kind") == "clone":
                    if not v.get("ref") or not (self.p.dir / v["ref"]).is_file():
                        raise RuntimeError(f"narration {n['id']}: upload the voice to copy first")
                    if not v.get("ref_text"):
                        self.log(f"narration {n['id']}: transcribing the voice reference")
                        v["ref_text"] = sound.transcribe(self.settings, self.p.dir / v["ref"])
                    ref = self.comfy.upload(self.p.dir / v["ref"], "moviemaker/sound")
                g, save = workflows.tts(text=n.get("text", ""), seed=int(n.get("seed", 1)), prefix=f"{prefix}/{tag}",
                                        voice=v, reference=ref, lang=n.get("lang", "Auto"),
                                        speed=float(n.get("speed", 1.0)), steps=int(m.get("tts_steps", 32)))
                entry = self.comfy.run(g, self._on_comfy, label=self.job["label"])
                record["file"] = self._take_audio(entry, save, folder / f"{tag}-{a['sig'][:8]}", n.get("text", ""))
            elif a["kind"] == "revoice":
                r_ = a["item"]
                sid = r_["shot"]
                self._set_job(kind="sound", target=sid, label=f"re-voice {sid}")
                stem = (self.data().get("sound_assets") or {}).get(a["stem"]) or {}
                if not stem.get("file"):
                    raise RuntimeError(f"re-voice {sid}: its voices could not be separated")
                voices = self.p.dir / stem["file"]
                text = r_.get("text") or sound.transcribe(self.settings, voices)
                if not text.strip():
                    raise RuntimeError(f"re-voice {sid}: no speech was heard in the shot; type its words")
                ref_text = r_.get("ref_text") or sound.transcribe(self.settings, self.p.dir / r_["ref"])
                self.log(f"re-voice {sid}: saying “{text[:80]}” in the chosen voice")
                g, save = workflows.tts(text=text, seed=int(r_.get("seed", 1)), prefix=f"{prefix}/{tag}",
                                        voice={"kind": "clone", "ref_text": ref_text},
                                        reference=self.comfy.upload(self.p.dir / r_["ref"], "moviemaker/sound"),
                                        lang=r_.get("lang", "Auto"), steps=int(m.get("tts_steps", 32)))
                entry = self.comfy.run(g, self._on_comfy, label=self.job["label"])
                raw = self.p.dir / self._take_audio(entry, save, work / f"{tag}-raw-{a['sig'][:8]}", text)
                start, end = sound.speech_span(voices)
                rest = self.p.dir / stem["rest"] if stem.get("rest") else None
                v_out, mixed = sound.fit_speech(raw, rest, start, end, sound.duration(voices),
                                                folder / f"{tag}-voice-{a['sig'][:8]}.flac",
                                                folder / f"{tag}-{a['sig'][:8]}.flac")
                record.update(file=self.p.rel(mixed), voice=self.p.rel(v_out), text=text)
            else:
                s_ = a["item"]
                self._set_job(kind="sound", target=s_["id"], label=f"sound effect {s_['id']}")
                video = None
                if a.get("picture"):
                    c = d["shots"][s_["shot"]]["clip"]["file"]
                    seg = sound.cut_video(self.p.dir / c, work / f"{tag}.mp4", float(s_.get("offset", 0)),
                                          float(s_.get("duration", 4.0)))
                    video = self.comfy.upload(seg, "moviemaker/sound")
                g, save = workflows.sfx(prompt=s_.get("prompt", ""), negative=s_.get("negative", "speech, music"),
                                        duration=float(s_.get("duration", 4.0)), models=m, seed=int(s_.get("seed", 1)),
                                        prefix=f"{prefix}/{tag}", video=video)
                entry = self.comfy.run(g, self._on_comfy, label=self.job["label"])
                record["file"] = self._take_audio(entry, save, folder / f"{tag}-{a['sig'][:8]}", "")

            def fn(x, key=key, record=record):
                x.setdefault("sound_assets", {})[key] = record
            self.p.update(fn)
            self.emit("asset", {"target": key, "file": record.get("file")})
            self.log(f"made {self.job['label']}")

    def _take_audio(self, entry: dict, node: str, stem: Path, text: str) -> str:
        files = self.comfy.outputs(entry, node)
        if not files:
            raise ComfyError(f"{self.job['label']}: ComfyUI returned no audio")
        dst = stem.with_suffix(Path(files[0]["filename"]).suffix or ".flac")
        self.comfy.download(files[0], dst)
        # TTS-Audio-Suite answers a failure with about a second of silence: catch that instead of using it
        secs = sound.duration(dst)
        if text and secs < 1.2 and len(text.split()) > 3:
            raise ComfyError(f"{self.job['label']}: the voice engine returned {secs:.1f} s for {len(text.split())} "
                             "words (it failed; see ComfyUI's log)")
        return self.p.rel(dst)

    def _film(self, plan: Plan) -> None:
        d = self.data()
        sp = specs(d, plan, self.settings, self.p.dir)
        if sp["film"]["current"]:
            return
        resources.require(self.settings)
        self.state(stage="film", message="assembling the film", progress=None)
        clips = []
        for scene, shot in plan.shots():
            c = d["shots"][shot.id]["clip"]
            clips.append((self.p.dir / c["file"], c.get("mode") == "fl2va", scene.id, shot.id))
        title = SR.film_title(d, plan)        # an episode: '<Series> – E01 – <Episode>'
        out = unique_path(self.p.dir, film_filename(title), ".mp4")
        spec = sound.effective(d)
        assets = d.get("sound_assets") or {}
        if sound.is_default(spec):
            music = d["render"].get("music_file")
            _, timeline = asm.assemble(clips=clips, render=d["render"], size=workflows.final_size(d["render"]),
                                       title=title, work=self.p.dir / "work" / "assemble", out=out,
                                       music=self.p.dir / music if music else None, log=self.log)
        else:
            # the sound layers replace the old music option; each clip's own sound is whole, a stem, or silent
            revoiced = {r["shot"] for r in spec.get("revoice") or []}
            if sound.needs_stems(spec) or revoiced:
                mode = spec["video"]["mode"]
                swapped = []
                for path, trim, scene_id, shot_id in clips:
                    rv = assets.get(f"revoice:{shot_id}") or {}
                    if shot_id in revoiced and rv.get("file") and mode in ("full", "dialogue"):
                        # the re-voiced speech (over the shot's own effects, or alone in dialogue mode)
                        f = rv["voice"] if mode == "dialogue" else rv["file"]
                        path = sound.clip_with_audio(path, self.p.dir / f, self.p.dir / "work" / "sound" /
                                                     f"{shot_id}-revoiced-{mode}-{rv['sig'][:8]}.mp4")
                        swapped.append((path, trim, scene_id, shot_id))
                        continue
                    if not sound.needs_stems(spec):
                        swapped.append((path, trim, scene_id, shot_id))
                        continue
                    which = "file" if mode == "dialogue" else "rest"
                    a = assets.get(f"stem:{shot_id}") or {}
                    if a.get(which) and (self.p.dir / a[which]).is_file():
                        path = sound.clip_with_audio(path, self.p.dir / a[which], self.p.dir / "work" / "sound" /
                                                     f"{shot_id}-{mode}-{a['sig'][:8]}.mp4")
                    else:
                        self.log(f"{shot_id}: no separated sound yet; its whole sound is used", "warn")
                    swapped.append((path, trim, scene_id, shot_id))
                clips = swapped
            _, timeline = asm.assemble(clips=clips, render=dict(d["render"], audio="keep"),
                                       size=workflows.final_size(d["render"]), title=title,
                                       work=self.p.dir / "work" / "assemble", out=out, music=None, log=self.log)
            self.state(message="mixing the sound")
            sound.mix(film=out, timeline=timeline, spec=spec, pdir=self.p.dir, assets=assets, out=out, log=self.log)
        jpg = unique_path(self.p.dir, out.stem, ".jpg")
        poster(out, jpg)

        def fn(x):
            x["film"] = {"sig": sp["film"]["sig"], "file": self.p.rel(out), "poster": self.p.rel(jpg),
                         "timeline": timeline, "t": time.time()}
            x["film_file"] = self.p.rel(out)
        self.p.update(fn)
        self.emit("asset", {"target": "film", "file": self.p.rel(out)})


# =========================================================================================== worker
class Worker:
    """One GPU worker: tasks run one after another. Shared by the dashboard and the CLI."""

    def __init__(self, emit: Emit):
        self.emit = emit
        self.q: "queue.Queue[Task]" = queue.Queue()
        self.pending: list[Task] = []
        self.current: Runner | None = None
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="moviemaker-worker")
        self.thread.start()

    def submit(self, task: Task) -> None:
        with self.lock:
            if any(t.project == task.project for t in self.pending):
                # one queued run per project: merge the new request into it
                old = next(t for t in self.pending if t.project == task.project)
                old.until = task.until if (old.until and task.until) else None
                old.once.update(task.once)
                old.pin += task.pin
                return
            self.pending.append(task)
        Project(task.project).update(lambda d: d["state"].update(status="queued", error=""))
        self.emit(task.project, "state", {"state": Project(task.project).load()["state"]})
        self.q.put(task)

    def queue_list(self) -> list[str]:
        with self.lock:
            return [t.project for t in self.pending]

    def stop(self, project: str, how: str) -> bool:
        """how: 'pause' (after the current job) or 'cancel' (interrupt ComfyUI now)."""
        with self.lock:
            for t in list(self.pending):
                if t.project == project:
                    self.pending.remove(t)
                    p = Project(project)
                    p.update(lambda d: d["state"].update(status="paused" if how == "pause" else "cancelled"))
                    self.emit(project, "state", {"state": p.load()["state"]})
                    return True
            r = self.current
        if r and r.p.id == project:
            if how == "pause":
                r.pause.set()
            else:
                r.cancel.set()
                if r.comfy:
                    r.comfy.interrupt()
            return True
        return False

    def _loop(self) -> None:
        while True:
            task = self.q.get()
            with self.lock:
                if task not in self.pending:
                    continue
                self.pending.remove(task)
                self.current = Runner(task, config.load(), self.emit)
            try:
                self.current.run()
            except Exception:  # noqa: BLE001 - the worker thread must outlive any bug, or the queue stops for good
                log.exception("worker: run of %s crashed", task.project)
                try:
                    Project(task.project).update(lambda d: d["state"].update(
                        status="error", error="internal error: see the dashboard's server log", progress=None))
                    self.emit(task.project, "state", {"state": Project(task.project).load()["state"]})
                except Exception:  # noqa: BLE001
                    log.exception("worker: could not mark %s as failed", task.project)
            finally:
                with self.lock:
                    self.current = None


def recover_interrupted() -> None:
    """At start-up: a project left 'running' or 'queued' by a stopped server is marked paused."""
    from .project import list_projects
    for d in list_projects():
        if d["state"].get("status") in ("running", "queued"):
            Project(d["id"]).update(lambda x: x["state"].update(status="paused",
                                                                 message="the server restarted; press Resume"))


def propose(project: Project, instruction: str, settings: dict, log: Callable[[str], None]) -> dict:
    """Director chat: the LLM turns an instruction into plan operations (not applied yet)."""
    plan = project.plan()
    if plan is None:
        raise LLMError("there is no plan yet")
    d = project.load()
    llm = client(settings, d["llm"].get("planner") or settings["llm"]["planner"])

    def check(out) -> list[str]:
        try:
            new = apply_ops(plan, out.ops)
        except (StopIteration, ValueError, KeyError, AttributeError) as e:
            return [f"an operation refers to something that does not exist: {e}"]
        return plan_problems(new, d["render"])

    adult = rating.rate(plan, project.story(), d.get("notes", ""))[0] == "adult"
    extra = G.block(G.used_ids(d, plan), "chat", adult)
    out = director(llm, plan.model_dump(mode="json"), instruction, log, check, extra=extra)
    return {"summary": out.summary, "ops": [o.model_dump() for o in out.ops]}
