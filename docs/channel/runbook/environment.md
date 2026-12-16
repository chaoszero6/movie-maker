# Environment notes (what only the owner's sessions used to know)

No passwords, tokens, webhook URLs or e-mail addresses are written here; they are in root-only files the scripts read.

## Machines and accounts
- This server (root and `director`), LAN IP 192.168.0.207, runs the GPU render, ComfyUI (`comfyui.service`), the local LLM/TTS services
  (stopped and restarted by `channel/legacy/render_batch.sh`) and Docker.
- `director` reaches the repo through bind mounts: `/home/director/temp` = `/root/temp`, `/home/director/desktop` = `/root/desktop`. ACLs give it rwx on
  `data/channel/stories/`, `channel/jobs/daily/` and `queue/`. `.env` (root 600) is unreadable to it, so use `check_plan_noenv.py`. It can `docker exec` into
  `claude-desktop` (docker group). It cannot use `systemctl`, `hermes`/`notify.sh`, or the ssh key to 245.
- 192.168.0.245 is the storage box: finished films are copied to `/storage/ChaosWares2/Videos/tamil-stories/<slug>/`.
- Repo: `/root/temp/movie-maker` (merged 2026-12-12; the old repo `movie-maker-job` is retired). Channel code is `channel/`, channel
  data is `data/channel/` (gitignored), docs are `docs/channel/`. Runs, logs, stories and media are not in git; scripts, prompts and docs are.
  Commit only when the owner asks. The GPU lock is movie-maker's `data/gpu.lock`, shared by both render paths.

## The browser container `claude-desktop`
- Docker container (package `/opt/claude-desktop/`, setup notes `/opt/claude-desktop/AGENT_INSTRUCTIONS.md`): Ubuntu, XFCE, Chrome, Claude Code with the
  Claude-in-Chrome extension. Desktop over noVNC at http://192.168.0.207:6080/vnc.html (the VNC password is in `/opt/claude-desktop/docker-compose.yml`:
  only the owner types it). Chrome is signed in to Instagram (@hahakidstamil), YouTube Studio (channel Haha Kids Tamil), Pinterest (owner's board).
- It crash-looped after power-offs once (Docker started before the LAN IP existed); fixed by `docker.service.d/wait-lan-ip.conf` and
  `claude-desktop-bootcheck.service`. Both jobs close Chrome cleanly (`/usr/local/sbin/claude-desktop-clean-stop.sh`) before powering off, because a hard
  power-off signs the extension out. Restart (not recreate) the container if unhealthy.
- If the extension is signed out the owner signs in at the noVNC address; X control still works meanwhile.

## Home Assistant power flow
The plug automations on 245 are written by the dashboard from the schedules (see `home-assistant.md`).
Home Assistant switches the PC on at 03:55 (film job), about 19:25 (evening post) and 12:10-12:50 (weekend noon post), and cuts the plug 5 minutes after a webhook
POST. A job that was started by such a boot (checked from the boot time: 03:50-04:30, 19:15-19:35, 12:10-12:50) sends the webhook and runs
`/root/desktop/switch-off.sh`; a job on a PC that was already on does not. The webhook URLs are in `/root/temp/pc-*.url` and
`/root/temp/pc-agent-notify-home-assistant.md` (root-only; never print or copy them). A job also waits (up to 3 h) for any other `hahakids-*` timer due
soon, so the plug is not cut mid-run.

## Notifications
Every job failure, and every success with the posted URLs, goes to the owner's Discord DM through the "Hermes Focus" bot (`hermes send --to discord`, via
`channel/jobs/notify/notify.sh`; log `data/channel/notify/notify.log`, messages in `data/channel/notify/out/`). Never to a channel. For posting by hand, the evening job uploads
the titled video, thumbnail, Pinterest teaser and a post-kit text file to the haul file server (192.168.0.245:8770, via
`/root/affiliate-marketing/scripts/haul_deliver.py`; that file belongs to another project: call it, never edit it).

## Accounts and brand
- YouTube: Haha Kids Tamil (@HahaKidsEntertainmentTamil). Instagram: @hahakidstamil. Pinterest: owner's board "Tamil Kids Stories".
- Channel logo (round, `channel/jobs/youtube/brand/`) is added top-right from 2.6 s by `add_title.py` and bottom-right on thumbnails by `make_thumb.py`, only for films
  whose `film.mp4` was rendered from 2026-12-06 (`LOGO=0` off, `LOGO=1` force). Never "Pixar" in public text: say "3D animation".

## Models used by the jobs
Opus 5.5 (`claude-opus-5-5`, high effort) for the review and SEO steps; Sonnet 5.5 (`claude-sonnet-5-5`) for browser tasks (`POST_MODEL`). Do not switch to
Fable (it returned `credits_required`). A Claude usage limit makes jobs wait and retry; `dsh` or `codex` are fine for the writing and checking you do yourself.

## Gotchas learned
- Transient `systemd-run` timers vanish on power-off; anything that must survive goes in `/etc/systemd/system`.
- A server reboot mid-run wipes background shells; systemd units survive.
- Instagram accepts the full-quality file only through the OS file dialog (`xfile.sh`); the extension's upload tool stops at 10 MB.
- Shell `while read` loops that call ffmpeg must give it `< /dev/null`.
- Tamil text in on-screen overlays: use only Tamil letters, digits and `! ? . , -`.
