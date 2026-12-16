# Recovery: symptom -> cause -> commands

Read `daily-operations.md` first for the names. Root runs the commands below unless it says "director can". Never delete a
file to recover: rename (`mv x x.first-run`) or append. Always check `pgrep -fa 'run_daily|post_evening|post_ig|render_batch|render_movie'`
first: if something is still running, wait for it (never edit a script or start a second render while it runs).
Log what you did in `docs/channel/HANDOFF.md`.

## A. The morning film (04:00)

**Find out why:** `tail -30 data/channel/daily/<date>/status.log`, `tail -40 data/channel/daily/<date>/run.log`,
`tail -40 data/channel/stories/<slug>/render.log` (slug in `data/channel/daily/<date>/slug`).

| Symptom | Cause / action |
|---|---|
| No `<date>/status.log` at all | The timer did not fire or the PC booted late. `systemctl list-timers hahakids-daily-film`, `journalctl -u hahakids-daily-film -n 40`. Late (after 05:00) starts are skipped on purpose. Run the day by hand (whole-day rerun below) |
| `network not ready` | Router/internet down. Wait and rerun the whole day once the network is back |
| `story queue is empty` | Write films now (`write-queue-films.md`), then rerun the day. The entries must show `waiting` in `story_queue.py list` |
| `5 entries in a row did not validate` / `story queue: <entry> rejected (<why>)` | A queued film failed `check_plan` (40-75 s), `check_hook` or the plan. Fix the data in that film's `film.py` (a rejected entry stays rejected: write the corrected film as a NEW entry with a new number), rerun the day |
| `render stalled` / `render exited N` | `tail -60 data/channel/stories/<slug>/render.log`. Out-of-memory or a ComfyUI crash: `systemctl restart comfyui.service`, then re-render: `RENDERER=2pass PLAN_MAX_FRAMES=243 VIDEO_UNLOCK_LORA= bash channel/legacy/render_batch.sh data/channel/stories/<slug> --from N` (N = first clip without a good file; it skips finished clips). `--clip N` re-renders one clip; `--only assemble` re-stitches. It detaches and logs to `render.log`; wait for `=== batch end (exit 0) ===` |
| `unlock=on` | **Never post.** Fix `.env`/`config.py` so `VIDEO_UNLOCK_LORA` is empty and re-render the film. DM the owner |
| `copy to 245 failed` | 245 down or disk full: `ping 192.168.0.245`; retry `bash channel/legacy/copy_to_245.sh <slug>`. The post does not need 245; log it and continue |
| `second film failed` (weekend) | Film 1 still posts at 19:30. Rerun film 2 only (below) before 12:35 if possible; otherwise it is simply late (the noon post will fail "no finished film") |
| Claude usage-limit lines | Waits and retries by itself (up to 6 h). `credits_required` is fatal: DM the owner |

**Whole-day rerun** (root; it keeps good plates and clips, so only unfinished work is redone):
```
cd /root/temp/movie-maker
D=data/channel/daily/<date>
mv $D/started $D/started.first-run; mv $D/finished $D/finished.first-run 2>/dev/null
echo "$(date '+%F %T') RERUN by hand (<agent>): <why>" >> $D/status.log
FORCE_RUN=1 bash channel/jobs/daily/run_daily.sh          # add FORCE_HA_BOOT=1 only if the PC should power off afterwards
```
An entry marked `failed` stays `waiting` until it has two failures, so it is picked again. Run long jobs detached so they
survive the session: `systemd-run --unit=hahakids-daily-film-rerun --setenv=FORCE_RUN=1 bash /root/temp/movie-maker/channel/jobs/daily/run_daily.sh`
(transient units vanish on power-off: that is acceptable for a rerun).

**Weekend film 2 only:** `FILM2=1 FORCE_RUN=1 JOB_OVERRIDE=/root/temp/movie-maker/data/channel/daily/<date>/film2 bash channel/jobs/daily/run_daily.sh`
(no Discord DM, no power-off).

**Finish by hand after a manual render** (so that `post_evening.sh` accepts the day):
1. `ls data/channel/stories/<slug>/clips/film.mp4`; probe duration and audio (`daily-operations.md`).
2. `python3 channel/jobs/daily/listen_check.py data/channel/stories/<slug>`
3. review: `claude -p "$(cat data/channel/daily/<date>/prompt_review.md)" --model claude-opus-5-5 --effort high --permission-mode dontAsk --allowedTools "Bash,Read,Write,Edit,Glob,Grep"`
4. `bash channel/legacy/copy_to_245.sh <slug>`
5. `python3 channel/jobs/daily/story_queue.py done <entry>`  (entry in `<date>/queue_entry`)
6. `echo "$(date '+%F %T') DAY DONE <slug>" >> data/channel/daily/<date>/status.log` and make sure `<date>/slug` contains the slug.

