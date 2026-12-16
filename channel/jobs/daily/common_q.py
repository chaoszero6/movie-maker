# Builder for the queued daily films (2026-11-30). A film script (queue/NN-<slug>/film.py) holds only data: the
# characters, the places, the style words and the story BEATS; make_film() turns it into stories/<slug>/story.txt and
# movie.json. It grew out of jobs/2pass-20261121/common.py and the Paadhi Eli film.py, with these changes, made
# because the user heard the generated voice say words wrong, skip whole lines and cut lines short:
#   - speech is budgeted at RATE syllables a second (see the notes at RATE), GAP between lines, LEAD seconds of
#     picture before a clip's first line when the clip opens on a line, and TAIL seconds after its last line (was 0.5);
#   - at most MAX_LINES spoken lines in a clip, one line per shot, no line longer than MAX_SYL syllables;
#   - every line is directed "clearly, at a lively natural pace", and the style lines ask for complete words;
#   - lint(): no "ஐயோ" family, no Latin letters, no "...", no English loanwords or stretched sound-words that the
#     voice garbles, no opening shout used more than twice, no line said more than twice.
# Paths come from this file's place, so it runs as root (/root/temp/...) and as any other user alike.
import json, os, re, secrets, sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))   # repo root, for `channel` (this file is also reached through a symlink in data/channel/queue)
from channel import paths as CH
FPS = 24
MAXF = int(os.environ.get("PLAN_MAX_FRAMES", "243"))      # the daily job renders pass 2 at native 1080x1920
GRID = [17 * n + 5 for n in range(5, 60) if 17 * n + 5 <= MAXF]
# Measured 2026-11-30 with faster-whisper on the 33 clips of paadhi-eli, pattapper-letter, promise-mudichu and
# kuttai-kadhavu (73 lines): the voice speaks at a median of 4.2 syllables a second (quartiles 3.6 and 4.6), so with
# the old 5.5 budget 66% of the lines ran over their time, 28% by more than half a second, and half of the clips ended
# less than 0.5 s after the last word. No line was missing outright; the 5 garbled ones all had an English loanword,
# a stretched sound-word, a half-word with "..." or 20+ syllables. At 4.0, 18% of lines still run over, by less than
# the GAP and TAIL allow.
# 2026-12-01: the first film built this way (dragon-pal-vali) looked "very slow paced" to the user. Its listen.md shows
# why: 156 syllables took 49.8 s, 3.1 syllables a second against 4.2 in the earlier films. The voice fills the time a
# shot gives it (time taken was 1.08 x the budget, as it was 1.04 x with the old 5.5 budget), and every line was also
# directed "unhurried". So the budget IS the speaking rate. It is now set so that the voice lands at about 4.2-4.4:
# 4.8 syllables a second, 0.15 s per "!" or "?", shorter gap and lead, and the lines are directed "lively", never
# "unhurried". What protects a line from being cut is the silent TAIL and one line per shot, not a slow budget.
RATE = 4.8                # Tamil syllables per second
# 2026-12-02 (user: "i want the movie fast paced, time can be shrinked"): a silent action shot is 0.7 s, not 1.0,
# so the cuts come faster; only clip 1's opening hook shot keeps HOOK_BEAT (about 1 s, the opening rule). The
# speech budget, GAP and TAIL are unchanged: lines may be quick but never half spoken.
BEAT, GAP, LEAD, TAIL = 0.7, 0.3, 0.3, 0.8
HOOK_BEAT = 1.0
PAUSE = 0.15              # per "!" "?" in a line
MAX_LINES, MAX_SYL = 2, 18
MAX_BEATS_PER_BEAT = 4
MAX_HOLD = 1.5
PULLI = "்"
ANATOMY = ("Natural anatomy at all times: every character's head faces the same way as their chest, knees bend "
           "forward, feet point the way they walk; nobody's head is ever turned backwards over their back, and "
           "nobody walks or runs backwards unless the script says so.")
FACING = re.compile(r"facing|faces")
BANNED = ("ஐயோ", "அய்யோ", "ஐயையோ", "ஐயய்யோ", "அய்யய்யோ", "அய்யையோ")
# English words in Tamil script and stretched sound-words: the voice says these wrong more often than plain Tamil.
RISKY = ("சூப்பர்", "சாரி", "ப்ளீஸ்", "பிளீஸ்", "ஓகே", "தேங்க்ஸ்", "ஃபர்ஸ்ட்", "பர்ஸ்ட்", "ரிட்டர்ன்", "பிராமிஸ்",
         "ப்ராமிஸ்", "பெஸ்ட்", "ஹைய்யா", "ஹையா", "ஹி ஹி", "ஹா ஹா", "ச்சு ச்சு", "ஹிக்", "வாவ்", "யெஸ்", "பிரஷ்", "ஸ்டாப்",
         "இழு")     # the verb "pull": heard as "இடு" in 5 of 5 lines of promise-mudichu (2026-11-29)


