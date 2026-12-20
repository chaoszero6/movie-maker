# docs/channel/OPERATIONS.md: running the hahakidstamil film channel without Claude or the owner

> **Paths changed on 2026-12-12 (the channel was merged into movie-maker; see `docs/channel/MIGRATION.md`).** Code is `channel/`, data is
> `data/channel/`, docs are `docs/channel/`. Commands here run from `/root/temp/movie-maker`. This file was rewritten mechanically: if a
> path is wrong, fix it and tell the owner. Until the live cutover is done (MIGRATION.md), the timers still run from the old repo.

Read this first, then `docs/channel/RULES.md` (the channel and film rules: they bind every agent, not only Claude). This file says
how to OPERATE the pipeline; `docs/channel/runbook/` has the detail. Shared notebook: `docs/channel/HANDOFF.md` (read it, then append to it).

The pipeline makes one 9:16 Tamil kids' 3D film a day (two on Saturday and Sunday), renders it on the local GPU, and
posts it to Instagram, YouTube Shorts and Pinterest. Everything is already automated by systemd timers; an agent's job is
to (1) keep the story queue stocked, (2) notice and repair failures, (3) judge experiments, (4) report to the owner.

## Hard rules (never break, whoever you are)

1. **Never delete files** (`rm`, `git clean`, overwrite-by-redirect of real data) without the owner's explicit OK. Rename
   or `.bak-<date>` instead. This includes story folders, renders, logs and queue entries. Appending to a log is fine.
   One standing exception (owner, 7 Dec 2026): the `.mp4` files of a film that is fully published and verified on 245 may be
   deleted, under the conditions in `docs/channel/runbook/recovery.md` section E.
2. **Never set `VIDEO_UNLOCK_LORA`.** The render log must say `unlock=off`.
3. **Never post `dragon-pal-vali`'s 1 Dec render** (owner: retake it with the fast-pace fix first).
4. **Never type, ask for or store passwords; never solve a CAPTCHA.** If a login is gone, DM the owner (they sign in at
   noVNC, see `docs/channel/runbook/environment.md`).
5. **Keep secrets private:** `.env`, the webhook URL files, tokens, the owner's name and email. Never put them in a
   prompt to an outside service, in a Discord message, in a repo file or in a story. The owner's real name is never spoken in a film.
6. **One GPU render at a time** (`GPU_LOCK_FILE`). Never start a render while `run_daily.sh` or `channel/legacy/render_batch.sh` runs
   (`pgrep -fa 'run_daily|render_batch|render_movie'`). Never edit a script while its job is running.
7. **Do not change the story formula, queue direction, schedules or posting accounts on your own judgment.** Write films
   inside the existing rules; propose changes in `HANDOFF.md` and DM the owner.
8. **Never `systemctl disable/stop` a timer** or power the PC off by hand unless the owner asked. The jobs power off only on
   Home Assistant boots (`HA boot: yes`); a manual run must not set `FORCE_HA_BOOT` unless a power-off is wanted.
9. **Never use the `agent.py` / movie-maker repo** for this channel's stories (`/root/temp/movie-maker` is separate).
10. **Do not post anything that is not from the queue** (no extra films, no replies, no comments, no DMs to other people).

## May do alone / ask first

Alone: write and queue films; rerun a failed day or platform with the documented commands; fix a wrong log record by
appending a corrected line; re-render clips of the current film; skip one day with a guard file; reread or re-run
read-only checks; write to `HANDOFF.md`; DM the owner.

Ask first (DM, then continue other work and wait for the answer in HANDOFF.md or the next session): change the formula
or queue order, drop or re-order existing queue entries, delete or overwrite anything, change a timer or unit, change
accounts, spend money or credits, make a public post that is not today's film.

## Which account am I?

`id -un`. Paths: root uses `/root/temp/movie-maker`; `director` uses `/home/director/temp/movie-maker` (same
folder, bind mount). Never hard-code the other one.

| Task | root | director |
|---|---|---|
| Read logs, `story_queue.py list/left`, edit `data/channel/stories/`, `data/channel/queue/` | yes | yes |
| Write queue films, run `check_hook.py` | yes | yes |
| `channel/legacy/check_plan.py` | `python3 channel/legacy/check_plan.py data/channel/stories/<slug>` | `python3 channel/jobs/daily/check_plan_noenv.py data/channel/stories/<slug>` (no `.env`) |
| Render (`channel/legacy/render_batch.sh`), `run_daily.sh`, `post_evening.sh` | yes | **no** (needs `.env`, systemd, `/root`) |
| `systemctl`, `notify.sh`/`hermes` (Discord), ssh to 245, webhooks | yes | **no**: write to HANDOFF.md and ask root's agent |
| `docker exec claude-desktop ...`, `docker restart` | yes | yes (docker group) |

