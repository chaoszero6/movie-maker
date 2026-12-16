"""The film's sound: H3's own track (whole, voices only, effects only, or off) plus music, narration and
sound-effect layers anchored to shots, mixed in one ffmpeg pass after the picture is assembled.

Generated audio (voices/effects stems of a clip, narration, sound effects) is made in ComfyUI and recorded in
project["sound_assets"][key] = {"file", "sig"}; a stale or missing asset is made again, nothing else.

Engines are used only when their model files are already on disk: a ComfyUI node that would download a model
is never queued (the machine froze once when several multi-GB downloads filled the disk).
"""
from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from typing import Callable

import httpx

from . import config, rating
from .project import file_hash, sig

# voices bundled with TTS-Audio-Suite that imitate real people are never offered
_IMPERSONATION = ("CC3", "Morgan_Freeman", "Clint_Eastwood", "David_Attenborough", "Sophie_Anderson")
CHILD_AGES = ("child", "teenager")
VOICE_FIELDS = ("gender", "age", "pitch", "style", "accent")


# ------------------------------------------------------------------------------------------ the spec
def effective(data: dict) -> dict:
    """The project's sound spec, with the old render options (audio=mute/music, music_file) folded in."""
    s = copy.deepcopy(data.get("sound") or config.default_sound())
    base = config.default_sound()
    for k, v in base.items():
        s.setdefault(k, copy.deepcopy(v))
    r = data.get("render") or {}
    audio = r.get("audio", "keep")
    if audio == "mute" and s["video"].get("mode", "full") == "full":
        s["video"]["mode"] = "off"
    if audio in ("music", "music_only") and r.get("music_file") and not s["music"]:
        s["music"].append({"id": "music", "file": r["music_file"], "shot": None, "offset": 0.0, "length_s": None,
                           "volume": float(r.get("music_volume", 0.35)), "fade_in": 0.0, "fade_out": 2.0,
                           "loop": True})
        if audio == "music_only":
            s["video"]["mode"] = "off"
    return s


def silenced(spec: dict) -> set[str]:
    """Shots whose own sound is used WITHOUT the voices (their separated effects stem): for silent shots where H3 made up babble."""
    return {str(x) for x in (spec.get("video") or {}).get("no_voice_shots") or []}


def is_default(spec: dict) -> bool:
    d = config.default_sound()
    return (spec["video"].get("mode", "full") == "full" and not silenced(spec) and float(spec["video"].get("volume", 1.0)) == 1.0
            and not spec["music"] and not spec["narration"] and not spec["sfx"] and not spec.get("revoice")
            and bool(spec.get("loudnorm")) == bool(d["loudnorm"]))


def needs_stems(spec: dict) -> bool:
    return spec["video"].get("mode") in ("dialogue", "effects")


# ------------------------------------------------------------------------------------------ engines
def models_dir(settings: dict) -> list[Path]:
    root = Path(settings.get("connections", {}).get("comfy_dir") or "/opt/comfyui/ComfyUI")
    return [root / "models", root.parent / "models"]


def _find(settings: dict, *rel: str) -> Path | None:
    for base in models_dir(settings):
        for r in rel:
            p = base / r
            if p.exists():
                return p
    return None


def engines(settings: dict) -> dict[str, dict]:
    """Which sound engines can run without downloading anything: {name: {ok, why}}."""
    m = settings.get("models", {}).get("sound") or config.default_models({})["sound"]
    out = {}

    def put(name, ok, why):
        out[name] = {"ok": bool(ok), "why": "" if ok else why}
    put("separator", _find(settings, f"diffusion_models/{m['separator']}", f"audio_encoders/{m['separator']}"),
        f"{m['separator']} is not in ComfyUI's models folder")
    missing = [f for f in (m["sfx_model"], m["sfx_vae"], m["sfx_synchformer"], m["sfx_clip"])
               if not _find(settings, f"mmaudio/{f}")]
    put("sfx", not missing, f"MMAudio files missing: {', '.join(missing)}")
    put("narration", _find(settings, "TTS/omnivoice/OmniVoice/model.safetensors"),
        "OmniVoice is not in models/TTS/omnivoice (it would be downloaded; download it yourself first)")
    return out


def require_engine(settings: dict, name: str) -> None:
    e = engines(settings)[name]
    if not e["ok"]:
        raise RuntimeError(f"the {name} engine can't run without downloading a model: {e['why']}")


