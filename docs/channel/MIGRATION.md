# Migration: movie-maker-job → movie-maker (Phase M)

Owner's decision, 2026-12-12: no more `/root/temp/movie-maker-job`; all channel source is maintained in `/root/temp/movie-maker`.

**Status: CUT OVER on 2026-12-12 at about 02:05.** The data is in `data/channel/`, the three services run `channel/jobs/daily/*`,
and the browser container was NOT restarted or recreated (the extension stays signed in). The old repo `/root/temp/movie-maker-job` is
still there, with no data in it, as the rollback; it has not been renamed. Every move is listed in `data/channel/cutover.log`.
The first real runs after the cutover are the test: 04:00 today, then 12:35 and 19:30; read `data/channel/daily/status.log`.
Do not edit scripts in the old repo: change `channel/` instead.
The Channel tab (plan phases 0-7: settings, AI-model choice, status/pause, stories + schedule, Home Assistant, posting safety, analytics, branding, cleanup) was built on top of this on the same night; see AGENTS.md section 10.

## How the container was handled (no sign-in needed)

The container's `/home/agent/stories` is a Docker bind mount whose source path is stored in the container's config
(`/root/temp/movie-maker-job/stories`). Moving the folder keeps the running mount attached (verified: `docker exec claude-desktop ls
/home/agent/stories` still lists the 63 stories, start time and restart count unchanged). For a restart or a PC reboot, which re-resolve
the stored path, a compat symlink `movie-maker-job/stories -> /root/temp/movie-maker/data/channel/stories` is left in place.
`/opt/claude-desktop/docker-compose.yml` was edited (text only) to the new path, backup `*.bak-20261212-cutover`; it takes effect at the next
recreate. NOTE: the container's compose label points at `/root/desktop/deepseek-harness/ops/browser/claude-desktop/docker-compose.yml`
(another project's copy, with the old path, not edited). **Before the old folder is renamed or removed**, either keep that symlink path alive
or recreate the container at a time the owner can sign in again; until then, a recreate from the harness file would mount an empty folder
at `/home/agent/stories` (posting does not use it: it uses `workspace/`).

## Layout

| Old (movie-maker-job) | New (movie-maker) | Kind |
|---|---|---|
| `check_plan.py config.py generate.py make_film.py make_plates.py render_movie*.py render_batch.sh copy_to_245.sh movie.schema.json example.movie.json comfyui/` | `channel/legacy/` | code |
| `jobs/daily-4am/{run_daily,post_evening,oneoff_done,install_noon_post}.sh`, `story_queue.py check_hook.py check_plan_noenv.py listen_check.py prompt_*.md` | `channel/jobs/daily/` | code |
| `jobs/daily-4am/queue/{common_q,q_parts}.py` | `channel/jobs/daily/` | code |
| `jobs/daily-4am/systemd/*` | `channel/jobs/systemd/` (templates; already point at the new paths) | code |
| `jobs/{instagram,youtube,pinterest,notify,cleanup}/*` scripts | `channel/jobs/<same>/` | code |
| `jobs/youtube/{brand,fonts}` | `channel/jobs/youtube/{brand,fonts}` | code (assets) |
| `CLAUDE.md` / `AGENTS.md` / `docs/runbook/*` | `docs/channel/RULES.md` / `OPERATIONS.md` / `runbook/` | docs |
| `jobs/HANDOFF.md` | `docs/channel/HANDOFF.md` | notebook (tracked) |
| `stories/` | `data/channel/stories/` | data |
| `jobs/daily-4am/queue/NN-slug/` | `data/channel/queue/NN-slug/` | data |
| `jobs/daily-4am/{<date>/,status.log,.lock*}` | `data/channel/daily/` | data |
| `jobs/daily-4am/used_ideas.md` | `data/channel/used_ideas.md` | data |
| `jobs/instagram/{posted.log,ig_queue.txt,STOP,daily.log,post_*.log,enc.*}` | `data/channel/instagram/` | data |
| `jobs/youtube/{uploads*.txt,chrome_queue.log,work/}` (`titles.tsv`, `titles_old.tsv` are code: ported) | `data/channel/youtube/` | data |
| `jobs/pinterest-posted.log`, `jobs/pinterest/{status.log,work/,list.tsv}` | `data/channel/pinterest-posted.log`, `data/channel/pinterest/` | data |
| `jobs/notify/{notify.log,out/}` | `data/channel/notify/` | data |
| `.env` (root-only, has `GEMINI_API_KEY`) | `data/channel/.env` (mode 600) | secret |
| one-off history: `jobs/{batch-*,bench-*,2pass-*,ltx-*,puyal-*,kaakka-*,fix-*,story-*,tamil-review}`, `scratch/`, `jobs/youtube/{tomorrow,tonight,redo_day2,kaakka_details,make_all,thumbs_all,drafts}.sh` | **not ported**; they stay in the retired folder (`movie-maker-job.retired-<date>`) as the archive | archive |

In the ported scripts `CODE` = `/root/temp/movie-maker/channel`, `DATA` = `data/channel` (`CHANNEL_DATA` overrides it, for tests).
In `run_daily.sh`, `post_evening.sh`, `post_ig.sh` and `notify.sh`, `ROOT` is set to `DATA`, so the relative paths
`stories/<slug>` keep working exactly as before (the units' `WorkingDirectory` becomes `data/channel`).

## What changed besides paths

- `channel/legacy/config.py`: reads `data/channel/.env` (falls back to a `.env` next to it); `STORIES_DIR` defaults to
  `data/channel/stories`; `VIDEO_UNLOCK_LORA` always returns empty, whatever the environment says.
- `channel/legacy/render_batch.sh`: the GPU lock defaults to `data/gpu.lock` (movie-maker's worker lock, same `flock`), and the
  batch now **waits** for it (`GPU_LOCK_WAIT`, default 2400 s, below the 45 min stall limit of `run_daily.sh`) instead of failing
  with "another render batch is already running". With one shared lock, a movie-maker project render at 04:00 delays the film;
  it no longer fails the day.
- `story_queue.py`, `common_q.py`, `listen_check.py`, `dry_run_mp4.py`, `add_title.py`, `make_thumb*.py`, `kit_meta.py`,
  `pin_*`: paths only (`channel/paths.py` holds the Python names).
- The prompts (`prompt_*.md`): the working directory, the rules file, `check_plan.py` and `check_hook.py` paths. The long
  `prompt_plan.md` (only used with `STORY_SOURCE=opus`) still mentions old one-off files such as `jobs/2pass-20261121/common.py`;
  those were already stale.

## Tested (2026-12-12, sandbox `CHANNEL_DATA`, read-only symlinks to the real queue and stories)

`story_queue.py list/left` equal to the old output (13 waiting); `DRY_RUN=1 run_daily.sh` (queue pick, `check_plan` ok, hook ok,
ssh to 245 ok); `DRY_RUN=1 post_evening.sh` for the evening slot and `POST_SLOT=noon`; `check_plan_noenv.py`;
`dry_run_mp4.py` (reads 44 hashes on 245, deletes nothing); `common_q` imported through the queue symlink; `bash -n` on every script.
**Not tested:** a real render, a real post, `copy_to_245.sh`, `notify.sh` (Discord), `post_ig.sh`/`pin_*` end to end. The first real
04:00 / 19:30 runs after the cutover are the test: watch `data/channel/daily/status.log`.

## Cutover steps (DONE 2026-12-12; kept as the record and for rollback; they were done in the evening window 20:30-03:30, after `DONE`/`FAILED` of the 19:30 post, with no job running)

Check first: `pgrep -fa 'run_daily|post_evening|post_ig|render_batch|render_movie'` prints nothing; `df -h /`; no one else is editing the old repo.

1. **Baseline check** (did anyone change the old scripts after the port?):
   `cd /root/temp/movie-maker-job && sha256sum -c /root/temp/movie-maker/data/channel/.port-baseline.sha256 2>&1 | grep -v ': OK'`.
   Every line printed is a file changed after the copy: port that change by hand into `channel/` before going on.
   Also `git -C /root/temp/movie-maker-job status --short` (files changed but not committed).
2. **Move the data** (`mv` only, same disk, instant; never copy-then-delete). From `/root/temp/movie-maker-job`:
   ```
   D=/root/temp/movie-maker/data/channel; mkdir -p $D/daily $D/instagram $D/youtube $D/pinterest $D/notify
   mv stories $D/stories
   mv jobs/daily-4am/queue $D/queue
   for f in jobs/daily-4am/20*; do mv "$f" $D/daily/; done
   mv jobs/daily-4am/status.log jobs/daily-4am/used_ideas.md $D/daily/ ; mv $D/daily/used_ideas.md $D/used_ideas.md
   mv jobs/instagram/{posted.log,ig_queue.txt,STOP,daily.log} $D/instagram/ ; mv jobs/instagram/post_*.log jobs/instagram/enc.* $D/instagram/ 2>/dev/null
   mv jobs/youtube/uploads*.txt jobs/youtube/chrome_queue.log jobs/youtube/work $D/youtube/ 2>/dev/null
   mv jobs/pinterest-posted.log $D/ ; mv jobs/pinterest/{status.log,work,list.tsv} $D/pinterest/ 2>/dev/null
   mv jobs/notify/notify.log jobs/notify/out $D/notify/
   cp -p .env $D/.env && chmod 600 $D/.env      # then edit $D/.env: remove GPU_LOCK_FILE and STORIES_DIR lines (defaults are right)
   mv jobs/HANDOFF.md /root/temp/movie-maker/docs/channel/HANDOFF.md   # keep the "NEEDS" sections; add a "merged" log line
   ```
3. **Queue helper symlinks** (the 33 `film.py` files import `common_q` from the queue folder):
   `ln -s /root/temp/movie-maker/channel/jobs/daily/common_q.py $D/queue/common_q.py` (same for `q_parts.py`; the old copies in
   the moved queue folder must go first: `mv $D/queue/common_q.py $D/queue/common_q.py.old-<date>`, same for `q_parts.py`).
4. **Verify before touching systemd**: `python3 channel/jobs/daily/story_queue.py list | tail -3`; `DRY_RUN=1 bash channel/jobs/daily/run_daily.sh`;
   `DAY_OVERRIDE=<yesterday> DRY_RUN=1 bash channel/jobs/daily/post_evening.sh` (it appends two lines to that day's `evening/status.log`: expected).
5. **systemd units** (back up each: `cp -p /etc/systemd/system/hahakids-X.service /etc/systemd/system/hahakids-X.service.bak-<date>`):
   `install -m 644 channel/jobs/systemd/hahakids-{daily-film,evening-post,noon-post}.service /etc/systemd/system/` then
   `systemctl daemon-reload`. Leave the `.timer` files alone. Check: `systemctl cat hahakids-daily-film.service | grep -E 'Working|ExecStart'`.
   Other `hahakids-*` units (ig-daily, yt-*, ltx-*, ...) are one-off history; look with `grep -l movie-maker-job /etc/systemd/system/*` and leave them.
6. **Browser container mount** (DONE WITHOUT recreating it, see "How the container was handled"; the original plan below would have signed the extension out): back up `/opt/claude-desktop/docker-compose.yml`, change the line
   `/root/temp/movie-maker-job/stories:/home/agent/stories:ro` to `/root/temp/movie-maker/data/channel/stories:/home/agent/stories:ro`,
   then `cd /opt/claude-desktop && docker compose up -d --no-build`. After it: `docker exec claude-desktop ls /home/agent/stories | head -3`,
   and ask the owner to check the extension is still connected.
7. **director account** (only if still used): ACLs for `data/channel/{stories,queue,daily}` and `channel/`, and the bind mounts in
   `docs/channel/runbook/environment.md`.
8. **Retire the old folder only after the owner says OK**: `mv /root/temp/movie-maker-job /root/temp/movie-maker-job.retired-<date>`.
   Then `grep -rn movie-maker-job /etc/systemd /opt/claude-desktop/docker-compose.yml /usr/local/sbin 2>/dev/null` must print nothing
   (except `.bak` files). `GIT_DIR`: the old repo keeps its history; its GitHub remote is untouched.
9. **Memories**: update `jobs-repo-split`, `daily-4am-film`, `youtube-upload-route`, `discord-notify-haul`, `gpu-locks-two-pipelines` (paths, one lock).
10. **Next morning**: read `data/channel/daily/status.log`; after the 19:30 run read `data/channel/daily/<date>/evening/status.log`.

## Rollback

Before step 8, deleting nothing: move the compat symlink `movie-maker-job/stories` aside (`mv`), `mv` the data back (the lines of `data/channel/cutover.log`, last to first), put the `.bak-<date>` unit files back, `systemctl daemon-reload`, and put the
container's `docker-compose.yml.bak-<date>` back (`docker compose up -d --no-build`). The old scripts are untouched, so they run again as before.

## Known follow-ups (later phases)

- `channel/legacy/.env` fallback and `data/channel/.env` are replaced by `data/channel/settings.json` + `secrets.json` in Phase 0.
- The unit templates in `channel/jobs/systemd/` are written by `channel/timers.py` from Phase 3.
- `post_after_yt.sh`, `ig_daily.sh`, `chrome_queue.sh`, `pin_followup.sh`, `make_thumb_wide.py` are ported for completeness (one-off or unused
  by the daily jobs); they were only path-patched, not run.
