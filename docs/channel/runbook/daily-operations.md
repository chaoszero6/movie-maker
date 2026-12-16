# Daily operations: what runs, what it writes, how to read it

Repo root: root `/root/temp/movie-maker`, director `/home/director/temp/movie-maker`. `<date>` = `YYYY-MM-DD`.

## Timers (all run as root, in `/etc/systemd/system`; copies in `channel/jobs/daily/systemd/`)

| Timer | When (IST) | Runs |
|---|---|---|
| `hahakids-daily-film.timer` | daily 04:00, Persistent | `channel/jobs/daily/run_daily.sh` |
| `hahakids-noon-post.timer` | Sat, Sun 12:35, Persistent | `post_evening.sh` with `POST_SLOT=noon` (film 2) |
| `hahakids-evening-post.timer` | daily 19:30, Persistent | `post_evening.sh` (film 1) |

Check: `systemctl list-timers 'hahakids-*'`, `systemctl status hahakids-daily-film`, `journalctl -u hahakids-daily-film -n 50`
(root). Other `hahakids-*` units (`tonight`, `ig-kaakka`, `yt-day2`, `catchup-vazhukki`, `ig-daily`) are dead one-offs: ignore them.
`channel/jobs/instagram/STOP` only stops the old `ig_daily.sh`, not the evening job. To skip one day without touching timers, create
the guard file (below). Home Assistant switches the PC on at 03:55 and at about 19:25 (and 12:10-12:50 for the weekend noon post).
The PC powers itself off after a run ONLY when it was booted by Home Assistant in that run's window (`HA boot: yes` in the
log); it logs "PC was not switched on by Home Assistant ... no power-off" otherwise.

## Which film posts when

- Film 1 of the day (made at 04:00) posts at 19:30.
- Saturday/Sunday: film 2 (made right after film 1, in `<date>/film2/`) posts at 12:35, film 1 at 19:30.
- Film order = queue order (`story_queue.py next`).

## Guard files and locks

| File | Meaning |
|---|---|
| `data/channel/daily/<date>/started` | the day's film job began; a second run refuses. Also: create it to skip a day |
| `data/channel/daily/<date>/finished` | the day's job ended |
| `data/channel/daily/<date>/evening/started` and `finished`, `<date>/noon/started` and `finished` | same for the posting runs |
| `channel/jobs/daily/.lock`, `.lock-evening` | `flock`: another run of that kind is active |
| `GPU_LOCK_FILE` (in `.env`) | one render at a time (shared with the movie-maker repo) |
| `data/channel/stories/<slug>/render.log` | the render; ends with `=== batch end (exit N) ===` |

A start after 05:00 (PC switched on late) is skipped on purpose ("catch-up start after 05:00") unless `FORCE_RUN=1`.
Rule: to rerun, RENAME the guard files (`mv started started.first-run`), never delete them.

## Environment variables

| Variable | Used by | Effect |
|---|---|---|
| `FORCE_RUN=1` | both | ignore `started` and the time window |
| `FORCE_HA_BOOT=1` | both | behave as if Home Assistant booted the PC: sends the webhook and **powers the PC off** at the end. Leave unset unless a power-off is wanted |
| `DRY_RUN=1` | both | no Claude, render, copy, post, webhook or power-off |
| `STORY_SOURCE=opus` | run_daily | old mode: headless Opus writes the story (queue is the default) |
| `FILM2=1`, `JOB_OVERRIDE=<dir>` | run_daily | the weekend second film runs in `<date>/film2` |
| `POST_SLOT=noon` | post_evening | film 2 from `<date>/film2`, logs in `<date>/noon` |
| `SKIP_UPLOAD=1` | post_evening | do not upload to YouTube again (finish details only) |
| `STALL_MIN` (45) | run_daily | minutes without progress before a step is stopped |
| `POST_MODEL` | chrome_run | model for browser tasks (default `claude-sonnet-5-5`) |
| `CHROME_MODE=x` | chrome_run | X-control mode (see `posting-x-control.md`); `post_evening.sh` sets it itself when the extension cannot connect |
| `RENDERER=2pass PLAN_MAX_FRAMES=243 VIDEO_UNLOCK_LORA=` | render | what the daily job exports; the empty `VIDEO_UNLOCK_LORA` is required |

## `run_daily.sh` steps and their `status.log` lines

Logs: `data/channel/daily/<date>/status.log` (film 2: `<date>/film2/status.log`, lines prefixed "film 2:") and the global
`data/channel/daily/status.log`; the raw output in `<date>/run.log`.