def library_voices(object_info: dict) -> list[str]:
    try:
        names = object_info["CharacterVoicesNode"]["input"]["required"]["voice_name"][0]
    except (KeyError, IndexError, TypeError):
        return []
    return [n for n in names if n != "none" and not any(x.lower() in n.lower() for x in _IMPERSONATION)]


# ------------------------------------------------------------------------------------------ content rules
def check_content(spec: dict, film_rating: str) -> list[str]:
    """Problems that stop the sound stage. All-ages films get no sexual narration or effect prompts and no
    'ablit' (uncensored) MMAudio; adult films get no child or teenage voices."""
    out = []
    for n in spec["narration"]:
        age = (n.get("voice") or {}).get("age", "None")
        if film_rating == "adult" and age in CHILD_AGES:
            out.append(f"narration {n['id']}: child and teenage voices are not used in adult-rated films")
        if film_rating != "adult" and rating.sexual_terms(n.get("text", "")):
            out.append(f"narration {n['id']}: sexual words in an all-ages film")
    for s in spec["sfx"]:
        if film_rating != "adult" and rating.sexual_terms(s.get("prompt", "")):
            out.append(f"sound effect {s['id']}: sexual words in an all-ages film")
    return out


def check_models(settings: dict, film_rating: str) -> list[str]:
    m = settings.get("models", {}).get("sound") or {}
    if film_rating != "adult" and "ablit" in (m.get("sfx_model") or "").lower():
        return [f"{m['sfx_model']} is an uncensored MMAudio model; all-ages films use the standard one"]
    return []


# ------------------------------------------------------------------------------------------ what to make
def _voice_instruct(v: dict) -> str:
    return ", ".join(v[k] for k in VOICE_FIELDS if v.get(k) and v[k] != "None")


def asset_specs(data: dict, plan, settings: dict, pdir: Path) -> dict[str, dict]:
    """Every generated sound the film needs: {key: {kind, sig, current, ...}}."""
    spec = effective(data)
    m = data.get("models", {}).get("sound") or settings["models"]["sound"]
    assets = data.get("sound_assets") or {}
    out: dict[str, dict] = {}
    shots = {s.id: s for _, s in plan.shots()} if plan else {}

    def current(key, sg):
        a = assets.get(key) or {}
        files = [a.get("file"), a.get("rest")] if a.get("rest") else [a.get("file")]
        return a.get("sig") == sg and all(f and (pdir / f).is_file() for f in files)

    revoiced = {r["shot"] for r in spec.get("revoice") or [] if r.get("shot") in shots}
    revoiced |= {x for x in silenced(spec) if x in shots}      # these shots need their stems too
    every = needs_stems(spec) or spec.get("review_stems")      # review_stems: separated only to show in review
    if every or revoiced:
        for sid in shots if every else sorted(revoiced):
            c = (data.get("shots", {}).get(sid) or {}).get("clip") or {}
            f = pdir / c["file"] if c.get("file") else None
            if not f or not f.is_file():
                continue
            sg = sig("stem", file_hash(f), m["separator"])
            out[f"stem:{sid}"] = {"kind": "stem", "shot": sid, "clip": c["file"], "sig": sg,
                                  "current": current(f"stem:{sid}", sg)}
    for n in spec["narration"]:
        if n.get("file"):          # an uploaded recording is used as it is
            continue
        v = n.get("voice") or {}
        ref = v.get("ref") if v.get("kind") == "clone" else None
        ref_sig = file_hash(pdir / ref) if ref and (pdir / ref).is_file() else ""
        sg = sig("narration", n.get("text", ""), v.get("kind", "design"), _voice_instruct(v), v.get("library", ""),
                 ref_sig, v.get("ref_text", ""), n.get("lang", "Auto"), float(n.get("speed", 1.0)),
                 int(n.get("seed", 1)), m.get("tts_steps", 32))
        out[f"narration:{n['id']}"] = {"kind": "narration", "item": n, "sig": sg,
                                       "current": current(f"narration:{n['id']}", sg)}
    for s in spec["sfx"]:
        if s.get("file"):
            continue
        pic = ""
        if s.get("match_picture") and s.get("shot") in shots:
            c = (data.get("shots", {}).get(s["shot"]) or {}).get("clip") or {}
            if c.get("file") and (pdir / c["file"]).is_file():
                pic = file_hash(pdir / c["file"])
        sg = sig("sfx", s.get("prompt", ""), s.get("negative", ""), float(s.get("duration", 4.0)), pic,
                 float(s.get("offset", 0.0)) if pic else 0, int(s.get("seed", 1)), m["sfx_model"],
                 m.get("sfx_steps"), m.get("sfx_cfg"))
        out[f"sfx:{s['id']}"] = {"kind": "sfx", "item": s, "sig": sg, "picture": pic,
                                 "current": current(f"sfx:{s['id']}", sg)}
    for r in spec.get("revoice") or []:
        sid = r.get("shot")
        stem = out.get(f"stem:{sid}")
        ref = r.get("ref")
        if not stem or not ref or not (pdir / ref).is_file():
            continue
        sg = sig("revoice", stem["sig"], file_hash(pdir / ref), r.get("ref_text", ""), r.get("text", ""),
                 r.get("lang", "Auto"), int(r.get("seed", 1)), m.get("tts_steps", 32))
        out[f"revoice:{sid}"] = {"kind": "revoice", "item": r, "stem": f"stem:{sid}", "sig": sg,
                                 "current": current(f"revoice:{sid}", sg)}
    return out


