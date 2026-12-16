#!/usr/bin/env python3
"""kit_meta.py <slug> : write the upload texts from stories/<slug>/youtube.md into
/opt/claude-desktop/workspace/ytmeta/<slug>_{title,desc,tags}.txt (title = option 1; tags trimmed to YouTube's 500)."""
import os, re, sys
slug = sys.argv[1]
kit = open(f"{__import__('os').environ.get('CHANNEL_DATA') or '/root/temp/movie-maker/data/channel'}/stories/{slug}/youtube.md", encoding="utf-8").read()
def block_after(heading):
    i = kit.find("#" + heading)  # matches "### X" and "## X"
    if i < 0:
        i = kit.index(heading.lstrip("# "))
    m = re.search(r"```\n(.*?)\n```", kit[i:], re.S)
    return m.group(1).strip()
title = re.search(r"^1\. `(.*?)`", kit, re.M).group(1).strip()
if len(title) > 100:  # YouTube's limit: drop the English middle part ("| English name |")
    parts = [p.strip() for p in title.split("|")]
    title = " | ".join([parts[0]] + parts[2:]) if len(parts) > 2 else title[:100]
desc = block_after("## Description")
tags = block_after("## Tags (the Tags field") if "Tags (the Tags field" in kit else block_after("## Tags (")
out, total = [], 0
for t in tags.split(","):
    t = t.strip()
    cost = len(t) + (2 if " " in t else 0) + (1 if out else 0)
    if t and total + cost <= 480:
        out.append(t); total += cost
d = "/opt/claude-desktop/workspace/ytmeta"
os.makedirs(d, exist_ok=True)
for name, val in (("title", title), ("desc", desc), ("tags", ",".join(out))):
    p = f"{d}/{slug}_{name}.txt"
    open(p, "w", encoding="utf-8").write(val)
    os.chown(p, 1000, 1000)
print(f"title {len(title)} chars, desc {len(desc)} chars, tags {len(out)} ({total} chars)")
assert len(title) <= 100 and len(desc) <= 5000