1. Guards, then `DAY START <date> (boot ..., HA boot: yes|no, ...)`.
2. Network ping (245 and api.anthropic.com), up to 20 x 30 s, else `network not ready`.
3. `story queue: taking <entry> (...); N left`: `story_queue.py next`, then `channel/legacy/check_plan.py`, the 40-75 s rule and
   `check_hook.py`. A film that fails is **rejected for good** (`story queue: <entry> rejected (<why>)`) and the next is tried;
   five in a row end the day with `DAY FAILED`. Empty queue: `DAY FAILED: story queue is empty`.
4. `rendering (2-pass, 1080x1920): progress in data/channel/stories/<slug>/render.log`, then `rendered: ... (52.4 s, unlock=off x8)`.
   `render: no progress for N minutes; stopping it` is a stall (GPU use of 30% or more counts as progress).
5. `listening check: ...` (writes `listen.md`; never fatal), `reviewing: ...` / `review written: ...` (writes `review.md`; never fatal).
6. `copied to 245: ... - checksums match`.
7. Weekend: `DAY DONE <slug> (film 1 of 2 ...)` and film 2 runs.
8. `DAY DONE <slug>` or `DAY FAILED: <why>`; marks the queue entry `done`/`failed`; sends the Discord DM; warns when 2 or fewer films are left.

`DAY FAILED` reasons: `network not ready`, `story queue is empty`, `queue helper failed`, `5 entries in a row did not validate`,
`render stalled`, `render exited N`, `unlock=on`, `copy to 245 failed`, `second film failed` (film 1 still posts at 19:30).
Claude steps retry on a usage limit every 15 min for up to 6 h; a `credits_required` error stops at once (do not switch to Fable).

## `post_evening.sh` steps (`<date>/evening/status.log`, noon: `<date>/noon/status.log`)

Requires `DAY DONE <slug>` in the day's `status.log`, the `slug` file and `data/channel/stories/<slug>/clips/film.mp4`.
1. network; 2. `seo:` Opus checks the kit's SEO keywords (`already present` is normal); 3. container health (restart, then recreate);
4. extension check: 6 tries 90 s apart (container restart before try 4); if it never connects it sets `CHROME_MODE=x` and continues ("via X control");
5. media: `add_title.py` (burns the Tamil title for 2.6 s, then the logo top-right), `make_thumb.py`, `kit_meta.py`;
6. `instagram: posting the Reel` -> `post_ig.sh <slug>` (log `<EV>/ig.log`; record `data/channel/instagram/posted.log`);
7. `youtube: uploaded <id> as Private; Claude is filling in the details` -> `published https://youtube.com/shorts/<id>` (record
   `data/channel/youtube/uploads_ok.txt`); `no link from the upload ... Claude is looking for the draft in Studio` is the normal recovery path;
8. `pinterest: Claude is creating the Pin` -> `pinned https://...` (record `data/channel/pinterest-posted.log`, status `channel/jobs/pinterest/status.log`);
9. `DONE <slug>: ...` or `FAILED: not posted: <platforms>`; Discord DM with haul links so the owner can post by hand.

Each platform is skipped if its record file already has the slug with a URL, so rerunning the whole script only retries
what failed (see `recovery.md`). The skip test for Instagram is the text ` <slug> https://www.instagram.com` in `posted.log`.

## After-render tools

- Listening check (root; about 5 s a clip): `python3 channel/jobs/daily/listen_check.py data/channel/stories/<slug>` -> `listen.md`: every scripted line
  heard / unclear / NOT HEARD, time taken, time left after the last word. It is a guide, not proof; Claude cannot hear audio.
- Review: Opus reads a contact sheet and writes `data/channel/stories/<slug>/review.md` (`prompt_review.md`).
- Contact sheet: tile grid `6xROWS`, ROWS = ceil(ceil(duration/2.5)/6).
- Copy: `bash channel/legacy/copy_to_245.sh <slug>` -> `root@192.168.0.245:/storage/ChaosWares2/Videos/tamil-stories/<slug>/` (film, youtube.md, review.md; sha256 verified;
  log `data/channel/stories/<slug>/copy_245.log`). Exit 0 ok, 1 failed after 3 tries.
- Inspect a film: `ffprobe -v error -show_entries format=duration -show_streams data/channel/stories/<slug>/clips/film.mp4` (audio stream must exist).
- Queue: `python3 channel/jobs/daily/story_queue.py next|left|list|take <entry> <job>|done <entry>|fail <entry> <why>|reject <entry> <why>`
  (`take`, `done`, `fail`, `reject` write `queue/<entry>/state`; the job calls them itself).