def speech_span(path: Path) -> tuple[float, float]:
    """Where the speech in a voices track starts and ends (silence detection)."""
    total = duration(path)
    r = subprocess.run(["ffmpeg", "-v", "info", "-i", str(path), "-af", "silencedetect=noise=-38dB:d=0.25", "-f",
                        "null", "-"], capture_output=True, text=True, timeout=120)
    starts = [float(x.split("silence_start:")[1].split()[0]) for x in r.stderr.splitlines() if "silence_start:" in x]
    ends = [float(x.split("silence_end:")[1].split()[0]) for x in r.stderr.splitlines() if "silence_end:" in x]
    begin = ends[0] if starts and starts[0] <= 0.05 and ends else 0.0
    finish = starts[-1] if starts and (not ends or starts[-1] > ends[-1]) else total
    if finish - begin < 0.3:
        return 0.0, total
    return begin, finish


def silences(path: Path, noise_db: float = -38.0, min_s: float = 0.3, start: float = 0.0,
             length: float | None = None) -> list[tuple[float, float]]:
    """Quiet stretches (seconds from `start`) in a sound or video file, by ffmpeg's silencedetect."""
    cmd = ["ffmpeg", "-v", "info", "-ss", f"{start:.3f}", "-i", str(path)]
    if length:
        cmd += ["-t", f"{length:.3f}"]
    r = subprocess.run(cmd + ["-vn", "-af", f"silencedetect=noise={noise_db:g}dB:d={min_s:g}", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=300)
    total = length or max(0.0, duration(path) - start)
    out, begin = [], None
    for line in r.stderr.splitlines():
        if "silence_start:" in line:
            begin = max(0.0, float(line.split("silence_start:")[1].split()[0]))
        elif "silence_end:" in line and begin is not None:
            out.append((begin, min(total, float(line.split("silence_end:")[1].split()[0]))))
            begin = None
    if begin is not None and total - begin > 0:
        out.append((begin, total))
    return out


def pauses(data: dict, plan, pdir: Path, min_s: float = 2.0) -> dict:
    """Every stretch of the finished film of `min_s` seconds or more without speech (idea from Filmworkbench, MIT):
    H3 says a line and the people stand still. Per shot from its separated voices when they exist (exact), else
    from the clip's own sound (louder ambience can hide a pause). Each pause names its shot and the lines around it.
    Returns {"pauses": [...], "exact": every shot had separated voices}."""
    from .dialogue import lines
    film = data.get("film") or {}
    timeline = film.get("timeline") or []
    assets = data.get("sound_assets") or {}
    quiet: list[list[float]] = []
    exact = bool(timeline)
    for seg in timeline:
        stem = (assets.get(f"stem:{seg['shot']}") or {}).get("file")
        clip = ((data.get("shots") or {}).get(seg["shot"]) or {}).get("clip", {}).get("file")
        if seg.get("cuts") and film.get("file") and (pdir / film["file"]).is_file():   # cut inside: the film itself
            src, noise, exact = pdir / film["file"], -32.0, False
        elif stem and (pdir / stem).is_file():
            src, noise = pdir / stem, -40.0
        elif clip and (pdir / clip).is_file():
            src, noise, exact = pdir / clip, -32.0, False
        else:
            exact = False
            continue
        off = float(seg["start"]) if seg.get("cuts") and src.name == Path(film.get("file") or "-").name else int(seg.get("trimmed_first") or 0) / 24
        for a, b in silences(src, noise, 0.3, off, float(seg["duration"])):
            a, b = seg["start"] + a, seg["start"] + b
            if quiet and a - quiet[-1][1] < 0.08:      # a pause that runs on into the next shot
                quiet[-1][1] = b
            else:
                quiet.append([a, b])
    said = {}
    if plan is not None:
        for _, sh in plan.shots():
            said[sh.id] = [f"{(plan.character(c).name if c and plan.character(c) else 'someone')}: “{w}”"
                           for c, w in lines(plan, sh)]
    order = [s["shot"] for s in timeline]
    out = []
    for a, b in quiet:
        if b - a < min_s:
            continue
        mid = (a + b) / 2
        seg = next((s for s in timeline if s["start"] <= mid < s["end"]), timeline[-1])
        i = order.index(seg["shot"])
        before = next((said[order[j]][-1] for j in range(i - 1, -1, -1) if said.get(order[j])), "")
        after = next((said[order[j]][0] for j in range(i + 1, len(order)) if said.get(order[j])), "")
        here = said.get(seg["shot"], [])
        out.append({"start": round(a, 2), "end": round(b, 2), "length": round(b - a, 2), "shot": seg["shot"],
                    "lines": here, "before": before, "after": after,
                    "talk": bool(here) or bool(before and after and (i > 0 and said.get(order[i - 1]))
                                               and (i + 1 < len(order) and said.get(order[i + 1])))})
    return {"pauses": out, "exact": exact}


def fit_speech(speech: Path, rest: Path | None, start: float, end: float, length: float, out_voice: Path,
               out_mix: Path) -> tuple[Path, Path]:
    """Stretch new speech to fill start..end (0.6×–1.6×, past that it is left long or short), place it there, and
    mix it over the clip's sound without voices. Returns (voice only, mixed)."""
    have = duration(speech) or 1.0
    want = max(0.3, end - start)
    tempo = max(0.6, min(1.6, have / want))
    chain = []
    t = tempo
    while t > 2.0:
        chain.append("atempo=2.0"); t /= 2.0
    while t < 0.5:
        chain.append("atempo=0.5"); t /= 0.5
    chain.append(f"atempo={t:.4f}")
    ms = int(round(start * 1000))
    voice_f = ",".join(["aresample=44100", "aformat=channel_layouts=stereo"] + chain +
                       ([f"adelay={ms}:all=1"] if ms else []) + [f"apad=whole_dur={length:.3f}", f"atrim=0:{length:.3f}"])
    out_voice.parent.mkdir(parents=True, exist_ok=True)
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(speech), "-af", voice_f, "-c:a", "flac", str(out_voice)])
    if rest and rest.is_file():
        _run(["ffmpeg", "-v", "error", "-y", "-i", str(out_voice), "-i", str(rest), "-filter_complex",
              f"[1:a]aresample=44100,aformat=channel_layouts=stereo,apad=whole_dur={length:.3f}[r];"
              f"[0:a][r]amix=inputs=2:normalize=0:duration=first,atrim=0:{length:.3f}[a]", "-map", "[a]",
              "-c:a", "flac", str(out_mix)])
    else:
        out_mix.write_bytes(out_voice.read_bytes())
    return out_voice, out_mix


