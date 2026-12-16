# Posting by browser: extension mode and X control

All posting (Instagram, YouTube Studio, Pinterest) happens in the Chrome inside the Docker container `claude-desktop`, which is
already signed in to the channel's accounts. Never sign in for the owner: no passwords, no CAPTCHAs (hand those to the owner).
Files live in `/opt/claude-desktop/workspace/` on the host = `/home/agent/workspace/` in the container (owner uid 1000).

## Two modes

| Mode | How | When |
|---|---|---|
| `ext` (default) | headless `claude --chrome -p ... --allowedTools 'mcp__claude-in-chrome__*,Read'` inside the container, using the Claude-in-Chrome extension | extension connected |
| `x` (X control) | `workspace/xcontrol_run.sh`: container Claude with Bash+Read only, `x_control.md` put in front of the task; it drives Chrome with screenshots, mouse and keyboard through helper scripts | extension signed out / not connected (the owner's preference: "if no browser is connected, use x control") |

`post_evening.sh` picks the mode itself (it tests the extension 6 times, then sets `CHROME_MODE=x`). By hand, set `CHROME_MODE=x|ext`
in the environment of `channel/jobs/youtube/chrome_run.sh`. The extension is connected to TWO browsers on the owner's Claude account (this
container's Linux Chrome and the owner's own Windows PC): every task prompt must tell the extension to select the Linux one
(copy the paragraph from `preflight_login.md`) and never to use the Windows browser.

## Run a task by hand

```
# 1. write the task text (what to do + the exact report format you want) to the workspace
cp mytask.md /opt/claude-desktop/workspace/mytask.md && chown 1000:1000 /opt/claude-desktop/workspace/mytask.md
# 2. X mode only: make Chrome ready (1600x900, maximised); expect OK
docker exec claude-desktop sh /home/agent/workspace/x_prep.sh
# 3. run it (timeout in seconds; default 3600); it waits while another browser task runs; on a Claude usage limit it retries every 15 min
CHROME_MODE=x bash /root/temp/movie-maker/jobs/youtube/chrome_run.sh mytask 1500
# 4. read the report; X screenshots are in workspace/xs/
cat /opt/claude-desktop/workspace/mytask.out
```
Only one browser task at a time. As `director`, step 3 can be run as `docker exec claude-desktop sh /home/agent/workspace/xcontrol_run.sh mytask 3000 claude-sonnet-5-5`
(workspace files are not writable by director directly; write them with `docker exec -i claude-desktop sh -c 'cat > /home/agent/workspace/mytask.md'`).

**Read-only login check** (run before posting by hand, or when a post fails): `bash channel/jobs/youtube/chrome_run.sh preflight_login`, then
`cat /opt/claude-desktop/workspace/preflight_login.out` -> three lines `INSTAGRAM|YOUTUBE|PINTEREST OK|NOT ...`.

## The X helpers (`/home/agent/workspace`, documented in `x_control.md`)

`xshot.sh <name>` screenshot to `xs/<name>.png` (1280x720; clicks are scaled to the real 1600x900 screen) · `xclick.sh x y [2]` ·
`xscroll.sh x y up|down [n]` · `xkey.sh keys...` · `xgo.sh <url>` · `xtype.sh "<text>"` (clipboard; Tamil and emoji fine) ·
`paste.sh <file>` replaces the focused field with the file's text · `addtags.sh <file>` · `xfile.sh <full path>` fills the OS
"Open File" dialog (click the site's upload button first; prints OK or NO_DIALOG; **no 10 MB limit**) · `up_one_v2.sh <slug>` YouTube
upload by xdotool, prints `<slug> <url>` or `FAILED (...)` and saves `up_<slug>.png`.
Working method: screenshot, one action, screenshot to verify, repeat; wait for uploads with `sleep`; after a power-off close
Chrome's "Restore pages?" bubble with its x (do not Restore). Verify every field before saving.

## Instagram (`channel/jobs/instagram/post_ig.sh <slug>`)

1. Builds `<slug>-ig-full.mp4` (about 8-10 Mbps, crf 18) and a backup `<slug>-ig.mp4` (< 10 MB, two-pass) plus `<slug>-caption.txt`
   in the workspace. Caption = the `## Instagram Reel` code block of `youtube.md` (hashtag-only lines dropped), plus a save/share line
   for parents, 5 hashtags beginning `#hahakidstamil`.
2. Task `ig_post_<slug>` in X mode uploads the FULL-quality file through `xfile.sh`; cover = `yt/<slug>_thumb.jpg`; crop "Original";
   no music, filters, trims or tags; it must do a duplicate check on the profile first and report `ALREADY_POSTED` if the film is there.
3. If that gives no reel link and no `ALREADY_POSTED`, it posts the < 10 MB copy through the extension (`ig_post_<slug>_b`).
4. A reel link looks like `https://www.instagram.com/hahakidstamil/reel/<id>/` or `https://www.instagram.com/reel/<id>/` (both
   accepted since 6 Dec); `ALREADY_POSTED` reports a `/p/<id>/` link. The result is appended to `data/channel/instagram/posted.log`.
5. The full-quality copy is deleted from the workspace once posting is confirmed (the script does this; do not delete it yourself otherwise).

## YouTube (Shorts)

`channel/jobs/youtube/kit_meta.py <slug>` writes `ytmeta/<slug>_{title,desc,tags}.txt`; `add_title.py` burns the Tamil hook and the logo into `yt/<slug>.mp4`;
`make_thumb.py` makes the thumbnail (Studio cannot set a custom thumbnail for Shorts on the web). `up_one_v2.sh <slug>` uploads as Private and
prints the URL (the link appears only after processing starts; it polls up to 3 minutes); then the task `yt_evening_<slug>` sets title, description,
playlist, made-for-kids ("yes", comments off), tags, category Film & Animation, language Tamil, and publishes Public.
Records: `data/channel/youtube/uploads_ok.txt` (`<date> <slug> https://youtube.com/shorts/<id>`), upload log `channel/jobs/youtube/uploads*.txt`.
Channel is **Haha Kids Tamil** (id `UCN0njnnMnQq1dzaCwpz2Axg`), not the English "Haha Kids" on the same Google account.
The daily-upload limit and custom thumbnails need "advanced features" verification that only the owner can do.

## Pinterest

Rule: every Pin must send viewers to the YouTube video. Short -> a teaser video Pin (first ~15 s + a 3 s end card with a red "watch on YouTube"
button, text in **Tamil script only**: the font has no Latin letters or emoji), title "<title> | Full Story on YouTube", description opens with the
watch-on-YouTube call and the link, destination link = the YouTube Short. Tools: `channel/jobs/pinterest/pin_prepare.py <slug> <ytid> short`,
`pin_run.sh <task> <rows.tsv>`, `pin_backfill.sh` (every public video not yet pinned). Board "Tamil Kids Stories" on the owner's account.
Record: `data/channel/pinterest-posted.log`, status `channel/jobs/pinterest/status.log`. Shell loops that call ffmpeg or other readers need `< /dev/null`.

## Rules that apply to every browser task

Nothing is posted that is not the day's film; no comments, likes, follows, DMs or edits to other posts; never solve a human check; never read or paste
access tokens; verify duplicate-before-post; keep tabs you opened closed at the end.
