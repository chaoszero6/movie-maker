# Home Assistant: the PC switches on and off by itself

Home Assistant (HA) on 192.168.0.245 powers the PC plug. The dashboard writes its plug automations from the schedules of every channel
(`channel/ha.py`); nothing is edited by hand.

- **Switch-on:** one automation per distinct time, `lead` minutes (5) before each job: the 04:00 film, the posts, weekend noon, other
  channels' posts and timed films, and posts rescheduled from the dashboard.
- **Switch-off:** one webhook per job; HA cuts the plug 1 minute after the call. The URLs are root-only files in `/root/temp/` (the morning
  film's is in `pc-agent-notify-home-assistant.md`). A URL never changes while its file exists.
- **When it updates:** Apply in a Schedule tab, rescheduling a post, archiving a channel, or "Refresh on Home Assistant" (Schedule tab,
  which also lists the times and URLs). `python -m channel ha-sync` does the same.
- **What is replaced:** every automation with an id `pc_plug_*` except `pc_plug_on_now`. Others are left alone. A backup
  `automations.yaml.bak-sync-*` is kept, a rejected config is rolled back, and HA is restarted (or reloaded, with a saved token).
- **Power-off safety:** a job waits (`python -m channel power-wait`) while another job runs or is due within 30 minutes.

Settings (hahakidstamil → Settings → Home Assistant): the on/off switch, SSH login, config folder, container name, optional token.
The dashboard needs key-based ssh to that login.