**Review or listening check shows a problem:** a missing line, garbled word, wrong mouth, backward-running, broken anatomy.
Re-render just that clip if there are at least 2 h before posting: edit that clip's prompt in `data/channel/stories/<slug>/movie.json`
(not the queue's `film.py`; the stories folder is the live copy), then `bash channel/legacy/render_batch.sh data/channel/stories/<slug> --from N`. If it is
too late, post as is and DM the owner what the defect was.

## B. Posting (12:35 and 19:30)

**Find out why:** `<date>/evening/status.log` (noon: `<date>/noon/status.log`), `<date>/evening/run.log`, `<date>/evening/ig.log`,
`data/channel/youtube/chrome_queue.log`, `/opt/claude-desktop/workspace/<task>.out` (tasks: `ig_post_<slug>`, `ig_post_<slug>_b`, `yt_find_<slug>`,
`yt_evening_<slug>`, `pin_evening_<slug>`), screenshots in `/opt/claude-desktop/workspace/xs/` and `up_<slug>.png`.

### Instagram "FAILED" may be a false alarm (happened 6 Dec noon)
The Reel was live; the script did not recognise the link. Check BEFORE any retry (a retry makes a duplicate):
```
tail -30 data/channel/daily/<date>/<evening|noon>/ig.log
grep -o 'https://www.instagram.com/[^ )]*' /opt/claude-desktop/workspace/ig_post_<slug>.out /opt/claude-desktop/workspace/ig_post_<slug>.full.out 2>/dev/null
tail -5 data/channel/instagram/posted.log
```
If a `reel` or `p` link for this film appears (or `ALREADY_POSTED`, or the log says the post count went up), it **is posted**. Then:
```
echo "$(date '+%F %T') <slug> <url> (link added by hand: false FAILED)" >> data/channel/instagram/posted.log
```
That line makes `post_evening.sh` skip Instagram on a rerun. `post_ig.sh` also exits at once if `" <slug> "` appears in `posted.log`
(an `already-on-profile` line counts), so an `already-on-profile` line is NOT a failure record: it means "found on the profile".
(The pattern bug was fixed 6 Dec; the old check only matched `/<username>/reel/<id>`. It now accepts `/reel/<id>` and `/p/<id>`.)
To verify visually, run the read-only login/profile check (`posting-x-control.md`) or ask the owner.

### A real failure: rerun only what failed
Platforms with a recorded URL are skipped automatically, so rerun the whole script (root; this is the 5 Dec noon precedent,
`channel/jobs/daily/2026-12-05/rerun_noon.sh`):
```
cd /root/temp/movie-maker
N=data/channel/daily/<date>/noon                      # or .../evening
pgrep -fa 'post_evening|post_ig' && echo "STOP: a post is running"          # must print nothing
mv $N/started $N/started.first-run; mv $N/finished $N/finished.first-run
echo "$(date '+%F %T') RERUN by hand (<agent>): <why>" >> $N/status.log
POST_SLOT=noon FORCE_RUN=1 bash channel/jobs/daily/post_evening.sh               # evening: omit POST_SLOT=noon
```
Leave `FORCE_HA_BOOT` unset (else the PC powers off). Do not rerun inside the 19:15-19:40 window if the real 19:30 run has not
finished: wait for `<date>/evening/finished` and for the lock (`flock channel/jobs/daily/.lock-evening true`).

- **Instagram truly not posted** (no link anywhere, post count unchanged): rerun as above. If `posted.log` already holds a
  `<slug> already-on-profile` line, `post_ig.sh` exits at once and nothing will post: check the profile first (it may really be
  there); if it is not, tell the owner and ask before changing `posted.log` (that edit removes a record, so it needs their OK;
  a copy `posted.log.bak-<date>` first).
- **YouTube: "no link copied" / FAILED:** normal; `post_evening.sh` has Claude find the newest draft titled with the slug. If it
  still fails, rerun with `SKIP_UPLOAD=1` after checking Studio has exactly one draft or video for this slug (the owner's
  channel: Haha Kids Tamil, id `UCN0njnnMnQq1dzaCwpz2Axg`, Studio at `https://studio.youtube.com/channel/UCN0njnnMnQq1dzaCwpz2Axg`).
  "You don't have permission" in Studio = wrong channel: avatar menu -> Switch account -> Haha Kids Tamil.
- **Pinterest:** needs the YouTube link first (`pin_prepare.py` exits 1 if the video is not public). Rerun the script; the Pin row is in `<EV>/pin_row.tsv`.
- **All three failed:** probably the browser (section C). The Discord DM already carries haul links so the owner can post by hand: say so in HANDOFF.md.
- Late posting is better than none, but never post a film twice, and never post a film other than the day's.

## C. Infrastructure

| Symptom | Fix |
|---|---|
| `docker ps` shows `claude-desktop` restarting / "Temporary failure in name resolution" | `docker restart claude-desktop` first. Only if that fails: `cd /opt/claude-desktop && docker compose up -d --force-recreate --no-build` (recreating can sign the extension out; volumes keep logins). After a recreate, `docker exec -u root claude-desktop sh -c 'apt-get update && apt-get install -y xclip'` |
| `extension check` fails 6 times | `post_evening.sh` falls back to X control by itself ("via X control"). The extension is probably signed out; the owner signs in via noVNC (`environment.md`). Tell them; do not try to sign in |
| X mode `x_prep.sh` prints `NO_CHROME` | Chrome is not running in the container: `docker exec -u agent claude-desktop sh /home/agent/workspace/x_prep.sh`; if still no, `docker restart claude-desktop`, wait 2 min |
| Chrome signed out of Instagram/YouTube/Pinterest | Cannot be fixed by an agent (no passwords, no CAPTCHAs). DM the owner with the platform name; post nothing for that platform |
| `comfyui.service` down | `systemctl restart comfyui.service` (root) before re-rendering |
| `rtk` / `claude` not found | `export PATH=/root/.local/bin:/usr/local/bin:$PATH` |
| Claude "usage limit" in a posting task | `chrome_run.sh` retries every 15 min by itself |
| Discord DM fails | `notify.sh` retries 3 times and never fails the caller; check `data/channel/notify/notify.log`. The owner will not hear: write it at the top of HANDOFF.md |
| Disk full | `df -h /root /storage 2>/dev/null`; ask the owner what to free (never delete renders yourself) |

## D. Pause / resume

- Skip one day or one post: `touch data/channel/daily/<date>/started` (film) or `<date>/evening/started` / `<date>/noon/started` (post);
  tell the owner. Remove it by renaming, not deleting (`mv started started.skipped`).
- The owner paused the 04:00 timer once before (`systemctl disable --now hahakids-daily-film.timer`); do not do this yourself.
  To resume when the owner says so: `systemctl enable --now hahakids-daily-film.timer`.

## E. Cleanup (freeing disk, tidying old files)

**Standing OK from the owner (7 Dec 2026): once a film is published, its `.mp4` files are not needed and may be deleted.**
This is the ONLY standing permission; everything else still needs a fresh yes (hard rule 1 in `docs/channel/OPERATIONS.md`).

A film's `.mp4` files may be deleted when ALL of these hold:

- the film is posted on every platform: its slug is in `data/channel/instagram/posted.log`, `data/channel/youtube/uploads_ok.txt` and
  `data/channel/pinterest-posted.log` (a platform the owner skipped on purpose counts; check `HANDOFF.md`);
- the finished `film.mp4` is on 245 and checksum-verified (`/storage/ChaosWares2/Videos/tamil-stories/<slug>/`, `copy_to_245`);
- it is not `dragon-pal-vali`, not an experiment still being judged (`experiments.md`), and no render, post or retake of it is running or planned.

What goes: `data/channel/stories/<slug>/clips/clip_*.mp4`, `data/channel/stories/<slug>/clips/film.mp4` and any other `*.mp4` or `*-ig*.mp4` copy of that
film in `data/channel/stories/<slug>/`, `jobs/**` and `/opt/claude-desktop/workspace/`. Delete by exact path, never with a wide glob over `data/channel/stories/`.

What stays: `movie.json`, `story.txt`, `youtube.md`, `render.log`, `listen.md`, `review.md`, `refs/` and plates (a retake or
`--from N` re-render needs them, and they are small), the thumbnail images, all logs and guard files (`posted.log`,
`uploads_ok.txt`, `started`, `ready`, `state`), and `.env`.

**Check first with the dry run (read-only, it deletes nothing):** `python3 channel/jobs/cleanup/dry_run_mp4.py --paths <file>` as root. It tests
every condition above (the three logs, the sha256 of `film.mp4` against 245, age, protected films, running jobs), prints ELIGIBLE or
keep with the reason per film, and writes the exact eligible paths to `<file>`. Delete only paths from that file. As `director` it
cannot reach 245, so nothing shows as eligible. To waive a platform the owner skipped on purpose: `--waive pinterest`.
Edit its `PROTECTED` list when an experiment is judged.

After deleting, append to `HANDOFF.md`: slug, files removed, space freed (`df -h /root`). If any condition is unclear, do not delete.

**Anything else** (old `.bak` files, `scratch/`, story folders, queue entries, other media): measure with `du -sh`, list
candidates with size and reason in `HANDOFF.md` (root also DMs the owner), and delete only the exact paths the owner
approves. A general "free some space" is not a yes for each candidate.