def syllables(line):
    n = 0
    for k, ch in enumerate(line):
        o = ord(ch)
        if 0x0B85 <= o <= 0x0B94:
            n += 1
        elif 0x0B95 <= o <= 0x0BB9 and line[k + 1:k + 2] != PULLI:
            n += 1
    return n


def speech_seconds(line):
    return round(syllables(line) / RATE + PAUSE * (line.count("!") + line.count("?")), 2)


def stamp(t):
    ms = int(round(t * 1000))
    return f"{ms // 60000:02d}:{ms % 60000 // 1000:02d}.{ms % 1000:03d}"


def say(n, who, how, line):
    """One spoken line: the speaker, the manner, the words, and whose mouth moves."""
    return (f"<Subject {n}> (S{n}), {who}, says clearly, at a lively natural pace, in a {how}, "
            f"<d>[Tamil] {line}</d> Only <Subject {n}>'s mouth moves, lip-synced to these words.")


def lint(beats, allow_openers=(), allow_words=()):
    """The wording rules. Returns a list of problems (empty when clean)."""
    bad, lines = [], [line for b in beats for _, line in b["dialogue"]]
    for line in lines:
        for w in BANNED:
            if w in line:
                bad.append(f"banned word {w}: {line}")
        for w in RISKY:
            if w in line and w not in allow_words:
                bad.append(f"word the voice says wrong ({w}): {line}")
        # 2026-12-12 (owner): the voice says உன் ("your") as என் ("my"). Measured in the listening checks of 8 films: 8 of 20 lines with
        # உன்/உனக்கு/உன்ன were heard as என்-forms; 0 of 11 lines with நீ and 0 of 3 with உங்க. Say it with நீ, உங்க, or by name
        # ("அம்மா மாதிரி ..." instead of "உன்ன மாதிரி ..."). A film that really needs it lists "உன்" in allow_words.
        if "உன்" not in allow_words and re.search(r"(?<![\u0B80-\u0BFF])உன", line):
            bad.append(f"the voice says உன் as என் (8 of 20 lines): use நீ / உங்க / a name instead: {line}")
        # 2026-12-12 (owner): போங்க ("go", polite plural) is spoken as போங் (the last க is dropped). Use போ / போடா / வெளியே போ, or list "போங்க" in allow_words.
        if "போங்க" not in allow_words and re.search(r"(?<![\u0B80-\u0BFF])போங்க(?![\u0B80-\u0BFF])", line):
            bad.append(f"the voice says போங்க as போங் (owner, 12 Dec): use போ / போடா instead: {line}")
        # 2026-12-11 (owner): the voice drops the last vowel of colloquial இல்ல and says "ill"; write இல்லை
        # (இல்லைன்னா, இல்லாம stay fine).
        if re.search(r"இல்ல(?![\u0B80-\u0BFF])|இல்லன்னா", line):
            bad.append(f"write இல்லை, not இல்ல (the voice says 'ill'): {line}")
        if re.search(r"[A-Za-z]", line):
            bad.append(f"Latin letters: {line}")
        if "..." in line or "…" in line:
            bad.append(f"no '...' in a spoken line: {line}")
        if syllables(line) > MAX_SYL:
            bad.append(f"{syllables(line)} syllables, over {MAX_SYL} (say it as two lines): {line}")
        if not re.search(r"[!?.]$", line):
            bad.append(f"line does not end with ! ? or . : {line}")
    openers = Counter(m.group(1) for line in lines if (m := re.match(r"([஀-௿]+)!", line)))
    for w, k in openers.items():
        if k > 2 and w not in allow_openers:
            bad.append(f"opening shout '{w}!' used {k} times (at most 2)")
    for line, k in Counter(lines).items():
        if k > 2:
            bad.append(f"line said {k} times (at most 2): {line}")
    return bad


def merge(beats):
    """Concatenate story beats into one clip: shots, lines and timeline indices renumbered in order."""
    c = {"dialogue": [], "tl": [], "detail": []}
    for b in beats:
        off = len(c["dialogue"])
        c["dialogue"] += b["dialogue"]
        c["tl"] += [[t if t == "A" else t + off for t in shot] for shot in b["tl"]]
        first = b["detail"][0] if not c["detail"] else "the shot cuts to " + b["detail"][0]
        c["detail"] += [first] + b["detail"][1:]
    c["beats_src"] = beats
    return c