def film_sig(data: dict, plan, settings: dict, pdir: Path) -> str:
    """'' for the plain default sound (old films stay current); otherwise everything the mix uses."""
    spec = effective(data)
    if is_default(spec):
        return ""
    uploads = []
    for kind in ("music", "narration", "sfx"):
        for item in spec[kind]:
            f = item.get("file")
            uploads.append(file_hash(pdir / f) if f and (pdir / f).is_file() else "")
    revoiced = {r["shot"] for r in spec.get("revoice") or []} | silenced(spec)
    assets = {k: v["sig"] for k, v in asset_specs(data, plan, settings, pdir).items()
              if v["kind"] != "stem" or needs_stems(spec) or v["shot"] in revoiced}   # review-only stems: not in the film
    return sig("sound", {k: v for k, v in spec.items() if k != "review_stems"}, uploads, assets)


# ------------------------------------------------------------------------------------------ files
def _run(cmd: list[str], timeout: float = 1800) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {r.stderr.strip()[-800:]}")


def duration(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True, timeout=60)
    try:
        return float(json.loads(r.stdout)["format"]["duration"])
    except (KeyError, ValueError, json.JSONDecodeError):
        return 0.0


def extract_audio(video: Path, dst: Path, start: float = 0.0, length: float | None = None) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-i", str(video)]
    if length:
        cmd += ["-t", f"{length:.3f}"]
    _run(cmd + ["-vn", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(dst)])
    return dst


