"""Qwen Image 2.1 jobs: character sheets, location plates, shot keyframes."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from . import workflows
from .comfy import Comfy
from .schema import Character, Location, Plan, Scene, Shot


class GraphRefused(RuntimeError):
    """A graph names a missing model, or a LoRA this project may not use. Not queued."""


def character_prompt(plan: Plan, c: Character) -> str:
    age = f"{c.age}-year-old " if c.age is not None else ""
    return (f"{plan.style}\nCharacter reference portrait of {c.name}, a {age}person: {c.description}. "
            f"Wearing {c.wardrobe or 'their everyday clothes'}. Standing, facing the camera, framed from the head "
            f"to the knees, relaxed neutral expression, arms at the sides. Plain light grey studio background, soft "
            f"even lighting, sharp focus on the face. Only this one person in the picture. No text.")


def location_prompt(plan: Plan, loc: Location) -> str:
    return (f"{plan.style}\nEstablishing shot of {loc.name}: {loc.description}. "
            f"Empty of people, wide angle, clear view of the whole place. No text.")


def keyframe_refs(plan: Plan, scene: Scene, shot: Shot) -> list[tuple[str, str]]:
    """[(ref key, label)] in <image1>.. order: the shot's characters, then its location."""
    out = [(f"character:{cid}", plan.character(cid).name) for cid in shot.characters if plan.character(cid)]
    loc = plan.shot_location(scene, shot)
    if loc:
        out.append((f"location:{loc.id}", loc.name))
    return out[:16]


def keyframe_prompt(plan: Plan, scene: Scene, shot: Shot, text: str, triggers: str = "") -> str:
    refs = keyframe_refs(plan, scene, shot)
    lines = []
    people = [(i, lbl) for i, (k, lbl) in enumerate(refs, 1) if k.startswith("character:")]
    places = [(i, lbl) for i, (k, lbl) in enumerate(refs, 1) if k.startswith("location:")]
    for i, name in people:
        lines.append(f"{name} is the person in <image{i}>.")
    if people:
        lines.append("Keep each person exactly as in their picture: the same face, facial features, skin tone, "
                     "hair, body and outfit. Each person appears once.")
    for i, name in places:
        lines.append(f"The place is {name}, as shown in <image{i}>; keep its architecture, materials and colours.")
    style = f"Style: {plan.style}" if plan.style else ""
    return "\n".join(x for x in (" ".join(lines), text.strip(), style, triggers) if x)


def image_job(comfy: Comfy, *, models: dict, prompt: str, negative: str, refs: list[Path], size: tuple[int, int],
              steps: int, cfg: float, sampler: str, scheduler: str, seed: int, ref_resolution: int,
              extra_loras: list[dict], out: Path, label: str, on_event: Callable[[str, dict], None],
              check_graph: Callable[[dict], list[str]], subfolder: str, timeout: float = 1800) -> Path:
    uploaded = [comfy.upload_image(p, subfolder) for p in refs]
    graph, save = workflows.qwen(models=models, prompt=prompt, negative=negative, refs=uploaded, width=size[0],
                                 height=size[1], steps=steps, cfg=cfg, sampler=sampler, scheduler=scheduler,
                                 seed=seed, ref_resolution=ref_resolution, prefix=f"{subfolder}/img",
                                 extra_loras=extra_loras)
    problems = check_graph(graph)
    if problems:
        raise GraphRefused(f"{label}: " + "; ".join(problems))
    entry = comfy.run(graph, on_event, timeout=timeout, label=label)
    files = comfy.outputs(entry, save)
    if not files:
        raise RuntimeError(f"{label}: ComfyUI saved no image")
    return comfy.download(files[0], out)
