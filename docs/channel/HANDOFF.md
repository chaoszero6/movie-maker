# HANDOFF: shared notebook for every agent (Claude, dsh, codex) and the owner

Read the "NEEDS" sections first. Append new entries at the bottom of "Log" (newest last). Keep facts short. Never put secrets here.
Rules and how-tos: `AGENTS.md`, `docs/runbook/`.

## NEEDS THE OWNER (decisions or sign-ins only they can do)
- (none open)

## NEEDS ROOT (director found something that needs a root command)
- (none open)

## Open items (state on 2026-12-06)
1. **Story queue**: waiting films 08-15 (8 films). About Sat 12 Dec the queue runs out (weekends use two a day). Refill to 8-10 before then:
   `docs/runbook/write-queue-films.md`. Start by Mon 8 Dec.
2. **dragon-pal-vali retake**: the 1 Dec render (slow-paced; budget 4.0, "unhurried") was NEVER posted and must not be. Its queue entry `01-dragon-pal-vali`
   shows `done`. The owner asked (2 Dec) for a retake with the fast-pace fix (`queue/common_q.py`: RATE 4.8, lively, BEAT 0.7). Write it as a NEW entry
   (slug e.g. `dragon-pal-vali-2`, same idea: Alli the brave helper, Kanal the sore-toothed dragon, Mani Thatha) in the film.py format of `15-siru-thuli`.
   Ask the owner before putting it ahead of the waiting films.
3. **Experiment due 8-9 Dec**: oru-vaai-kaakka views/saves vs the ~1.9K baseline: `docs/runbook/experiments.md`. Report; the owner decides about the formula.
4. `jobs/daily-4am/status.log` and the posted logs are the source of truth for what was posted; check them every day (AGENTS.md "Daily check").