def lay_out(c, first=False):
    speech = [speech_seconds(line) for _, line in c["dialogue"]]
    seen = sorted(tok for shot in c["tl"] for tok in shot if tok != "A")
    assert seen == list(range(len(speech))), ("every line placed once, in order", seen)
    for shot in c["tl"]:
        assert sum(tok != "A" for tok in shot) <= 1, ("one spoken line per shot", shot)
    opens_on_line = c["tl"][0][0] != "A"
    starts, t = [], 0.0
    for k, shot in enumerate(c["tl"]):
        starts.append(round(t, 3))
        if k == 0 and opens_on_line:
            t += LEAD
        for tok in shot:
            if tok == "A":
                t += HOOK_BEAT if (first and k == 0) else BEAT
            else:
                t += speech[tok] + (GAP if tok < len(speech) - 1 else 0.0)
    raw = round(t + TAIL, 3)
    ends = starts[1:] + [raw]
    for k, (shot, s, e) in enumerate(zip(c["tl"], starts, ends), 1):
        if all(tok == "A" for tok in shot):   # the clip's last shot also holds the TAIL
            hold = e - s - (TAIL if k == len(starts) else 0.0)
            assert hold <= MAX_HOLD + 1e-6, ("silent shot longer than 1.5 s", k, hold)
    frames = next((f for f in GRID if f / FPS >= raw), None)
    return speech, starts, raw, frames


def auto_groups(beats):
    """Greedy: consecutive beats share a clip while the clip stays under the frame ceiling and MAX_LINES lines."""
    groups, cur = [], []
    for i in range(len(beats)):
        trial = cur + [i]
        c = merge([beats[j] for j in trial])
        frames = lay_out(c, first=not groups)[3]
        if not cur or (frames is not None and len(c["dialogue"]) <= MAX_LINES and beats[i].get("join", True)):
            cur = trial
        else:
            groups.append(cur)
            cur = [i]
    groups.append(cur)
    return groups


def check_shot(i, k, shot, names):
    """names: {"1": "Alli", ...}. Facing stated for every named character; no face or speech from behind; lip-sync."""
    named = set(re.findall(r"<Subject (\d)>", shot)) & set(names)
    assert len(FACING.findall(shot)) >= len(named), (i, k, "say which way every named character faces", named)
    for who in named:
        sentences = [s for s in re.split(r"(?<=\.)\s", shot) if f"<Subject {who}>" in s or names[who] in s]
        assert any(FACING.search(s) for s in sentences), (i, k, who, "no facing stated in its sentences")
    if "from behind" in shot:
        assert "not visible" in shot and "<d>" not in shot, (i, k, "no face or speech in a shot from behind")
    for bad in ("runs back ", "head turned back", "looks back over", "looks back at", "in a rush", "gabbl"):
        assert bad not in shot, (i, k, bad)
    n_lines = shot.count("<d>[Tamil]")
    assert n_lines <= 1, (i, k, "one spoken line per shot")
    if n_lines:
        assert shot.count("mouth moves") + shot.count("mouths move") == n_lines, (i, k, "one 'only X's mouth moves' per line")
        assert shot.count("lip-synced") == n_lines, (i, k)
        for laugh in ("laughs out loud", "gasps", "yawns", "shouts back"):
            assert laugh not in shot, (i, k, laugh)
        speakers = {n for ids in re.findall(r"\((S\d(?:,S\d)*)\)", shot) for n in re.findall(r"S(\d)", ids)}
        others = (set(re.findall(r"<Subject (\d)>", shot)) & set(names)) - speakers
        if others or "crowd" in shot or "villagers" in shot:
            assert ("mouth closed" in shot or "mouths closed" in shot or "out of frame" in shot
                    or "mouth stays closed" in shot or "mouths stay closed" in shot), (i, k, "listeners' mouths", others)
        else:
            assert "no other character is in the frame" in shot or "mouths closed" in shot, (i, k, "say that the speaker is alone")


# ---------------------------------------------------------------------------------------------------------------
# The parts every film shares: style lines, reference pictures, the prompt sections, the plates.

