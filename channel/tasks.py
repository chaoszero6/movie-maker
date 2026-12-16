"""The browser tasks and captions of a post, for the current channel. post_evening.sh and post_ig.sh write them with
`python -m channel task <kind> …`; names, links, language, playlist and audience come from the channel's settings, so no channel's
values are written into a script.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import paths, settings

BOX = "/home/agent/workspace"                                # the workspace as the container sees it


def _browser() -> str:
    dev = settings.get("accounts.browser.device_id")
    return (f"Browser choice: if more than one Chrome browser is connected, select the Linux one (this container, deviceId\n{dev}) "
            "before anything else; never use the Windows browser (the owner's own PC).\n\n")


def _yt() -> dict:
    y = settings.get("accounts.youtube")
    if not re.match(r"^UC[A-Za-z0-9_-]{22}$", str(y.get("channel_id") or "")):
        raise ValueError("the YouTube channel id is not known yet: run the account check (Channel > Posting) once")
    return {**y, "name": y.get("channel_name") or y.get("handle") or y["channel_id"]}


def _yt_account(y: dict) -> str:
    return (f"Make sure Studio shows \"{y['name']}\" (channel id {y['channel_id']}) under \"Your channel\": this browser is also signed in to\n"
            f"other channels. If it shows another one, switch with the avatar menu (top right) > Switch account > \"{y['name']}\". If that channel is\n"
            "not in the list, STOP and report it. Never type or ask for a password; if Google asks to sign in or verify, stop and report it.\n")


def yt_find(slug: str) -> str:
    y = _yt()
    return (_browser() + f"READ-ONLY. You are in Chrome (Claude in Chrome tools), signed in to YouTube Studio as the owner of \"{y['name']}\".\n{_yt_account(y)}"
            "Change nothing, delete nothing.\n"
            f"Open https://studio.youtube.com/channel/{y['channel_id']}/videos/short and find the NEWEST video titled\n"
            f"\"{slug.replace('-', ' ')}\" (a Private draft uploaded in the last 24 hours). Report exactly one line \"VIDEO_ID <11-character id>\", or\n"
            "\"NOT_FOUND <what you saw>\". If there are several with that title, give the newest and list the others after it.\n")


def yt_details(slug: str, vid: str) -> str:
    y, p = _yt(), settings.get("posting")
    playlist = f"\"{y['playlist']}\" if it exists." if y.get("playlist") else "leave it as it is (none)."
    if p["made_for_kids"]:
        audience = "Audience: \"Yes, it's made for kids\"."
    else:
        audience = ("Audience: \"No, it's not made for kids\" (no age restriction). If Studio says YouTube has set this video to made for kids itself, do not\n"
                    "   argue with it: add the line \"AUDIENCE_OVERRIDDEN\" to your report.")
    return (_browser() + f"You are in Chrome (Claude in Chrome tools), signed in to YouTube Studio as the owner of \"{y['name']}\".\n{_yt_account(y)}"
            "Do not delete anything. Do not change any other video.\n\n"
            f"One Short was just uploaded as Private with a placeholder title. Video ID: {vid}\n"
            f"Open https://studio.youtube.com/video/{vid}/edit (if it is a draft, use \"Edit draft\"):\n"
            f"1. Title: exact text of {BOX}/ytmeta/{slug}_title.txt (Read tool), including the emoji.\n"
            f"2. Description: exact text of {BOX}/ytmeta/{slug}_desc.txt, keeping every line break (it carries\n"
            "   the SEO keywords; the hashtags at the end stay one per line).\n"
            f"3. Playlist: {playlist}\n"
            f"4. {audience} Show more: paid promotion No; altered or synthetic content: No (animated cartoon).\n"
            f"5. Tags: {BOX}/ytmeta/{slug}_tags.txt is comma-separated SEO keywords; add each tag ONE AT A TIME\n"
            "   (type, Enter, check it became a chip), stopping before 500 characters.\n"
            f"6. Video language {p['language']}; Category \"Film and animation\". Save.\n"
            "7. Visibility: Public, published now (no schedule). Save / Publish. Confirm the Shorts list shows it as Public.\n"
            f"Report: the line \"VIDEO_URL https://youtube.com/shorts/{vid}\", then title saved, playlist, tags count, category,\n"
            "audience, visibility as shown, any problems.\n")


def dsh_upload(slug: str) -> str:
    y = _yt()
    t = (paths.CODE / "jobs" / "youtube" / "dsh_upload.md").read_text(encoding="utf-8")
    return t.replace("{{ACCOUNT}}", _yt_account(y).rstrip("\n")).replace("{{CHANNEL_ID}}", y["channel_id"]).replace("{{SLUG}}", slug)


def ig_caption(kit: str) -> str:
    """The Instagram caption from a kit's "## Instagram Reel" block: its text, the channel's share line, and at most 5 hashtags."""
    p = settings.get("posting")
    i = kit.index("## Instagram Reel"); j = kit.index("```", i) + 3; j = kit.index("\n", j) + 1; k = kit.index("```", j)
    lines = kit[j:k].strip("\n").split("\n")
    tags = [t for ln in lines for t in re.findall(r"#[^\s#]+", ln)]
    text = [ln for ln in lines if not re.fullmatch(r"\s*(#[^\s#]+\s*)+", ln) and ln.strip() != "."]
    while text and not text[-1].strip():
        text.pop()
    fixed = list(p["ig_tags"])
    skip = {t.lower() for t in fixed} | {"#reels"}
    keep = (fixed + [t for t in dict.fromkeys(tags) if t.lower() not in skip])[:5]
    return "\n\n".join(x for x in ("\n".join(text), p["ig_share_line"], " ".join(keep)) if x) + "\n"


def ig_task(slug: str, mb: str, secs: str, cover: str, full_mb: str, backup: bool, first_line: str) -> str:
    a, br = settings.get("accounts.instagram"), settings.get("branding")
    titled = br["title"] != "off"
    lang = settings.get("posting.language")
    if backup:
        up = (f"2. Click Create (+) -> Post. Upload {BOX}/{slug}-ig.mp4 ({mb} MB) with the file-upload tool (do not\n"
              "   use the OS file dialog). Your report must contain the line \"UPLOAD backup\".")
    else:
        up = ("2. Click Create (+) -> Post. On the \"Drag photos and videos here\" screen click \"Select from computer\", then run\n"
              f"   `sh xfile.sh {BOX}/{slug}-ig-full.mp4` (the full-quality video, {full_mb} MB). If it prints\n"
              "   NO_DIALOG, click \"Select from computer\" again and rerun it. Wait (sleep 10, screenshot) until the Crop screen\n"
              "   shows the video; the upload can take up to 2 minutes. Never upload the smaller copy in this run. Your report\n"
              "   must contain the line \"UPLOAD full\".")
    t = (paths.CODE / "jobs" / "instagram" / "ig_post_task.md").read_text(encoding="utf-8")
    for k, v in {"DEVICE_ID": settings.get("accounts.browser.device_id"), "HANDLE": a["handle"], "PROFILE_URL": a["profile_url"],
                 "COVER_IS": f"with the {lang} title" if titled else "taken from the film",
                 "FRAME_HINT": f"(the big yellow {lang} title shows there)" if titled else "(a clear picture of the main character)",
                 "SLUG": slug, "MB": mb, "SECS": secs, "COVER": cover, "FIRSTLINE": first_line, "FULLMB": full_mb, "UPLOADSTEP": up}.items():
        t = t.replace("{{" + k + "}}", str(v))
    return t


def kit_path(slug: str) -> str:
    """Where a browser task can read a film's kit. The container sees only the main channel's stories; other kits are copied to its workspace."""
    if paths.is_main():
        return f"/home/agent/stories/{slug}/youtube.md"
    src, dst = paths.STORIES / slug / "youtube.md", paths.WORKSPACE / "kits" / f"{slug}.md"
    dst.parent.mkdir(exist_ok=True)
    if src.is_file():
        dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    return f"{BOX}/kits/{slug}.md"


def hand_note() -> str:
    """The settings line of the post kit the owner gets on Discord for posting by hand."""
    p, y, pin = settings.get("posting"), settings.get("accounts.youtube"), settings.get("accounts.pinterest")
    out = (f"YouTube settings: made for kids = {'Yes' if p['made_for_kids'] else 'No'}; altered/synthetic = No; category Film & Animation; language {p['language']};\n"
           + (f"playlist '{y['playlist']}'." if y.get("playlist") else "no playlist."))
    if settings.platform_state("pinterest") == "on":
        out += f" Pinterest board '{pin['board'].split(' | ')[0]}', link = the YouTube Short."
    return out


def main(args: list[str]) -> int:
    """task yt-find <slug> | yt-details <slug> <video id> | dsh-upload <slug> | ig-caption <kit file>
       | ig <slug> <MB> <seconds> <cover> <full MB> <full|backup> <caption file>     (prints the text)"""
    kind, a = args[0], args[1:]
    if kind == "yt-find":
        print(yt_find(a[0]), end="")
    elif kind == "yt-details":
        print(yt_details(a[0], a[1]), end="")
    elif kind == "dsh-upload":
        print(dsh_upload(a[0]), end="")
    elif kind == "ig-caption":
        print(ig_caption(Path(a[0]).read_text(encoding="utf-8")), end="")
    elif kind == "ig":
        first = Path(a[6]).read_text(encoding="utf-8").split("\n", 1)[0]
        print(ig_task(a[0], a[1], a[2], a[3], a[4], a[5] == "backup", first), end="")
    else:
        raise ValueError(f"unknown task {kind}")
    return 0