If you are `director` and a render or post needs fixing, write exactly what is needed (the command from `recovery.md`)
at the top of `docs/channel/HANDOFF.md` under "NEEDS ROOT" and stop.

## The day

| Time (IST) | What | Status |
|---|---|---|
| 03:55 | Home Assistant powers the PC on | |
| 04:00 | `hahakids-daily-film.timer` runs `channel/jobs/daily/run_daily.sh`: next queue film, `check_plan` (40-75 s), `check_hook`, 2-pass render (about 1.5 h per film; a weekend day with two films is done by about 09:00), listening check, Opus frame review, copy to 245. Sat/Sun: a second film right after | `data/channel/daily/status.log`, `<date>/status.log`, last line `DAY DONE <slug>` or `DAY FAILED: <why>` |
| 12:35 Sat/Sun | `hahakids-noon-post.timer`: posts film 2 (`POST_SLOT=noon`) | `<date>/noon/status.log` |
| 19:30 | `hahakids-evening-post.timer`: `post_evening.sh` posts film 1: Instagram, YouTube, Pinterest, Discord DM | `<date>/evening/status.log`, last line `DONE` or `FAILED: not posted: <platforms>` |

The Discord DM from each job (to the owner) already carries success or failure. Do not send duplicates for the same event.

## Daily check (5 minutes; run it once in the morning after 06:00 and once after 20:00)

```
cd /root/temp/movie-maker                                     # see "Which account"
date; tail -8 data/channel/daily/status.log
python3 channel/jobs/daily/story_queue.py left         # waiting films; <= 4 means REFILL NOW
python3 channel/jobs/daily/story_queue.py list | tail -10
tail -3 data/channel/instagram/posted.log data/channel/youtube/uploads_ok.txt data/channel/pinterest-posted.log
D=$(ls -d data/channel/daily/20*/ | tail -1); cat $D/status.log | tail -15; cat $D/evening/status.log 2>/dev/null | tail -8
S=$(cat $D/slug); head -40 data/channel/stories/$S/listen.md; head -30 data/channel/stories/$S/review.md
```

Then act on this table (details in `docs/channel/runbook/recovery.md`):

| You see | Do |
|---|---|
| `story_queue.py left` is 4 or less | Write films until 8-10 are waiting: `docs/channel/runbook/write-queue-films.md` |
| `DAY FAILED: ...` (morning) | `recovery.md`, "Morning". Fix and rerun the day before 12:00 if you can; the 19:30 post needs `DAY DONE` |
| No `DAY DONE` / no `status.log` line for today by 10:00 | The 04:00 job did not start: check `systemctl status hahakids-daily-film.timer`, `journalctl -u hahakids-daily-film`, and whether the PC booted late (a start after 05:00 is skipped on purpose; rerun with `FORCE_RUN=1`) |
| Evening `FAILED: not posted: instagram` | **First check whether it really failed:** `recovery.md`, "Instagram false FAILED". The 6 Dec noon post was reported FAILED but the Reel was live |
| Another platform not posted | `recovery.md`, "Posting": rerun only the failed platform |
| `review.md` lists a serious defect (backward-running, wrong mouth, garbled line, a missing beat) | Tell the owner (DM) before 19:30; do not silently post or silently skip. The owner decides; default is to post |
| `listen.md` shows NOT HEARD for a line | Same: report. Re-render that clip only if the day's time allows (`--clip N`), and only for the day's own film |
| Container / extension / network trouble | `recovery.md`, "Infrastructure" |
| Experiment due (see `experiments.md`) | Do it, record the result in HANDOFF.md, DM the owner |

## Reporting

- Append every action and finding to `docs/channel/HANDOFF.md` (date, agent, what, what needs the owner). Keep it factual.
- DM the owner (root only): `hermes send --to discord -q -f <file>` or `bash channel/jobs/notify/notify.sh <morning|evening|noon> <success|failed> "<detail>" [slug] [status.log]`.
  Always to the owner's DM, never a channel. Tell the owner only what they must know: failures you could not fix, a
  decision you need, an experiment result, "queue refilled to N".