def style_open(F):
    return ("The target video is a stylised 3D computer-animated family feature film, with appealing rounded "
            "character designs and big expressive eyes. Every frame is bright, rich and cinematic: " + F["setting"] +
            ", brilliant high-key light, a warm golden rim light on every character, glossy highlights, sparkling "
            "reflections in the eyes, a soft luminous bloom, rich saturated colours and crisp contrast, with dynamic, "
            "eye-catching camera angles, punchy close-ups and a gentle shallow depth of field. Nothing is dim, dull, "
            "flat, grey or washed out. " + F["backdrop"] + " The pacing is fast and energetic: quick hard cuts with no "
            "dissolves, snappy, rubbery cartoon slapstick animation and lively camera moves. Every spoken line is said "
            "clearly at a lively, natural, conversational pace, in clean natural Tamil, each word complete from its "
            "first sound to its last; no line is skipped, shortened or cut off, every line is finished before its "
            "shot ends, and the music and sound effects drop low under the voices. Lip-sync is exact: for every spoken line only the named speaker's mouth moves, and every other "
            "character's mouth stays closed and still. " + ANATOMY + " " + F["style_extra"].strip() + " It is never "
            "live action or photorealistic, and it shows no on-screen text, letters of the alphabet, numbers, "
            "captions, subtitles or comic-book sound-effect words; " + F["no_text"] + ".")


def variant_of(F, n, c):
    """The look a character has in this clip: the first beat of the clip that names one decides."""
    for b in c["beats_src"]:
        v = b.get("state", {}).get(n)
        if v:
            return v
    return None


def pics_for(F, c):
    names = [n for n in F["order"] if any(n in b["chars"] for b in c["beats_src"])]
    pics, refs = {}, []
    for n in names:
        pics[n] = len(pics) + 1
        if n in F["chars"]:
            ch, v = F["chars"][n], variant_of(F, n, c)
            path = ch["variants"][v]["path"] if v else ch["path"]
            refs.append({"label": f"Picture {pics[n]}", "path": path, "role": "character_reference", "defines": ch["label"]})
        else:
            e = F["envs"][n]
            refs.append({"label": f"Picture {pics[n]}", "path": e["path"], "role": "environment", "defines": e["label"]})
    return pics, refs


def prompt_for(F, c, pics, detail, anchor):
    subj, ret = [], []
    for n in F["order"]:
        if n not in pics:
            continue
        pic = f" in <Picture {pics[n]}>"
        if n in F["chars"]:
            ch, v = F["chars"][n], variant_of(F, n, c)
            ident = ch["ident"].format(art="the", pic=pic)
            if v:
                ident += ". In this clip " + ch["variants"][v]["note"]
            voice = f" {ch['pronoun']} voice is a {ch['voice']}." if ch.get("voice") else f" {ch['pronoun_subj']} never speaks."
            subj.append(f"<{ch['label']}> is {ident}. {ch['wardrobe'].strip()}{voice}")
            ret.append(f"<{ch['label']}>: fully_preserved - {ch['kept']} are retained from <Picture {pics[n]}>; the action "
                       "and the magic changes follow the description.")
        else:
            e = F["envs"][n]
            subj.append(f"<{e['label']}> is " + e["text"].format(pic=pic) + ".")
            ret.append(f"<{e['label']}>: partially_preserved - the design, colours and layout follow <Picture {pics[n]}>; "
                       "the action follows the description.")
    if anchor:
        subj.append(f"<Picture {pics['anchor']}> is the first frame of [Shot 1], the last frame of the previous clip.")
        ret.append(f"<Picture {pics['anchor']}> ([Shot 1] first frame): fully_preserved - the shot begins from this frame.")
    summary = " ".join(b["para"] for b in c["beats_src"])
    labels = {n: (F["chars"].get(n) or F["envs"].get(n))["label"] for n in pics if n != "anchor"}
    refs = ", ".join(f"<{labels[n]}> is defined by <Picture {pics[n]}>" for n in F["order"] if n in pics)
    task = "keyframe completion + reference generation" if anchor else "reference generation"
    sound = " ".join(b["sound"] for b in c["beats_src"])
    music = F["music"] + " ".join(b["music"] for b in c["beats_src"])
    return ("subject_definitions:\n" + "\n".join(subj) +
            "\n\nsummary:\n[" + task + "] The target video tells this part of the story: " + summary + " " + refs +
            (f"; the shot begins from <Picture {pics['anchor']}>." if anchor else ".") +
            "\n\nretention_analysis:\n" + "\n".join(ret) +
            "\n\ndetailed_description:\n" + style_open(F) + "\n" + "\n".join(detail) +
            "\n\noverall_soundscape:\n" + sound + "\n\nnon_diegetic_music:\n" + music)


