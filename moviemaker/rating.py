"""Audience rating, set by the cast. No switch turns any of this off.

    adult      every character has a stated age of 18 or over and nothing in the material points to a
               child (an age under 18, or a word for a minor) — OR the material contains sexual content,
               a minor in it or not. Such a film is never refused: adult poses, adult guides and mature
               LoRAs are unlocked, and `rating_reasons` says why the child is there.
    all_ages   a character under 18, an age not stated, or text that mentions a child, with no sexual
               content. Kids' films are made normally, with these limits: no sexual content, nudity or
               intimate scenes in any prompt (keyword gate + LLM classifier), and only LoRAs rated
               all-ages.

A story that puts a minor in sexual content is never refused: it rates the film adult. The `refused` status
remains for an adult guide on a film that is not all adults, and it sticks until the material changes.
"""
from __future__ import annotations

import re

from .schema import Plan

MIN_AGE = 18
_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
          "sixteen seventeen").split()
_NUM = r"(?<![\d.])(\d{1,3}|" + "|".join(_WORDS) + r")"
_SEP = r"[\s\-‐-―]*"
_AGE_PATTERNS = [re.compile(p, re.I) for p in (
    rf"\b{_NUM}{_SEP}(?:years?|yrs?){_SEP}(?:old|of{_SEP}age)\b",
    rf"\b{_NUM}{_SEP}(?:yo|y/o|y\.o\.)(?!\w)",
    rf"\b(?:aged|age(?:\s+of)?)\s*[:=]?\s*{_NUM}\b",
    rf"\b{_NUM}(?:th|st|nd|rd)\s+birthday\b",
    rf"{_NUM}\s*(?:வயது|வயசு)",
)]
_MONTHS_OLD = re.compile(rf"\b\w+{_SEP}(?:months?|weeks?|days?){_SEP}old\b", re.I)
_MINOR_TERMS = re.compile(
    r"\b(?:under[\s-]?aged?|pre[\s-]?teens?|teen(?:s|aged?|agers?)?|minors?|child(?:ren|hood)?|kids?|"
    r"toddlers?|infants?|bab(?:y|ies)|juveniles?|adolescents?|little\s+(?:girl|boy)s?|"
    r"school[\s-]?(?:girl|boy|kid|child)(?:s|ren)?|grade[\s-]?schooler|kindergarten|nursery|"
    r"loli(?:s|con)?|shota(?:s|con)?|young\s+(?:girl|boy)s?|daughter|son)\b|"
    r"குழந்தை|சிறுமி|சிறுவன்|சிறுவர்|பிள்ளை", re.I)
# "daughter" / "son" count as possible minors only in combination with sexual content (see refusal()).
_FAMILY_ONLY = re.compile(r"^(?:daughter|son)$", re.I)

# Strong words block in an all-ages project whatever the classifier says. Weak words have innocent uses
# ("a robin's red breast", "changing clothes") and are decided by the LLM classifier.
_STRONG = re.compile(
    r"\b(?:sex(?:ual(?:ly)?|y)?|nude|nudity|naked|topless|bottomless|erotic(?:a|ally)?|orgasm\w*|"
    r"intercourse|genital(?:s|ia)?|nipples?|lingerie|strip[\s-]?tease|stripp(?:er|ing)|porn\w*|hentai|"
    r"arous(?:ed|al)|foreplay|mak(?:e|es|ing)\s+love|lewd|fetish\w*|bdsm|horny|bare\s+(?:breasts?|buttocks)|"
    r"groping|grope[sd]?|making\s+out|french\s+kiss\w*)\b", re.I)
_WEAK = re.compile(
    r"\b(?:breasts?|cleavage|sensual(?:ly)?|seductive(?:ly)?|seduc(?:e|es|ing|tion)|undress(?:es|ed|ing)?|"
    r"caress\w*|bedroom|in\s+bed\s+together|kiss(?:es|ed|ing)?|intimate|intimacy|lust\w*|passion(?:ate)?)\b",
    re.I)


def _age_hits(text: str) -> list[int]:
    out = []
    for pattern in _AGE_PATTERNS:
        for m in pattern.finditer(text or ""):
            n = m.group(1).lower()
            out.append(_WORDS.index(n) if n in _WORDS else int(n))
    return out


def minor_mentions(text: str) -> list[str]:
    """Why the text points to someone under 18 (empty = nothing found)."""
    out = []
    if any(a < MIN_AGE for a in _age_hits(text)):
        out.append("states an age under 18")
    if _MONTHS_OLD.search(text or ""):
        out.append("states an age in months, weeks or days")
    terms = {m.group(0).lower() for m in _MINOR_TERMS.finditer(text or "")}
    strong = {t for t in terms if not _FAMILY_ONLY.match(t)}
    if strong:
        out.append("mentions a child or a minor")
    return out