## Known issues
- 2026-12-06: the 12:35 Instagram post of thairiya-nizhal was reported FAILED, but the Reel was live (https://www.instagram.com/reel/DgmSDH7OE7C/). Cause: `post_ig.sh`
  required `/<username>/reel/<id>`; the Reel link had no username. Fixed the same day (patterns now accept `/reel/<id>` and `/p/<id>`; backup
  `jobs/instagram/post_ig.sh.bak-20261206-reelurl`), the real URL was appended to `jobs/instagram/posted.log`. YouTube (`DovTA6JI1Yk`) and Pinterest were fine.
  Not fixed (cosmetic): `post_evening.sh` always says "see evening/ig.log", for noon the file is `<date>/noon/ig.log`.
- The 12:35 noon post and the 19:30 post both ran with "HA boot: no" (the PC has been on since 4 Dec): no power-off happens in that case. This is by design.

## Log (newest last)
- 2026-12-06 (Claude Opus 5.5, with the owner): created AGENTS.md, docs/runbook/*, jobs/HANDOFF.md, jobs/daily-4am/check_plan_noenv.py; fixed the Instagram link
  check in post_ig.sh; recorded the thairiya-nizhal Reel URL; added the oru-vaai-kaakka row to used_ideas.md. Nothing was committed.
- 2026-12-06 (Claude, with the owner): the 19:30 evening post of oru-vaai-kaakka FAILED (claude-desktop container unhealthy after restart and recreate; nothing posted). Owner asked to rerun it on 7 Dec 16:00. Scheduled a transient timer `hahakids-rerun-evening-1207.timer` running `jobs/daily-4am/2026-12-06/rerun_evening.sh` (DAY_OVERRIDE=2026-12-06, FORCE_RUN=1, no power-off). Transient: lost if the PC powers off/reboots before 16:00. Check `jobs/daily-4am/2026-12-06/evening/status.log` after 16:00. Not tested end-to-end.
- 2026-12-07 (Claude, owner said "delete the 18 eligible films"): added recovery.md section E and jobs/cleanup/dry_run_mp4.py (read-only). Deleted 210 mp4 files of 18
  published films, exact paths from the dry run (clips, film.mp4, workspace -ig / yt / pin teaser copies; sha256 of film.mp4 matched 245): anju-nimisham, ettu-kai-kutti,
  karuveppilai, kovakkaara-milagai, kuttai-kadhavu, naaval-pazha-thirudan, neelum-auto, oorugaa-bootham, paadhi-eli, pattapper-letter, poi-solladha-poo, promise-mudichu,
  seval-strike, sorry-vikkal, surru-pambaram, thummal-paatti, vaathu-padagu-potti, vazhukki-pambu. Freed about 5 GB (df: 237G -> 242G free). Kept: movie.json, story.txt, kits, logs.
- 2026-12-07 08:43 (Claude, owner's request "stop both job runs for today alone"): stopped the transient `hahakids-rerun-evening-1207.timer` (the 16:00 rerun of the failed 6 Dec oru-vaai-kaakka post) and
  created `jobs/daily-4am/2026-12-07/evening/started` so the 19:30 post of vaanavil-painter does not run today. `hahakids-evening-post.timer` itself is untouched: it runs normally on 8 Dec.
  To undo the 19:30 skip: `mv jobs/daily-4am/2026-12-07/evening/started jobs/daily-4am/2026-12-07/evening/started.skipped`. The rerun timer is gone (transient): re-post oru-vaai-kaakka by hand with the recovery.md "Posting" commands.
  Owner also asked for both films to be uploaded now as non-public drafts (YouTube + Instagram + Pinterest): NOT started yet.
- 2026-12-07 09:2x (Claude, owner's request): posted by hand (post_evening.sh's own YouTube/Pinterest blocks, Instagram left out) the two films of today: oru-vaai-kaakka
  (YT https://youtube.com/shorts/MJDeefMhRj8, Pin https://in.pinterest.com/pin/228135537374344116/) and vaanavil-painter (YT https://youtube.com/shorts/mkYpyKmeG58,
  Pin https://in.pinterest.com/pin/228135537374344210/). vaanavil-painter went out WITH the garbled-text hook defect the Opus review flagged (owner knew). Both logged in uploads_ok.txt and
  pinterest-posted.log. Instagram: NOT posted, by the owner's choice; both Reels are prepared (video, cover, caption) in open, unshared "New reel" dialogs in the claude-desktop Chrome
  (no Instagram draft exists; closing the tab loses it). Nothing in instagram/posted.log. The 16:00 rerun timer and the 19:30 post were switched off for today (see entry above), so nothing else posts today.
- 2026-12-07 (Claude, owner: "you share it yourself"): shared the two prepared Instagram Reels: oru-vaai-kaakka https://www.instagram.com/reel/DgoiSC5uTX7/ and
  vaanavil-painter https://www.instagram.com/reel/DgoidLburoQ/ (profile 38 -> 40 posts, no duplicates). Both logged in instagram/posted.log; the -ig-full.mp4 copies were deleted by the share script.
  vaanavil-painter: its caption shows some Tamil as empty boxes in the container's Chrome; owner/agent should open the live Reel on another device to confirm the opening words.
  All three platforms are now posted for both films today; the 16:00 and 19:30 runs stay off (guard file, stopped rerun timer).
- 2026-12-08 (dsh, owner's request "pick 4am job and hand it over to comfyui for video clip generation"): started the 04:00
  daily job by hand at 03:44 (`systemctl start hahakids-daily-film.service`; the 04:00 timer then no-opped on the started
  guard). It took 09-thalaiyaatti-bommai and FAILED at 03:47 — clip 1's ComfyUI pass-1 prompt was cancelled at step 7/25
  ("Cancelling running prompt"; the chat-app/llm-manager was active on the PC at that moment and its comfy client can
  interrupt a prompt; cause not pinned down further). Whole-day rerun per recovery.md section A at 04:14 (renamed
  `started` -> `started.first-run`, detached with `systemd-run --unit=hahakids-daily-film-rerun --setenv=FORCE_RUN=1`):
  the 5 finished plates were kept, all 7 clips rendered, `clips/film.mp4` 49.4 s, `unlock=off x8`. Listening check:
  14/14 lines heard clearly (clip 3 ends 0.4 s and clip 4 ends 0.3 s after their last word). Copied to 245, checksums
  match. DAY DONE 05:52; the film posts at 19:30. Story queue: 6 waiting (10-15).
  NOT done: the Opus frame review. Headless `claude -p --model claude-opus-5-5` failed all 3 attempts with
  `oauth_not_allowed_for_organization` ("Claude Code can't use your Claude subscription, usually because a payment is
  past due · Pay or renew at claude.ai/settings/billing"), so `stories/thalaiyaatti-bommai/review.md` is missing. The day
  tolerated it ("review step failed; the film itself is fine"). Owner may want to check the Claude billing. Discord DMs
  went out automatically (morning failed 03:47, morning success 05:52); no duplicate sent.
  Later same day: the owner could not play the presented `film.mp4` — its moov atom sat at the end of the 80 MB file, so a
  streaming player could not start. Re-muxed it losslessly (`ffmpeg -c copy -movflags +faststart`); original kept as
  `clips/film.mp4.bak-20261208`. Streams, duration (49.35 s) and a full decode are unchanged/clean.
  245 still held the pre-faststart copy from 05:52, so re-ran `copy_to_245.sh thalaiyaatti-bommai` at 08:16: 245's
  `thalaiyaatti-bommai.mp4` now matches the local master (sha256 2e911488…); youtube.md/listen.md/contact_sheet.png were
  already there and unchanged. `review.md` is absent on 245 too (the review step failed). 245 = uploaded and verified;
  haul = still pending the 19:30 evening post.
  08:19: took over the haul publication by hand (`notify.sh evening success thalaiyaatti-bommai`): it made the titled
  video (`add_title.py`, 1080x1920, title தலையாட்டி / பொம்மை!), the thumbnail and the post-kit, uploaded them to the
  haul server (245:8770) and DM'd the links. 3 of the 4 haul files are up (video, thumbnail, post-kit); the Pinterest
  teaser needs the YouTube video public, so it joins with the 19:30 post. This sent an "evening success" Discord DM at
  08:19 — the 19:30 post will send its own evening DM (the posted result plus the teaser link), so expect two.
  08:22: the Opus frame review still could not run (Claude billing), so dsh wrote `stories/thalaiyaatti-bommai/review.md`
  by hand — contact sheet plus 3 fps sheets from every clip and 6 fps bursts of the clip-4 head-turn and the clip-5
  tumble. Verdict: bright, consistent, every beat on screen and the moral lands; the one soft spot is the clip-4
  "head turns sideways" climax (her head reads front-facing through வேண்டாம்!) — not a re-render defect, default is to
  post; a clip-4 re-render would cascade to clips 5-7 (~45-60 min) if the owner wants it crisp. `review.md` copied to
  245 (checksum match), so the 245 archive is complete; "review written" lines appended to the day's status.log.
- 2026-12-09 05:00 (dsh, owner's request "pause the job"): paused the whole pipeline. Today's 04:00 run failed
  at 04:55: `DAY FAILED: render exited 1` - `stories/vidukathai-aamai/render.log`: `[clip_005] FAILED: ComfyUI
  unreachable for 60s during the render: <urlopen error [Errno 111] Connection refused>` (clips 1-4 finished
  before the failure; the batch handed the GPU back: comfyui.service is stopped). Queue entry 10-vidukathai-aamai
  is marked failed (still retryable; queue has 6 waiting: 10-15). On the owner's choice, stopped all three
  pipeline timers with `systemctl disable --now`: hahakids-daily-film.timer (04:00), hahakids-evening-post.timer
  (19:30) and hahakids-noon-post.timer (Sat/Sun 12:35) - all three verified `disabled`. No renders and no posts
  until resumed; nothing posts tonight (no `DAY DONE` today). Resume when the owner says so:
  `systemctl enable --now hahakids-daily-film.timer hahakids-evening-post.timer hahakids-noon-post.timer`
  (recovery.md section D). The next run will take 10-vidukathai-aamai again; its clips 1-4 exist, so a
  re-render only needs clips 5-7 plus assembly. Home Assistant still powers the PC on at 03:55/19:25; no jobs
  run. The four remaining hahakids-* timers (catchup-vazhukki, ig-kaakka, tonight, yt-day2) are dead one-offs
  with no next run; left untouched.
- 2026-12-09 09:27 (dsh, owner: "claude wont work, you do the review yourself"): wrote the frame review of
  vidukathai-aamai by hand (Opus billing still down, same oauth error as 8 Dec). Method: contact sheet + 3 fps
  sheets of all 7 clips (kept in jobs/daily-4am/2026-12-09/frames/). Verdict: POST - bright, characters
  consistent, every beat on screen, every clip-to-clip handoff matches its end_state, no backwards heads or
  motion, only speakers' mouths move. Soft flags only: clip 1 ~2 dB quieter than the rest (generated audio; no
  re-render), one sparrow chick changes colour in the final bank shot, the red-berry fare reads small. Listening
  check: 14/14 lines heard clearly; clip 5 ends 0.2 s after its last word (the only clip under 0.4 s). Audio and
  lip-sync not checked by ear - watch once. "review written" line appended to the day's status.log;
  review.md copied to 245 (checksum match), so the 245 archive is complete.
- 2026-12-09 09:45 (dsh, owner: "you yourself post it"): posting today's film by hand; timers still disabled
  since 8 Dec. What happened and what was fixed:
  * The 04:00 job had finished the film (DAY DONE 09:23) and the 09:27 review was written by hand; nothing had
    posted. The owner shared the full-quality Instagram Reel by hand (instagram.com/reel/DgtsNIQO8oz/); the link
    was added to jobs/instagram/posted.log by hand (same precedent as thairiya-nizhal on 6 Dec).
  * Owner's "folders show as file type unknown" in the container: stories/ ACL gives rwx only to root and
    director (uid 1004), other::r--; the container's agent is uid 1000, so it could list the folder names but
    never stat or enter a story folder (Thunar showed 0 bytes / Unknown and could not open them). Fixed with
    `setfacl -R -m u:1000:rx stories` plus the same as a default ACL (additive; director keeps rwx). The mount
    reads properly inside the container now.
  * The container's /home/agent/workspace was EMPTY since the 7 Dec 17:38 UTC container recreate: the ops
    compose (ops/browser/claude-desktop/docker-compose.yml) mounted ./workspace, an empty directory next to the
    compose file, while the real work folder is /opt/claude-desktop/workspace (396 files: X helpers, ytmeta,
    uploads). Fixed that compose to the absolute path and recreated the container (logins kept in the agent-home
    volume). xclip died with the old container's filesystem and was reinstalled with apt-get; it is not in the
    image, so every future recreate needs it again (candidate: add it to the Dockerfile).
  * post_evening.sh run 1 (09:30) failed at the X-control fallback because of the empty workspace; run 2 (09:45)
    exited on the evening/started guard (FORCE_RUN skips the time window, not "already ran"); the marker is
    renamed started.0930-firstrun; run 3 (09:47) in progress: Instagram skipped (already posted by the owner),
    YouTube Short and Pinterest to follow.
  * Owner rule recorded in CLAUDE.md (YouTube kit section): the Description ends with #shorts. Every kit's
    hashtag list already carries it and kit_meta.py passes the block through unchanged.
  * Queue: 5 waiting (11-damaar-saththam .. 15-siru-thuli); refill is due at 4 or less, so not yet.
- 2026-12-09 19:45 (dsh, owner: "730 job running?" then "today's film is posted manually; pick up yesterday's and post that alone"):
  * **The 19:30 job was NOT running.** `hahakids-evening-post.service` started at 19:30:00 and exited in the same second:
    `post_evening.sh` line 49 found `2026-12-09/evening/started` (from the manual 09:45 run) and logged
    "2026-12-09 already ran; not started again". No render, no post, GPU lock free.
  * **Why the 09:45 evening run failed:** the root filesystem was read-only (ext4 `errors=remount-ro`), so `add_title.py`,
    `make_thumb.py` and `kit_meta.py` all died with `OSError: [Errno 30] Read-only file system` on
    `/opt/claude-desktop/workspace` -> "FAILED: kit_meta could not read the kit". After the PC's 18:13 reboot the fs is
    rw again (verified with a touch test in `/opt/claude-desktop/workspace/yt`), so the failure cause is gone.
  * **Yesterday's film `thalaiyaatti-bommai` (8 Dec, DAY DONE 05:52) had never been posted anywhere** - no lines in
    `posted.log`, `uploads_ok.txt` or `pinterest-posted.log`. Its 19:39 run failed the same way as 9 Dec's first run
    ("no Chrome window for X control: x_prep.sh missing" - the empty container workspace of that time).
  * **Action:** started a rerun for today's film at 19:32 (SEO pass fine), then on the owner's instruction stopped it
    (`2026-12-09/evening/started` renamed to `started.1932-dsh`) and posted **yesterday's film alone** from 19:38:
    `DAY_OVERRIDE=2026-12-08 FORCE_RUN=1 bash jobs/daily-4am/post_evening.sh` (guard renamed to `started.1939-emptyworkspace`).
    Two traps found: (a) without `FORCE_RUN` a `DAY_OVERRIDE` run skips itself with "catch-up start outside 00:00-20:30",
    because the window is computed from DAY_OVERRIDE; (b) the first relaunch hit "another posting run is active" because
    the killed run's headless-claude child still held the `.lock-evening` flock.
  * **Still open:** today's `vidukathai-aamai` has no YouTube Short and no Pinterest Pin (only the owner's hand-shared
    Instagram Reel is logged). Its rerun is ready to go once yesterday's post finishes, unless the owner posted those by hand.
- 2026-12-10 19:40 (dsh, owner: "Today post happened? Include #shorts in the description of insta of mouse"):
  * **Today's (10 Dec) post is running**: the 04:00 job made `damaar-saththam` (DAY DONE 05:26, HA notified, PC powered
    off at 05:27); `hahakids-evening-post.timer` fired at 19:30:00 with `HA boot: yes` and is posting it now
    (19:30-19:3x: SEO pass done, extension checks). Result will be in `2026-12-10/evening/status.log`.
  * **Yesterday's (9 Dec) film `vidukathai-aamai` still has no YouTube Short and no Pinterest Pin** (only the owner's
    hand-shared Reel). Its rerun is queued for after tonight's post: `DAY_OVERRIDE=2026-12-09 FORCE_RUN=1`
    (guard already renamed to `started.1932-dsh`).
  * **Owner rule, 10 Dec: `#shorts` in the Instagram caption.** `post_ig.sh` dropped `#shorts` from the IG hashtag list
    (its line 53); it now keeps it (`keep = ['#hahakidstamil', '#shorts'] + ...`, still trimmed to 5), so every future
    Reel caption carries it, like the YouTube Description rule of 9 Dec. The mouse Reel
    (`paadhi-eli`, posted 30 Nov, instagram.com/hahakidstamil/reel/DgXkyfROa52/) was posted before the rule, so its
    caption on Instagram still needs `#shorts` added by hand-editing the Reel - queued for after tonight's post.
- 2026-12-11 05:45 (Claude, owner: "experiment went well; illai spelled as ill; 10 more stories; 1-2 trend experiments; analyse IG"):
  * **IG numbers read 11 Dec** (`/opt/claude-desktop/workspace/metrics_20261211.out`, read-only task; the browser agent clicked
    "Boost reel" once by accident and left without creating anything). **oru-vaai-kaakka: 21,627 views, 11,544 viewers, 36 saves,
    16 follows, 98.3% non-followers**, against 1,447-3,529 for every queued fantasy-world film (octopus 1,447, chilli 1,448, ducks
    1,579, shadow 1,847, genie 1,971, rainbow 3,458, jamun 3,520). Views per viewer 1.87 for the crow vs 1.15-1.48 for the rest (it
    was rewatched). Account 30 days: 450,752 views, 350 followers. Skip rate, watch time, reach and audience are NOT shown on IG web.
  * **Queue refilled: 16-25 written, all checks passed, `ready`.** 7 of 10 are "home saying made literal" (the formula that won),
    each a different shape. Experiments: **16 amma-inge-vaa** (famous rhyme come true, ending made for mothers to share) and
    **19 rendarai** (seamless loop: last shot = first frame, to raise replays). 21 uppu-jaadi uses the multi-character debate
    format. Films are now 41-44 s (shorter = higher completion). Rows in used_ideas.md.
  * **Rules added:** `lint()` rejects இல்ல / இல்லன்னா (voice says "ill"; write இல்லை); lines no longer end on a short -ல / -ள்ள
    (சொன்னேன்ல, போர்வைக்குள்ள rewritten). **#shorts is mandatory in every IG caption**: `make_kit` puts it 2nd; the 4 waiting
    kits (12-15) patched; prompt_seo.md and CLAUDE.md updated. New helper `queue/q_parts.py` (shared shot wording, kit lists).
  * **Today's render was Terminated at 05:10 in clip 3** (dsh had started the day by hand at 04:41 after a stale guard); not by
    this session. ComfyUI was restarted 05:26 and another session is experimenting with the man-kuthirai-mani refs. No DAY DONE:
    the film must be finished before 19:30. 12-man-kuthirai-mani also has "இது என்னோடது இல்ல!" (old wording).
- 2026-12-11 07:00 (claude, owner: "4am job generated clip has some video issues. check why and fix it"):
  * **Symptom:** `man-kuthirai-mani` clips came out with the later frames blurred, grey and grid-patterned (MiniMax pass 2 only; pass 1 clean).
  * **Cause:** ComfyUI was updated 0.44 -> 0.48 on 10 Dec 21:42 (it now chunks the MiniMax MLP itself, upstream fb589eb51, and uses
    dynamic VRAM for the LoRA pass). Our workflow's KJNodes `MiniMaxChunkFeedForward` nodes (9202/9203) break pass 2 on 0.48.
    Clip-1 replays, same seed: as-is = broken (byte-identical to the 04:41 clip); without the KJ node = clean, same speed (~11 min);
    `--disable-dynamic-vram` = clean but 1.7x slower. (A first theory, "the Qwen plates poison the process", was wrong: an extra
    decode node in my test changed the memory state. That theory's make_film.py restart was reverted.)
  * **Fix:** removed 9202/9203 from `comfyui/minimax_h3_2pass_ref2va.json`, and node 3 from both `minimax_h3_video_edit_*.json`
    (owner OK, 07:20; backups in `scratch/*.bak-20261211-kjchunk`). Do not add MiniMaxChunkFeedForward back.
  * **GPU lock (owner OK, 07:20):** `GPU_LOCK_FILE` in `.env` and `.env.example` now `/root/temp/movie-maker/.render-batch.lock` (old
    target `/root/temp/movie-maker/render_batch.sh` was deleted from movie-maker on 6 Dec; the stray copy I made at 05:14 is deleted).
    `.env` backup: `scratch/.env.bak-20261211-lock`. Takes effect from the next render; today's 06:58 render still holds the old inode.
  * **Owner rule: no rollback of ComfyUI** (keep 0.48). A rollback was started and reverted within 30 s at 05:11 (ComfyUI was stopped);
    branch `comfy-0.48-20261210` = d0df117a6 = HEAD.
  * Re-render started 06:58 (`hahakids-daily-film-rerun2`); bad clips kept as `stories/man-kuthirai-mani/clips/*.bad-0441`, `*.bad-0611`.
- 2026-12-12 02:05 (claude, root): channel merged into /root/temp/movie-maker. Data moved to data/channel/, units hahakids-{daily-film,evening-post,noon-post} now run channel/jobs/daily/*. Container not restarted. Dry runs ok; first real runs 04:00, 12:35, 19:30 today. Details: docs/channel/MIGRATION.md.
- 2026-12-12 02:55 (claude, root): the Channel tab and its settings are built (plan phases 0-7): dashboard #/channel (now a boot-time unit `movie-maker.service`, called `moviemaker-dashboard.service` until 2026-12-13), `channel/` package, `/api/channel/*`. run_daily.sh / post_evening.sh now read settings (pause, windows, platforms, engine, auto-write when the queue is empty, account check, self-heal loop, repost via REPOST_DAY/REPOST_AT). Defaults reproduce the old behaviour. Tested: 259 tests, dry runs, and sandbox end-to-end runs (empty queue -> writer -> moviemaker engine -> DAY DONE, two films on a weekend; heal loop scenarios). NOT tested live: a real post with the new heal/preflight code, HA sync (off until the owner sets it up: docs/channel/runbook/home-assistant.md), the analytics browser task. Account check is warn-only by default (accounts.preflight.enforce). Analytics auto-sync is off (analytics.auto_sync).
- 2026-12-12 02:50 (claude, root) NEEDS THE OWNER: the posting browser in the claude-desktop container shows a Google sign-in page for YouTube (and "Chrome didn't shut down correctly"). YouTube is signed out: that is why the 11 Dec YouTube upload failed ("file chooser did not open"). Sign in at http://192.168.0.207:6080 before 19:30, or the YouTube post (and the Pinterest pin that depends on it) will fail again. I never type passwords.
- 2026-12-12 07:41 (dashboard cleanup, owner confirmed in the Channel tab): deleted 50 files (old encodes), freed 269 MB; free 115.7 -> 115.9 GB
- 2026-12-13 05:12 (dashboard, owner): stopped hahakids-daily-film.service
- 2026-12-13 05:53 (Claude, at the owner's request): restarted hahakids-daily-film.service after the 05:12 stop, siru-thuli from clip 7
- 2026-12-16 21:50 (dashboard cleanup, owner confirmed in the Channel tab): deleted 133 files (amma-inge-vaa, damaar-saththam, man-kuthirai-mani, peraasai-padagu, sali-pidikkum, siru-thuli, solakolla-bommai, thairiya-nizhal, thalaiyaatti-bommai, vaanavil-painter, vidukathai-aamai), freed 2689 MB; free 444.6 -> 447.3 GB
- 2026-12-18 00:45 (claude, owner: "create 10 more stories for hahakidstamil"): **queue refilled, 26-35 written and `ready`** (builder, check_plan, check_hook and
  two Tamil passes; 42-48 s each, not rendered). 8 come from the 12 Dec analytics ideas (now `written` in ideas.json), 30 pallu-kadai and 35 kurattai-rayil are new. Experiments registered:
  26 (rhyme with a hand action), 27 and 29 (feeding time), 31 (guessing game), 32 (ending for mothers). Rows in used_ideas.md. Idea "முந்தானைக்குள்ள யாரு?" left open: too close to 32.
- 2026-12-18 04:07 (claude, owner: "create some more stories"): **36-40 written and `ready`** (same checks, 43-46 s each, not rendered):
  36 vanakkam-sollu (shy with guests; from the last open analytics idea, moved from a saree to the hall curtain), 37 puli-nagam (nail cutting),
  38 keerai-balam (eat your greens, Pongal rope contest), 39 idi-yaanai (fear of thunder, "அர்ஜுனா"), 40 oru-parukkai (wasting food). Rows in used_ideas.md. Queue: 19 waiting after today's.