def cut_video(video: Path, dst: Path, start: float, length: float) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    _run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-i", str(video), "-t", f"{length:.3f}", "-an",
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(dst)])
    return dst


def clip_with_audio(clip: Path, audio: Path, dst: Path) -> Path:
    """The clip's picture with another sound (a stem), padded or cut to the clip's length."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    d = duration(clip)
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(clip), "-i", str(audio), "-map", "0:v", "-map", "1:a",
          "-c:v", "copy", "-af", f"apad=whole_dur={d:.3f}", "-c:a", "aac", "-b:a", "192k", "-t", f"{d:.3f}",
          str(dst)])
    return dst


def transcribe(settings: dict, audio: Path) -> str:
    """Speech to text through llm-manager's whisper (/v1/audio/transcriptions)."""
    c = settings["connections"]
    key = ""
    kf = settings["llm"]["profiles"].get("local", {}).get("api_key_file") or "/etc/llm-manager/api-key"
    try:
        key = Path(kf).read_text().strip()
    except OSError:
        pass
    with open(audio, "rb") as f:
        r = httpx.post(c["llm_manager_url"].rstrip("/") + "/v1/audio/transcriptions",
                       headers={"Authorization": f"Bearer {key}"} if key else {},
                       files={"file": (audio.name, f, "audio/wav")}, data={"model": "whisper-1"}, timeout=600)
    r.raise_for_status()
    return clean_transcript(r.json().get("text") or "")


def clean_transcript(text: str) -> str:
    """Whisper marks non-speech as [no speech], [Music], (silence)…: those are not words to say again."""
    import re
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)|♪+", " ", text or "")
    return " ".join(text.split()).strip()


# ------------------------------------------------------------------------------------------ placing layers
def start_of(item: dict, timeline: list[dict]) -> float | None:
    """Film seconds where a layer starts: its shot's start + offset (no shot = the film's start)."""
    off = float(item.get("offset") or 0.0)
    if not item.get("shot"):
        return max(0.0, off)
    for seg in timeline:
        if seg["shot"] == item["shot"]:
            return max(0.0, seg["start"] + off)
    return None


def _ratio(db: float) -> float:
    return max(1.0, min(20.0, 1.0 + float(db) / 2.0))