LOOK = ("High-quality stylised 3D CGI character render in the style of an animated family feature film, soft "
        "subsurface-scattered shading, bright vivid saturated colours, glossy highlights, sparkling eyes, a warm "
        "golden rim light, brilliant clean high-key lighting, crisp contrast, eye level, plain bright sky-blue "
        "background, sharp focus, the character centred with nothing else in the picture. Never dim, dull, flat, "
        "grey or washed out. Not photorealistic, not a photograph, no text, no watermark.")
ENV_LOOK = (". Stylised 3D CGI in the style of an animated family feature film, vivid saturated colours, brilliant "
            "high-key light, a warm golden rim light on the edges, glossy highlights, soft luminous bloom, crisp "
            "contrast, bright and cheerful. Never dim, dull, flat, grey or washed out. Not photorealistic, no people, "
            "no animals, no text, no letters, no numbers, no signboards, no watermark.")
NEGATIVE = ("dim, dull, flat lighting, washed out, desaturated, grey, dark, overcast, night, photorealistic, live "
            "action, on-screen text, letters, numbers, subtitles, captions, watermark, extra limbs, extra fingers, "
            "distorted face, head turned backwards, backwards running, scary, horror")


def movie_for(F, out_clips, seed):
    def portrait(ch, extra=""):
        return ("Front-facing full-body portrait of " + ch["ident"].format(art="a", pic="") + ". " + extra +
                ch["wardrobe"].strip() + " The character is " + ch["pose"] + ". " + LOOK)

    plates, chars = [], []
    for n in F["order"]:
        if n in F["chars"]:
            ch = F["chars"][n]
            plates.append({"path": ch["path"], "kind": "character", "character": ch["cid"],
                           "prompt": portrait(ch, ch.get("plate_extra", ""))})
            for v in ch.get("variants", {}).values():
                plates.append({"path": v["path"], "kind": "character", "character": ch["cid"],
                               "prompt": portrait(ch, v["plate_extra"])})
            chars.append({"id": ch["cid"], "name": ch["name"], "label": ch["label"], "speaker_id": ch["sid"],
                          "age": ch["age"], "gender": ch["gender"], "reference_images": [ch["path"]],
                          "prompt": f"<{ch['label']}> is " + ch["ident"].format(art="a", pic="") +
                                    (f". Voice: {ch['voice']}." if ch.get("voice") else ". Never speaks.")})
        else:
            e = F["envs"][n]
            plates.append({"path": e["path"], "kind": "environment", "character": None,
                           "prompt": "Vertical picture of " + e["text"].format(pic="") + ENV_LOOK})
    return {
        "project": {"title": F["title"], "aspect_ratio": "9:16", "resolution_mp": 2.07, "fps": 24,
                    "frame_grid": "17n+5", "dialogue_language": "Tamil", "seed": seed},
        "master": {"style_prompt": F["style"], "soundscape_default": F["soundscape"],
                   "music": F["music"].rstrip(", ") + ".", "negative_prompt": NEGATIVE},
        "characters": chars, "plates": plates, "clips": out_clips,
    }


def make_tamil_check(F, movie, entry_dir):
    """queue/NN-<slug>/tamil_check.md from F["lines"]: (speaker, line, word-by-word gloss, meaning, note)."""
    who = {ch["sid"]: ch["name"] for ch in F["chars"].values()}
    clip_of = {}
    for c in movie["clips"]:
        for d in c["dialogue"]:
            clip_of.setdefault(d["line"], []).append(c["index"])
    out = [f"# Tamil check: {F['kit']['tamil_title']} ({F['slug']}), {len(F['lines'])} lines", "", F["tamil_note"].strip(), "",
           "| # | Clip | Speaker | Line | Word by word | Meaning | Notes |", "|---|---|---|---|---|---|---|"]
    seen = {}
    for k, (sid, line, gloss, meaning, note) in enumerate(F["lines"], 1):
        n = seen.get(line, 0)
        seen[line] = n + 1
        out.append(f"| {k} | {clip_of[line][n]} | {who[sid]} | {line} | {gloss} | {meaning} | {note} |")
    (Path(entry_dir) / "tamil_check.md").write_text("\n".join(out) + "\n", encoding="utf-8")