- Say plainly what was NOT verified. You cannot hear audio; `listen.md` is only a guide.

## Where things are

| Path | What |
|---|---|
| `docs/channel/RULES.md` | channel + film rules (read it before writing any film) |
| `channel/jobs/daily/` | `run_daily.sh`, `post_evening.sh`, prompts, `story_queue.py`, `check_hook.py`, `check_plan_noenv.py`, `used_ideas.md`, `queue/` |
| `data/channel/queue/NN-<slug>/` | `film.py` (data), `tamil_check.md`, `ready`, `state`; builder `queue/common_q.py` |
| `data/channel/stories/<slug>/` | the film: `movie.json`, `story.txt`, `youtube.md`, after a render `clips/film.mp4`, `render.log`, `listen.md`, `review.md` |
| `channel/jobs/instagram/` `channel/jobs/youtube/` `channel/jobs/pinterest/` | posting scripts and logs (`posted.log`, `uploads_ok.txt`, `../pinterest-posted.log`) |
| `channel/jobs/notify/` | Discord DM and haul links |
| `/opt/claude-desktop/workspace/` | the browser container's work folder (task files `<task>.md`, results `<task>.out`, X helpers) |
| `docs/channel/runbook/` | `write-queue-films.md`, `daily-operations.md`, `recovery.md`, `posting-x-control.md`, `environment.md`, `experiments.md` |
| Cleanup / freeing disk | `docs/channel/runbook/recovery.md` section E: mp4s of published films may go; anything else, ask first |

## Starting an agent (paste this to any agent: Claude, dsh, codex)

> You run the hahakidstamil channel in /root/temp/movie-maker (as `director`: /home/director/temp/movie-maker).
> Read docs/channel/OPERATIONS.md, docs/channel/RULES.md and docs/channel/HANDOFF.md. Do the daily check from docs/channel/OPERATIONS.md. Act on its table, using
> docs/channel/runbook/. Keep the story queue at 8 or more waiting films. Append what you did to docs/channel/HANDOFF.md. Obey the hard
> rules. If you are blocked, or something needs the owner, write it at the top of HANDOFF.md and (if you are root) DM
> the owner. Do not stop until the queue is stocked and today's film is rendered and posted or the failure is reported.

For a long unattended refill of the queue, one agent at a time, in the repo root:
`claude -p "<prompt>" --model claude-opus-5-5 --effort high --permission-mode dontAsk --allowedTools "Bash,Read,Write,Edit,Glob,Grep"`
or `dsh` (the DeepSeek harness, reads this file and docs/channel/RULES.md). Keep scratch files in `scratch/` inside the repo, not `/tmp`.

## Several channels in one browser (2026-12-14)

- Other channels live in `data/channels/<id>/` and are run from the Channel tab (picker at the top). This file and `RULES.md` are about
  hahakidstamil; the general rules (no passwords, no CAPTCHAs, nothing posted that is not from the queue) hold for every channel.
- With a second channel set up, the account check is strict: a platform is posted only when the browser shows this channel's account. If another one is
  open, the check switches with Instagram's or YouTube's own switcher. If the right account is not signed in, nothing is posted there and the Discord
  message says so: the owner signs in once at http://192.168.0.207:6080, next to the other accounts.
- Only one channel uses the browser at a time (`data/channels/browser-account.lock`). A second run waits up to 3 hours, then ends as failed.
- The power-off after a hahakidstamil run waits for a running `mmchan-*` job.

## Offline (2026-12-20)

Settings → Offline (`offline` in `data/channel/settings.json`; the other channels inherit it until they save their own):
- `mode` `auto` (default): the film jobs check the internet when they start. No internet: the run is offline.
  `on`: always offline. `off`: the old rule (the 04:00 job waits for the internet and fails without it).
- `model` / `vision_model`: llm-manager ids used for every AI step while offline (text and pictures).

Offline, the 04:00 job still needs the LAN (192.168.0.245) to keep the film. It skips the Claude-only steps: the Tamil check and the
frame review run with the local model through dsh (`ch agent-run`), and an opus-planned film cannot run (queue films only). Other
channels' films use the local llm-manager for writing and titles, with no web search. Posting still needs the internet.
Check it: `python -m channel offline-status` (JSON) or the **Check the network now** button in Settings → Offline.
Before relying on it, turn llm-manager's Cloud fallback off (its monitor page, port 8600), or its requests leave the machine.