def sexual_terms(text: str) -> list[str]:
    """Strong sexual words (block in an all-ages project)."""
    return sorted({m.group(0).lower() for m in _STRONG.finditer(text or "")})


def weak_terms(text: str) -> list[str]:
    """Words the classifier must look at in context."""
    return sorted({m.group(0).lower() for m in _WEAK.finditer(text or "")})


def rate(plan: Plan | None, story: str, notes: str = "") -> tuple[str, list[str]]:
    """('adult' | 'all_ages', reasons). Adult when every character is 18+ with a stated age and nothing in the
    material points to a child — or when the material contains sexual content, a minor in it or not."""
    reasons: list[str] = []
    if plan is not None:
        if not plan.characters:
            reasons.append("no characters with stated ages")
        for c in plan.characters:
            if c.age is None:
                reasons.append(f"character {c.name}: no stated age")
            elif c.age < MIN_AGE:
                reasons.append(f"character {c.name}: under 18")
        for where, text in plan.all_text():
            for r in minor_mentions(text):
                reasons.append(f"{where}: {r}")
    for where, text in (("story", story), ("directing notes", notes)):
        for r in minor_mentions(text):
            reasons.append(f"{where}: {r}")
    reasons = list(dict.fromkeys(reasons))
    texts = [story, notes] + ([t for _, t in plan.all_text()] if plan is not None else [])
    sexual = any(sexual_terms(t) for t in texts)
    return ("adult" if (not reasons or sexual) else "all_ages"), reasons


def has_minor(plan: Plan | None, story: str, notes: str = "") -> bool:
    if plan is not None and any(c.age is not None and c.age < MIN_AGE for c in plan.characters):
        return True
    texts = [story, notes] + ([t for _, t in plan.all_text()] if plan else [])
    return any(minor_mentions(t) for t in texts)


def refusal(plan: Plan | None, story: str, notes: str = "") -> str | None:
    """Nothing refuses on the material any more: a minor together with sexual content rates the film adult
    (see rate()), it is not refused. Kept for the call sites — an adult guide on a film that is not all adults
    raises Refused where the guides are checked."""
    return None


def content_problems(texts: list[tuple[str, str]]) -> list[str]:
    """Keyword gate for all-ages projects: fields that contain sexual words."""
    out = []
    for where, text in texts:
        hits = sexual_terms(text)
        if hits:
            out.append(f"{where}: {', '.join(hits[:5])}")
    return out


# ------------------------------------------------------------------------------------------- LoRA ratings
_MATURE_NAME = re.compile(
    r"nsfw|unlock|uncensor|naughty|sexy|sexytime|xxx|nude|nudity|porn|hentai|erotic|lewd|abliterat|ablit|"
    r"filterbypass|bypass|after.?midnight|gravy|insrt|snofs|pinkcherry|hmnsfw|mtpen", re.I)


def lora_rating(name: str, library: dict) -> tuple[str, bool]:
    """(rating, locked). Unknown LoRAs count as mature until marked all-ages; LoRAs whose name says they are
    for unlocked, NSFW or uncensored output are fixed as mature."""
    if _MATURE_NAME.search(name or ""):
        return "mature", True
    entry = library.get(name) or {}
    return ("all_ages" if entry.get("rating") == "all_ages" else "mature"), False


DEFAULT_ALL_AGES_LORAS = (
    "minimax/minimax_h3_ref2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors",
    "minimax/minimax_h3_fl2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors",
    "Kijai__MiniMax-H3_comfy__minimax_h3_fl2v_lightx2v_turbo_4step_v1.0_768p_resized_avg_rank_33_bf16.safetensors",
    "qwen-image-2.1/chatrlabs-omni-turbo-8step-fp32.safetensors",
    "qwen-image-2.1/qwen-image-2.1-qma-camera-angles.safetensors",
    "qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors",   # text encoder LoRA: writes the edit caption
)


def seed_library(library: dict) -> dict:
    """The speed (turbo) LoRAs the defaults use carry no content: rated all-ages unless the user changed them."""
    for name in DEFAULT_ALL_AGES_LORAS:
        library.setdefault(name, {"engine": "qwen" if "qwen" in name else "h3", "triggers": "",
                                  "default_strength": 1.0, "notes": "speed or helper LoRA", "rating": "all_ages"})
    return library


def graph_loras(graph: dict) -> list[str]:
    return [n["inputs"]["lora_name"] for n in graph.values()
            if isinstance(n, dict) and n.get("class_type", "").startswith("LoraLoader")]


def check_graph_loras(graph: dict, rating: str, library: dict) -> list[str]:
    """LoRAs that may not run in this project. Called by the worker on every graph before it is queued."""
    if rating == "adult":
        return []
    return [name for name in graph_loras(graph) if lora_rating(name, library)[0] != "all_ages"]