def mix(*, film: Path, timeline: list[dict], spec: dict, pdir: Path, assets: dict, out: Path,
        log: Callable[[str], None]) -> Path:
    """Re-mix the film's sound with the layers; the picture is copied as it is."""
    total = duration(film)
    inputs: list[list[str]] = []

    def add_input(path: Path, loop: bool = False) -> int:
        inputs.append((["-stream_loop", "-1"] if loop else []) + ["-i", str(path)])
        return len(inputs)          # input 0 is the film

    fc: list[str] = []
    fmt = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
    mode = spec["video"].get("mode", "full")
    has_film_audio = _has_audio(film)
    if mode == "off" or not has_film_audio:
        fc.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{total:.3f}[base]")
    else:
        fc.append(f"[0:a]{fmt},volume={float(spec['video'].get('volume', 1.0)):.3f},apad=whole_dur={total:.3f},"
                  f"atrim=0:{total:.3f}[base]")

    def layer(kind: str, item: dict, path: Path, label: str) -> str | None:
        t0 = start_of(item, timeline)
        if t0 is None:
            log(f"{kind} {item.get('id')}: its shot {item.get('shot')} is no longer in the film; left out")
            return None
        if t0 >= total:
            return None
        loop = kind == "music" and bool(item.get("loop"))
        k = add_input(path, loop)
        length = total - t0
        if kind == "music" and item.get("length_s"):
            length = min(length, float(item["length_s"]))
        if kind == "sfx" and item.get("duration") and not item.get("file"):
            length = min(length, float(item["duration"]))
        chain = [fmt, f"atrim=0:{length:.3f}", "asetpts=PTS-STARTPTS"]
        fi, fo = float(item.get("fade_in") or 0), float(item.get("fade_out") or 0)
        if fi > 0:
            chain.append(f"afade=t=in:st=0:d={fi:.3f}")
        if fo > 0:
            chain.append(f"afade=t=out:st={max(0.0, length - fo):.3f}:d={fo:.3f}")
        chain.append(f"volume={float(item.get('volume', 1.0)):.3f}")
        ms = int(round(t0 * 1000))
        if ms:
            chain.append(f"adelay={ms}:all=1")
        fc.append(f"[{k}:a]{','.join(chain)}[{label}]")
        return label

    def bus(kind: str, files: list[tuple[dict, Path]]) -> str | None:
        labels = [x for i, (item, p) in enumerate(files) if (x := layer(kind, item, p, f"{kind[0]}{i}"))]
        if not labels:
            return None
        if len(labels) == 1:
            fc.append(f"[{labels[0]}]apad=whole_dur={total:.3f},atrim=0:{total:.3f}[{kind}]")
        else:
            fc.append("".join(f"[{x}]" for x in labels) +
                      f"amix=inputs={len(labels)}:normalize=0:duration=longest,apad=whole_dur={total:.3f},"
                      f"atrim=0:{total:.3f}[{kind}]")
        return kind

    def files_of(kind: str) -> list[tuple[dict, Path]]:
        out_ = []
        for item in spec[kind]:
            f = item.get("file") or (assets.get(f"{kind}:{item['id']}") or {}).get("file")
            if f and (pdir / f).is_file():
                out_.append((item, pdir / f))
            elif not item.get("muted"):
                log(f"{kind} {item['id']}: no sound file yet; left out")
        return [x for x in out_ if not x[0].get("muted")]

    narr = bus("narration", files_of("narration"))
    sfx = bus("sfx", files_of("sfx"))
    mus = bus("music", files_of("music"))

    base = "base"
    voices_in_base = mode in ("full", "dialogue") and has_film_audio
    if narr:
        fc.append(f"[{narr}]asplit=3[narr_mix][narr_key1][narr_key2]")
        narr = "narr_mix"
        db = float(spec.get("narration_ducks_video_db", 6.0))
        if db > 0 and mode != "off":
            fc.append(f"[base][narr_key1]sidechaincompress=threshold=0.02:ratio={_ratio(db):.2f}:attack=15:"
                      f"release=300[base_d]")
            base = "base_d"
        else:
            fc.append("[narr_key1]anullsink")
    duck = spec.get("duck") or {}
    if mus and duck.get("enabled", True):
        keys = []
        if voices_in_base:
            fc.append(f"[{base}]asplit=2[base_mix][base_key]")
            base = "base_mix"
            keys.append("base_key")
        if narr:
            keys.append("narr_key2")
        if keys:
            key = keys[0]
            if len(keys) == 2:
                fc.append("[base_key][narr_key2]amix=inputs=2:normalize=0[duck_key]")
                key = "duck_key"
            fc.append(f"[{mus}][{key}]sidechaincompress=threshold=0.03:"
                      f"ratio={_ratio(float(duck.get('amount_db', 12))):.2f}:attack=20:release=400[music_d]")
            mus = "music_d"
    elif narr:
        fc.append("[narr_key2]anullsink")
    parts = [x for x in (base, narr, sfx, mus) if x]
    final = "[" + "][".join(parts) + "]"
    tail = f"amix=inputs={len(parts)}:normalize=0:duration=first" if len(parts) > 1 else "anull"
    if spec.get("loudnorm", True):
        tail += ",loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000"
    fc.append(f"{final}{tail},atrim=0:{total:.3f}[aout]")
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(film)]
    for i in inputs:
        cmd += i
    tmp = out.with_name(out.stem + ".mix.part.mp4")
    cmd += ["-filter_complex", ";".join(fc), "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac",
            "-b:a", "192k", "-t", f"{total:.3f}", "-movflags", "+faststart", str(tmp)]
    _run(cmd, timeout=3600)
    tmp.replace(out)
    log(f"sound mixed: {len(spec['music'])} music, {len(spec['narration'])} narration, {len(spec['sfx'])} effects; "
        f"clip sound {mode}")
    return out