def make_kit(F, movie, stitched):
    """stories/<slug>/youtube.md from F["kit"], in the format of the earlier kits (CLAUDE.md "YouTube kit")."""
    K, story_dir = F["kit"], CH.STORIES / F["slug"]
    mins = f"{int(stitched // 60)}:{int(round(stitched % 60)):02d}"
    n_lines = sum(len(c["dialogue"]) for c in movie["clips"])
    meaning = {line: m for _, line, _, m, _ in F["lines"]}
    who = {ch["cid"]: ch["name"] for ch in F["chars"].values()}
    kws = [K["primary_ta"], K["primary_en"]] + K["secondary"] + K["longtail"]
    tags = ",".join([k for k, _ in kws] + ["3d animation tamil", "hahakidstamil"])
    assert len(tags) < 480, ("tags over 480 characters", len(tags))
    assert len(K["hashtags"]) <= 10 and K["hashtags"][-1] == "#shorts" and "#hahakidstamil" in K["hashtags"]
    assert len(K["titles"]) == 3 and all(t.endswith("#shorts") and len(t) <= 100 for t in K["titles"]), "three titles, <=100 chars, #shorts"
    assert all(K["primary_ta"][0] in t[:45] for t in K["titles"]), "primary Tamil phrase early in every title"
    text = "\n".join([K["overlay"]] + K["titles"] + K["desc"] + K["ig"])
    assert "pixar" not in text.lower() and not any(w in text for w in BANNED)
    assert 2 <= len(K["overlay"].split()) <= 4 and not re.search(r"[A-Za-z]", K["overlay"]), "title overlay: 2-4 Tamil words"
    hashtags = "\n".join(K["hashtags"])
    kw = lambda pair: f"- `{pair[0]}`: {pair[1]}."
    out = [
        f"# ஹாஹா கிட்ஸ் தமிழ் — \"{K['tamil_title']}\" ({F['title']}) — posting kit", "",
        f"Video: `clips/film.mp4` (about {mins}, vertical 9:16, 1080x1920). A YouTube Short / Instagram Reel.",
        "Rendered with the 2-pass MiniMax H3 workflow at native 1080p.", "",
        "Story in one line: " + K["one_line"], "", f"Moral: {K['moral_ta']} ({K['moral_en']})", "",
        "Why this story: " + K["why"], "", "## YouTube", "", "### Title (pick one)", ""]
    out += [f"{i}. `{t}`" for i, t in enumerate(K["titles"], 1)]
    out += ["", "Recommended: " + K["recommend"], "", "### Hook (first 5 s)", ""] + ["- " + h for h in K["hook"]]
    out += ["", "Title overlay: " + K["overlay"], "", "## SEO keywords", "", "Primary:",
            f"- `{K['primary_ta'][0]}` (Tamil). Source: {K['primary_ta'][1]}.",
            f"- `{K['primary_en'][0]}` (English). Source: {K['primary_en'][1]}.", "", "Secondary:"]
    out += [kw(x) for x in K["secondary"]] + ["", "Long-tail:"] + [kw(x) for x in K["longtail"]]
    out += ["", "### Description", "", "```"] + K["desc"] + [
        "", "👍 பிடிச்சிருந்தா Like பண்ணுங்க!", "🔔 இது மாதிரி புது கதைகளுக்கு Subscribe பண்ணுங்க!", "", hashtags, "```", "",
        "### Hashtags", "", "Hashtags go in the Description box (already there), one per line:", "", "```", hashtags, "```", "",
        "### Tags (Tags box: comma-separated, no spaces after commas)", "", "```", tags, "```", "",
        "The hashtag words in the same comma form: `" + ",".join(h.lstrip("#") for h in K["hashtags"]) + "`", "",
        "### Upload settings", "",
        "- Audience: **Yes, it's made for kids** (comments are turned off automatically).",
        "- Category: Film & Animation. Video language: Tamil. Title and description language: Tamil.",
        "- Playlist: நீதிக் கதைகள் | Tamil Moral Stories for Kids.", "- Cover frame (suggested):"]
    # the cover notes were written with clip times that change whenever the timing rule changes: keep the picture only
    out += ["  - " + re.sub(r" \(about \d:\d\d(, the strongest)?\)", lambda m: " (the strongest)" if m.group(1) else "", c)
            for c in K["covers"]]
    out += ["", "## Instagram Reel", "", "### Caption", "", "```"] + K["ig"] + [
        "நீதி: " + K["moral_ta"] + " ✨", ".", "#hahakidstamil", "#shorts"] + [
        h for h in K["hashtags"] if h not in ("#hahakidstamil", "#shorts")][:3] + [
        "```", "", "## Notes", "",
        "- Do not put the name of any animation studio in the title, description or tags; say \"3D animation\".",
        "- Watch once with sound before posting. Check that every line below is spoken, complete, by the right character,",
        "  with only that character's mouth moving. `listen.md` (made after the render) says where to listen first.",
        "- Things to check in the frames: " + K["checks"],
        f"- Length is about {stitched:.0f} s ({n_lines} lines, none trimmed).", "",
        "## Spoken lines (for checking the audio, or for captions)", "",
        "| Clip | Speaker | Line | Meaning |", "|---|---|---|---|"]
    for c in movie["clips"]:
        for d in c["dialogue"]:
            out.append(f"| {c['index']} | {who[d['character']]} | {d['line']} | {meaning[d['line']]} |")
        if not c["dialogue"]:
            out.append(f"| {c['index']} | (no lines) | | {c['paragraph_text'][:110].rstrip()}... |")
    (story_dir / "youtube.md").write_text("\n".join(out) + "\n", encoding="utf-8")


