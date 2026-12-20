"""python -m channel <command>   (run from the repo root, or with PYTHONPATH=<repo root>)

  get <dotted.key> [default]      print one setting (the default when anything fails: a broken file never stops a job)
  network-gate [tries] [wait_s]   wait for the network the job needs; prints online | offline (channel/offline.py)
  offline-status                  the offline settings and the network state, as JSON
  llm-test <role>                 one tiny JSON round trip through the role's backend
  overview                        the dashboard's overview as JSON
  write [--auto] [--engine E] [--hint T]   write one ready queue film now (prints its entry)
  writer-run <id>                 (internal) run a writer request
  review-film <entry>              check a film of this channel's queue with the local model
browser-up / browser-down         start the browser container if stopped (prints "started") / close Chrome and stop it
make-film [--force]             make this channel's film now (channels other than the main one; channel/making.py)
  start-followers [--dry-run]     start the film jobs that come after the 04:00 job (run_daily.sh calls it)
"""
import json
import sys

from . import settings


def main(argv: list[str]) -> int:
    cmd, args = (argv[0] if argv else ""), argv[1:]
    if cmd == "get" and args:
        try:
            v = settings.get(args[0], args[1] if len(args) > 1 else "")
        except Exception:                                   # noqa: BLE001  never break a job over settings
            v = args[1] if len(args) > 1 else ""
        print(v if isinstance(v, str) else json.dumps(v) if isinstance(v, (dict, list)) else ("true" if v is True else "false" if v is False else v))
        return 0
    if cmd == "network-gate":                               # network-gate [tries] [wait_s]: waits for the network the job needs; prints online|offline (channel/offline.py)
        from . import offline
        tries = int(args[0]) if args else 20
        wait_s = float(args[1]) if len(args) > 1 else 30
        try:
            print(offline.gate(tries, wait_s))
            return 0
        except offline.NetworkDown as e:
            print(f"network not ready: {e}", file=sys.stderr)
            return 1
    if cmd == "offline-status":                             # offline-status: the offline settings and what the network is now (JSON)
        from . import offline
        print(json.dumps(offline.status()))
        return 0
    if cmd == "platform" and args:                          # platform <name>: on | off | unset (no account link)
        print(settings.platform_state(args[0]))
        return 0
    if cmd == "info":                                       # info: "<channel id> <main|other> <shared|alone>" (shared = the browser serves several channels)
        from . import registry
        c = registry.current()
        print(c["id"], "main" if c["main"] else "other", "shared" if registry.multi() else "alone")
        return 0
    if cmd == "task" and args:                              # task <kind> ...: the text of a browser task or caption (channel/tasks.py)
        from . import tasks
        try:
            return tasks.main(args)
        except (ValueError, OSError, IndexError, KeyError) as e:
            print(f"task {args[0]}: {e}", file=sys.stderr)
            return 1
    if cmd == "hold-note" and args:                        # hold-note browser|film: the job scripts say they took that lock
        from . import browser
        browser.note_holder(args[0])
        return 0
    if cmd == "power-wait":                                # before a power-off: wait for other jobs (channel/power.py)
        from . import power
        power.wait(lambda m: print(m, flush=True))
        return 0
    if cmd == "ha-sync":                                   # make Home Assistant match the schedules
        from . import ha
        r = ha.sync_quietly()
        print(json.dumps({k: v for k, v in r.items() if k != "jobs"}))
        return 0 if r["ok"] else 1
    if cmd == "hand-note":
        from . import tasks
        print(tasks.hand_note())
        return 0
    if cmd == "next-film" and args:                         # next-film <day> [evening|noon]: give the day the next waiting film (other channels); prints its slug
        from . import films
        print(films.take_next(args[0], args[1] if len(args) > 1 else "evening") or "")
        return 0
    if cmd == "llm-test" and args:
        from . import llm
        r = llm.test(args[0])
        print(json.dumps(r))
        return 0 if r["ok"] else 1
    if cmd == "overview":
        from . import status
        print(json.dumps(status.overview(), indent=1, ensure_ascii=False))
        return 0
    if cmd == "heal" and len(args) >= 5:                    # heal <day> <slot> <platform> <slug> <attempt> [--dry-run]
        from . import heal
        r = heal.step(args[0], args[1], args[2], args[3], int(args[4]), dry_run="--dry-run" in args)
        print(heal.directive_line(r))
        return 0
    if cmd == "preflight":                                  # preflight [platform ...] [--force]: prints OK/FAIL per platform
        from . import preflight
        plats = tuple(a for a in args if not a.startswith("--")) or preflight.PLATFORMS
        res = preflight.check(plats, force="--force" in args)
        print("\n".join(preflight.lines(res)))
        return 0 if all(r["ok"] for r in res.values()) else 1
    if cmd == "dsh-run" and args:                           # dsh-run <task> [timeout]: run workspace/<task>.md through dsh (local model)
        from . import poster
        try:
            return poster.run(args[0], int(args[1]) if len(args) > 1 else None)
        except Exception as e:                              # noqa: BLE001
            print(f"DSH FAILED: {e}", file=sys.stderr, flush=True)
            return 1
    if cmd == "agent-run" and len(args) >= 3:               # agent-run <role> <prompt file> <out base> [timeout]: a pipeline agent task with dsh (local model)
        from . import agent_run
        return agent_run.run(args[0], args[1], args[2], int(args[3]) if len(args) > 3 else 1800)
    if cmd == "poster":                                     # poster: print the chosen browser poster (claude|dsh)
        from . import poster
        print(poster.backend())
        return 0
    if cmd == "engine-run" and args:
        from . import engines
        try:
            return engines.run(args[0])
        except engines.EngineError as e:
            print(f"ENGINE FAILED: {e}", flush=True)
            return 1
    if cmd == "title" and args:                              # title <slug>: the overlay text from the title model (empty on failure)
        from . import branding
        try:
            print(branding.make_title(args[0]))
        except Exception as e:                              # noqa: BLE001
            print("", flush=True)
            print(f"title model failed: {e}", file=sys.stderr)
        return 0
    if cmd == "analytics-sync":
        from . import analytics
        r = analytics.sync("recent")
        print(json.dumps(r))
        for e in analytics.due():
            analytics.judge(e)
        return 0 if r.get("ok") else 1
    if cmd == "films-today" and args:
        from . import timers
        print(timers.films_today(args[0]))
        return 0
    if cmd == "window" and args:
        from . import timers
        w = timers.window(args[0])
        print(w["run_from"], w["run_until"], w["boot_from"], w["boot_to"])
        return 0
    if cmd == "review-film" and args:
        from . import review
        return 0 if review.review(args[0]) else 1
    if cmd == "browser-up":                                  # for the shell jobs; they already hold the browser lock
        from . import browser
        print("started" if browser.start_if_stopped() else "running")
        return 0
    if cmd == "browser-down":
        from . import browser
        browser.stop_container()
        return 0
    if cmd == "make-film":
        from . import ha, making, power, registry
        force = "--force" in args
        rc = making.run(force=force)
        m = settings.get("making", {})
        if not force and m.get("when") == "time":           # Home Assistant woke the PC for this film: switch it off again
            power.off_if_woken(m["time"], ha.webhook(registry.current()["id"], ha.config()), rc == 0, lambda t: print(t, flush=True))
        return rc
    if cmd == "start-followers":
        from . import making
        try:
            for line in making.start_followers(dry="--dry-run" in args):
                print(line)
        except Exception as e:                              # noqa: BLE001  never break the 04:00 job
            print(f"could not start the other channels' films: {e}")
        return 0
    if cmd == "writer-run" and args:
        from . import writer
        return writer.run(args[0])
    if cmd == "write":                                      # write [--auto] [--engine X] [--hint "..."]: one film now (run_daily.sh, empty queue)
        from . import writer
        a = {"engine": None, "hint": "", "kind": "hint"}
        it = iter(args)
        for x in it:
            if x == "--auto": a["kind"] = "auto"
            elif x == "--engine": a["engine"] = next(it)
            elif x == "--hint": a["hint"] = next(it)
        rc, entry = writer.run_sync(a["kind"], a["engine"], a["hint"], auto_ready=True)
        print(entry or "")
        return rc
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