def _has_audio(path: Path) -> bool:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of",
                        "csv=p=0", str(path)], capture_output=True, text=True, timeout=60)
    return bool(r.stdout.strip())


# ------------------------------------------------------------------------------------------ edits from the browser
def _num(v, default, lo, hi):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def clean(spec: dict, pdir: Path, shot_ids: set[str]) -> dict:
    """A sound spec from the browser, checked: known modes, numbers in range, files inside the project, unique ids."""
    base = config.default_sound()
    out = copy.deepcopy(base)
    v = spec.get("video") or {}
    out["video"] = {"mode": v.get("mode") if v.get("mode") in ("full", "dialogue", "effects", "off") else "full",
                    "volume": _num(v.get("volume"), 1.0, 0, 3)}
    quiet = [x for x in dict.fromkeys(str(i) for i in v.get("no_voice_shots") or []) if x in shot_ids]
    if quiet:
        out["video"]["no_voice_shots"] = quiet
    d = spec.get("duck") or {}
    out["duck"] = {"enabled": bool(d.get("enabled", True)), "amount_db": _num(d.get("amount_db"), 12, 0, 30)}
    out["narration_ducks_video_db"] = _num(spec.get("narration_ducks_video_db"), 6, 0, 30)
    out["loudnorm"] = bool(spec.get("loudnorm", True))
    out["review_stems"] = bool(spec.get("review_stems"))

    def file_ok(f):
        if not f:
            return ""
        try:
            p = (pdir / f).resolve()
            p.relative_to(pdir.resolve())
        except ValueError:
            return ""
        return f if p.is_file() else ""

    out["revoice"] = []
    for r in spec.get("revoice") or []:
        if r.get("shot") in shot_ids and r.get("shot") not in {x["shot"] for x in out["revoice"]}:
            out["revoice"].append({"shot": r["shot"], "ref": file_ok(r.get("ref")),
                                   "ref_text": str(r.get("ref_text") or "")[:2000], "text": str(r.get("text") or "")[:2000],
                                   "lang": str(r.get("lang") or "Auto")[:30], "seed": int(_num(r.get("seed"), 1, 0, 2**31))})
    seen = set()
    for kind in ("music", "narration", "sfx"):
        for i, it in enumerate(spec.get(kind) or []):
            iid = "".join(ch for ch in str(it.get("id") or f"{kind[0]}{i + 1}") if ch.isalnum() or ch in "-_")[:40]
            while not iid or iid in seen:
                iid = f"{kind[0]}{i + 1}-{len(seen)}"
            seen.add(iid)
            shot = it.get("shot") if it.get("shot") in shot_ids else None
            c = {"id": iid, "shot": shot, "offset": _num(it.get("offset"), 0, -600, 7200),
                 "volume": _num(it.get("volume"), 1.0, 0, 3), "muted": bool(it.get("muted")),
                 "label": str(it.get("label") or "")[:80], "file": file_ok(it.get("file"))}
            if kind == "music":
                c |= {"length_s": _num(it["length_s"], None, 0.1, 7200) if it.get("length_s") else None,
                      "fade_in": _num(it.get("fade_in"), 0, 0, 30), "fade_out": _num(it.get("fade_out"), 2, 0, 30),
                      "loop": bool(it.get("loop", True))}
                if not c["file"]:
                    continue
            elif kind == "narration":
                vo = it.get("voice") or {}
                kindv = vo.get("kind") if vo.get("kind") in ("design", "clone", "library") else "design"
                c |= {"text": str(it.get("text") or "")[:4000], "lang": str(it.get("lang") or "Auto")[:30],
                      "speed": _num(it.get("speed"), 1.0, 0.5, 2.0), "seed": int(_num(it.get("seed"), 1, 0, 2**31)),
                      "voice": {"kind": kindv, **{k: str(vo.get(k) or "None") for k in VOICE_FIELDS},
                                "ref": file_ok(vo.get("ref")),
                                "ref_text": str(vo.get("ref_text") or "")[:2000],
                                "library": str(vo.get("library") or "")[:200]}}
                if not c["text"].strip() and not c["file"]:
                    continue
            else:
                c |= {"prompt": str(it.get("prompt") or "")[:500], "negative": str(it.get("negative") or "")[:300],
                      "duration": _num(it.get("duration"), 4.0, 0.5, 30), "match_picture": bool(it.get("match_picture")),
                      "seed": int(_num(it.get("seed"), 1, 0, 2**31))}
                if not c["prompt"].strip() and not c["file"]:
                    continue
            out[kind].append(c)
    return out


