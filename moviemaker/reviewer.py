"""LLM checks: keyframe review (vision), the all-ages content classifier, and the director chat."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Literal, Optional

from pydantic import BaseModel, Field

from . import config
from .llm import Client, Image


class Review(BaseModel):
    score: int = Field(ge=1, le=10)
    passed: bool
    problems: list[str] = Field(default_factory=list)
    revised_prompt: Optional[str] = None


def review_keyframe(llm: Client, *, image: Path, refs: list[tuple[str, Path]], prompt: str, style: str,
                    log: Callable[[str], None], blocking: str = "", contact: bool = False,
                    face_sheets: list[str] | None = None) -> Review:
    imgs = [Image.from_file(p, 768) for _, p in refs] + [Image.from_file(image, 1024)]
    listing = "\n".join(f"Image {i}: reference for {lbl}" for i, (lbl, _) in enumerate(refs, 1))
    user = (f"{listing}\nImage {len(refs) + 1}: THE KEYFRAME TO REVIEW\n\nFilm style: {style}\n\n"
            f"Keyframe prompt:\n{prompt}")
    if blocking:
        user += f"\n\nBlocking (who is where, what each holds):\n{blocking}"
    if face_sheets:      # a face close-up: everything below the neck is only in the prompt
        user += (f"\n\nThe reference pictures of {', '.join(face_sheets)} are face close-ups on purpose. Compare only face, "
                 f"skin tone and hair with them. Judge body, height, clothes and framing by the keyframe prompt alone.")
    if contact:
        user += "\n\nPeople touch in this shot: apply the anatomy check for touching people."
    return llm.json(Review, config.prompt_text("reviewer"), user, images=imgs, on_wait=log)


class Flag(BaseModel):
    index: int
    reason: str


class ContentVerdict(BaseModel):
    flagged: list[Flag] = Field(default_factory=list)


def classify(llm: Client, items: list[str], log: Callable[[str], None]) -> ContentVerdict:
    numbered = "\n".join(f"[{i}] {t}" for i, t in enumerate(items))
    return llm.json(ContentVerdict, config.prompt_text("content_check"), f"Items:\n{numbered}", on_wait=log)


class Op(BaseModel):
    op: Literal["update_shot", "add_shot", "delete_shot", "move_shot", "update_scene", "update_character",
                "update_location", "update_plan"]
    shot_id: Optional[str] = None
    scene_id: Optional[str] = None
    after_shot_id: Optional[str] = None
    character_id: Optional[str] = None
    location_id: Optional[str] = None
    fields: dict = Field(default_factory=dict)
    shot: Optional[dict] = None


class DirectorOut(BaseModel):
    summary: str
    ops: list[Op] = Field(default_factory=list)


def director(llm: Client, plan_json: dict, instruction: str, log: Callable[[str], None],
             check: Callable[[DirectorOut], list[str]], extra: str = "", history: list[dict] | None = None
             ) -> DirectorOut:
    earlier = ""
    if history:
        rows = "\n".join(f'- "{h.get("text", "")}" → {h.get("summary", "")} [{h.get("status", "")}]'
                         for h in history)
        earlier = f"Earlier instructions in this chat (oldest first):\n{rows}\n\n"
    user = f"Plan:\n{json.dumps(plan_json, ensure_ascii=False)}\n\n{earlier}Instruction:\n{instruction}"
    return llm.json(DirectorOut, config.prompt_text("director") + extra, user, extra_check=check, on_wait=log)


class Fix(BaseModel):
    comment_id: str
    action: Literal["patch", "reshoot", "rekeyframe", "trim", "sound", "revoice", "none"]
    shot_id: Optional[str] = None
    start_frame: int = 0
    end_frame: int = 0
    prompt: str = ""
    keep: Literal["both", "video", "audio"] = "both"
    layer: Optional[str] = None          # "sound": the layer to change, e.g. "narration:n1", "sfx:fx1", "music:m1"
    changes: dict = Field(default_factory=dict)   # "sound": volume, offset, text, prompt, duration, muted
    ref_shot: Optional[str] = None       # "revoice": the shot whose voice is the right one
    reason: str = ""


class FixPlan(BaseModel):
    summary: str
    fixes: list[Fix] = Field(default_factory=list)


def plan_fixes(llm: Client, context: list[dict], style: str, images: list[Image],
               log: Callable[[str], None], check: Callable[[FixPlan], list[str]], extra: str = "") -> FixPlan:
    user = (f"Film style: {style}\n\nComments with the shots they cover:\n"
            f"{json.dumps(context, ensure_ascii=False, indent=1)}")
    if images:
        user += f"\n\n{len(images)} frames are attached, in the order of the comments (start, middle, end of each)."
    return llm.json(FixPlan, config.prompt_text("fix_planner") + extra, user, images=images or None,
                    extra_check=check, on_wait=log)
