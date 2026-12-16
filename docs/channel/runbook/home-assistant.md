# Home Assistant setup for the Channel tab (one time, by the owner)

The PC is switched on by Home Assistant (HA) shortly before each job and switched off after it (webhook + `switch-off.sh`). To let the
Channel tab change those power-on times (Schedule tab) and wake the PC for a rescheduled post, HA needs four time helpers, and its existing
"power on" automations must read the times from them. Nothing about the webhooks changes.

## 1. Four helpers (Settings → Devices & services → Helpers → Create helper → Date and/or time)
| Name | Entity id (must match Channel → Settings → Home Assistant) | Has |
|---|---|---|
| Haha film power-on | `input_datetime.hahakids_film_on` | time only |
| Haha evening power-on | `input_datetime.hahakids_evening_on` | time only |
| Haha noon power-on | `input_datetime.hahakids_noon_on` | time only |
| Haha one-off power-on | `input_datetime.hahakids_oneoff_on` | date and time |

Give them today's values: film 03:55, evening 19:25, noon 12:30 (the Channel tab sets them as "job time minus the lead", 5 minutes by default).

## 2. Change the existing power-on automations
For each of the three automations that switch the PC's plug on (03:55, about 19:25, weekends about 12:30), replace the fixed trigger time with:
```yaml
trigger:
  - platform: time
    at: input_datetime.hahakids_film_on        # evening: ..._evening_on ; weekend post: ..._noon_on
```
(Keep their weekday conditions: the Sat/Sun noon automation stays Sat/Sun; the Channel tab only decides how many films a day are made.)

## 3. One new automation for rescheduled posts
```yaml
alias: Haha one-off power-on
trigger:
  - platform: time
    at: input_datetime.hahakids_oneoff_on      # a date+time helper: fires once at that moment
action:
  - service: switch.turn_on                    # the same plug / action your other power-on automations use
    target: { entity_id: switch.YOUR_PC_PLUG }
```
The job started by that boot ends like the weekend noon post: it uses the one-off webhook and switches the PC off again.

## 4. A long-lived access token
Profile (bottom left) → Security → Long-lived access tokens → Create token. Paste it in Channel → Settings → Home Assistant → "Access token"
(it is stored root-only in `data/channel/secrets.json` and never shown again). Press "Test connection", then turn on
"Keep Home Assistant's power-on times in step with the schedule".

Until this is done leave the sync off: the Schedule tab still rewrites the timers, but it warns that the PC will not wake at the new times
and asks you to tick "I changed Home Assistant myself".