# ------------------------------------------------------------------------------------------ review tracks
def _peaks_cached(path: Path, cache: Path) -> list[float]:
    from .assemble import peaks
    cache.mkdir(parents=True, exist_ok=True)
    f = cache / f"{file_hash(path)}.json"
    if f.is_file():
        return json.loads(f.read_text())
    pk = peaks(path, 50)
    f.write_text(json.dumps(pk))
    return pk


def review_tracks(data: dict, pdir: Path, timeline: list[dict], total: float, cache: Path) -> list[dict]:
    """One waveform per sound source, laid on the film's timeline (50 values a second), with its items, so the
    review editor can show dialogue, clip effects, narration, effects and music apart."""
    spec = effective(data)
    assets = data.get("sound_assets") or {}
    n = int(total * 50) + 1
    mode = spec["video"].get("mode", "full")
    tracks = []

    def lay(arr, pk, start, length, gain=1.0, loop=False):
        a, m = int(round(start * 50)), int(round(length * 50))
        if not pk:
            return
        for i in range(m):
            j = i % len(pk) if loop else i
            if j >= len(pk) or a + i >= n:
                break
            v = pk[j] * gain
            if v > arr[a + i]:
                arr[a + i] = v

    def clip_track(tid, label, note, pick, in_film):
        arr, items = [0.0] * n, []
        for seg in timeline:
            f = pick(seg["shot"])
            if f and (pdir / f).is_file():
                lay(arr, _peaks_cached(pdir / f, cache), seg["start"], seg["end"] - seg["start"])
            items.append({"id": f"{tid}:{seg['shot']}", "shot": seg["shot"], "label": seg["shot"],
                          "start": seg["start"], "end": seg["end"],
                          "revoiced": bool(assets.get(f"revoice:{seg['shot']}"))})
        tracks.append({"id": tid, "label": label, "note": note, "in_film": in_film, "peaks": arr, "items": items})

    def clip_file(shot):
        c = ((data.get("shots") or {}).get(shot) or {}).get("clip") or {}
        return c.get("file")

    have_stems = any(assets.get(f"stem:{s['shot']}") for s in timeline)
    if have_stems:
        def voices(shot):
            rv = assets.get(f"revoice:{shot}") or {}
            return rv.get("voice") or (assets.get(f"stem:{shot}") or {}).get("file")
        clip_track("dialogue", "Dialogue", "the voices in the clips (separated)", voices, mode in ("full", "dialogue"))
        clip_track("effects", "Clip effects", "the clips' own sounds without the voices", lambda s: (assets.get(f"stem:{s}") or {}).get("rest"),
                   mode in ("full", "effects"))
    else:
        clip_track("clip", "Clip sound", "dialogue and effects together; choose “Dialogue only” or “Effects only” in "
                   "Sound to see them apart", clip_file, mode != "off")

    for kind, label in (("narration", "Narration"), ("sfx", "Sound effects"), ("music", "Music")):
        if not spec[kind]:
            continue
        arr, items = [0.0] * n, []
        for it in spec[kind]:
            t0 = start_of(it, timeline)
            f = it.get("file") or (assets.get(f"{kind}:{it['id']}") or {}).get("file")
            path = pdir / f if f and (pdir / f).is_file() else None
            length = duration(path) if path else float(it.get("duration") or 3.0)
            if kind == "music":
                length = float(it.get("length_s") or (total - (t0 or 0)))
            text = it.get("text") or it.get("prompt") or it.get("label") or (f.split("/")[-1] if f else "")
            if t0 is None:
                continue
            if path and not it.get("muted"):
                lay(arr, _peaks_cached(path, cache), t0, length, float(it.get("volume", 1.0)),
                    loop=kind == "music" and bool(it.get("loop")))
            items.append({"id": f"{kind}:{it['id']}", "label": f"{it['id']}: {text}"[:120], "start": round(t0, 3),
                          "end": round(min(total, t0 + length), 3), "muted": bool(it.get("muted")),
                          "ready": bool(path)})
        tracks.append({"id": kind, "label": label, "note": "", "in_film": True, "peaks": arr, "items": items})
    return tracks