def make_film(F):
    """Build stories/<slug>/story.txt and movie.json from the film data F; stop on any rule that is broken."""
    story_dir = CH.STORIES / F["slug"]
    beats = F["beats"]
    problems = lint(beats, F.get("allow_openers", ()), F.get("allow_words", ()))
    if problems:
        sys.exit("wording problems:\n  " + "\n  ".join(problems))
    for b in beats:   # later shots of a beat read "At 00:02.300, the shot cuts to ..."
        b["detail"] = b["detail"][:1] + [d if d.startswith("the ") else "the shot cuts to " + d for d in b["detail"][1:]]
        assert len(b["dialogue"]) <= MAX_LINES, ("at most 2 lines in a beat", b["name"])
        assert sum(s.count("A") for s in b["tl"]) <= MAX_BEATS_PER_BEAT, ("at most 4 action beats per story beat", b["name"])
    groups = F.get("groups") or auto_groups(beats)
    assert [b for g in groups for b in g] == list(range(len(beats))), "every beat used once, in order"
    names = {ch["label"].split()[1]: ch["name"] for ch in F["chars"].values()}
    speaker = {ch["sid"]: ch["cid"] for ch in F["chars"].values() if ch.get("voice")}
    voice = {ch["sid"]: ch["voice"] for ch in F["chars"].values() if ch.get("voice")}
    clips = []
    for gi, g in enumerate(groups, 1):
        c = merge([beats[b] for b in g])
        c["speech"], c["starts"], c["raw"], c["frames"] = lay_out(c, first=gi == 1)
        assert c["frames"] is not None, (f"clip {gi} raw {c['raw']} s is over the {MAXF / FPS:.2f} s ceiling: split a beat", g)
        assert len(c["dialogue"]) <= MAX_LINES, (gi, "at most 2 lines in a clip")
        assert len(c["tl"]) == len(c["detail"]), (gi, "one description per shot")
        c["group"] = g
        clips.append(c)
    paras = [" ".join(beats[b]["para"] for b in g) for g in groups]
    story_dir.mkdir(parents=True, exist_ok=True)
    (story_dir / "story.txt").write_text("\n\n".join(paras) + "\n", encoding="utf-8")
    for k, (para, c) in enumerate(zip(paras, clips), 1):
        story_lines = re.findall(r'"([^"]*[஀-௿][^"]*)"', para)
        assert story_lines == [l for _, l in c["dialogue"]], (k, story_lines, [l for _, l in c["dialogue"]])

    out_clips, total = [], 0
    for i, c in enumerate(clips, 1):
        total += c["frames"]
        anchor = f"frames/clip_{i - 1:03d}_last.png" if i > 1 else None
        pics, refs = pics_for(F, c)
        if anchor:
            pics["anchor"] = len(pics) + 1
            refs.append({"label": f"Picture {pics['anchor']}", "path": anchor, "role": "first_frame", "defines": None})
        assert len(refs) <= 9, (i, len(refs))
        detail = []
        for k, (s, body) in enumerate(zip(c["starts"], c["detail"]), 1):
            if k == 1:
                if anchor:
                    prev_end = beats[clips[i - 2]["group"][-1]]["end_desc"]
                    lead = (f"The shot begins from <Picture {pics['anchor']}>, the last frame of the previous clip: "
                            f"{prev_end} From that frame, at once, the picture cuts to ")
                else:
                    lead = "Open on "
                detail.append("[Shot 1] " + lead + body)
            else:
                detail.append(f"[Shot {k}] At {stamp(s)}, " + body)
        if c["tl"][-1][-1] != "A":      # the clip ends on a spoken shot: keep its last moment silent
            detail[-1] += " The line is finished well before the clip ends; the last moment of the clip is silent."
        text = prompt_for(F, c, pics, detail, anchor)
        assert ANATOMY in text.split("detailed_description:")[1], (i, "anatomy sentence")
        assert "nothing is dim, dull, flat, grey or washed out" in text.lower(), i
        cuts = [int(m) * 60 + float(s) for m, s in re.findall(r"At (\d\d):(\d\d\.\d{3}), the", text)]
        assert cuts == [round(s, 3) for s in c["starts"][1:]], (i, cuts)
        assert not cuts or cuts[-1] <= c["frames"] / FPS - 1.0, (i, "last cut at least 1.0 s before the end", cuts)
        for _, line in c["dialogue"]:
            assert f"<d>[Tamil] {line}</d>" in text, (i, "prompt", line)
        assert text.count("<d>[Tamil]") == len(c["dialogue"]), (i, "line count")
        for k, shot in enumerate(detail, 1):
            check_shot(i, k, shot, names)
        assert "The shot ends on" in detail[-1], (i, "final composition chosen deliberately")
        if i < len(clips):
            assert beats[c["group"][-1]]["end_desc"], (i, "end_desc: the next clip starts from this frame")
        used = set(re.findall(r"<(Subject \d+)>", text))
        defined = {r["defines"] for r in refs if r["defines"]}
        assert used <= defined, (i, "subject labels without a picture", used - defined)
        cited = {int(n) for n in re.findall(r"<Picture (\d+)>", text)}
        assert cited == set(range(1, len(refs) + 1)), (i, "pictures cited", cited, len(refs))
        last = beats[c["group"][-1]]["end_desc"] or "the final picture of the film, as described in the last shot."
        end_state = {}
        for n in F["order"]:
            if n in F["chars"] and any(n in b["chars"] for b in c["beats_src"]):
                ch = F["chars"][n]
                end_state[ch["cid"]] = dict(wardrobe=ch["wardrobe"].strip(), ornaments="none", attachments="none",
                                            position="as in the last frame: " + last, condition="mouth closed")
        out_clips.append({
            "index": i, "clip_id": f"clip_{i:03d}", "paragraph": i, "paragraph_text": paras[i - 1],
            "duration_seconds": round(c["frames"] / FPS, 2), "duration_frames": c["frames"],
            "task_type": "reference generation" if i == 1 else "keyframe completion + reference generation",
            "inputs": {"first_frame": anchor, "reference_images": refs, "reference_audio": []},
            "characters_present": sorted({F["chars"][n]["cid"] for b in c["beats_src"] for n in b["chars"] if n in F["chars"]}),
            "prompt": text,
            "dialogue": [{"speaker_id": s, "character": speaker[s], "voice": voice[s], "language": "Tamil",
                          "line": line, "est_seconds": secs} for (s, line), secs in zip(c["dialogue"], c["speech"])],
            "end_state": end_state,
            "notes": ("2-pass render, native 1080x1920. Beats: " + ", ".join(b["name"] for b in c["beats_src"]) + ". " +
                      F["notes"]),
        })
    plan_file = story_dir / "movie.json"
    seed = (json.loads(plan_file.read_text(encoding="utf-8"))["project"]["seed"]
            if plan_file.is_file() else secrets.randbelow(2 ** 63))
    movie = movie_for(F, out_clips, seed)
    plan_file.write_text(json.dumps(movie, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    stitched = (total - (len(out_clips) - 1)) / FPS
    n_lines = sum(len(c["dialogue"]) for c in out_clips)
    print(f"wrote {plan_file}: {len(out_clips)} clips, {total} frames, stitched ~{stitched:.1f} s, {n_lines} lines, "
          f"ceiling {MAXF} f, {RATE} syllables/s")
    for c, oc in zip(clips, out_clips):
        print(f'  {oc["clip_id"]} beats {c["group"]} {oc["duration_seconds"]:5.2f}s ({c["frames"]} f) raw {c["raw"]:5.2f}s '
              f'{len(c["speech"])} lines {c["speech"]}, cuts {[stamp(s) for s in c["starts"][1:]]}, '
              f'{len(oc["inputs"]["reference_images"])} pics')
    if F.get("lines"):      # the film script carries its own glosses and kit data
        assert [l[1] for l in F["lines"]] == [line for b in beats for _, line in b["dialogue"]], "lines and beats differ"
        make_tamil_check(F, movie, F["entry_dir"])
    if F.get("kit"):
        make_kit(F, movie, stitched)
    return movie
