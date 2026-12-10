#!/usr/bin/env python3
"""Meshradar watchdog for Linux and macOS (watchdog.ps1 is the Windows version).

Run it every 10 minutes from a systemd timer or cron. It reads the console's /api/state on
127.0.0.1 and treats these as faults:
  - the console is not answering
  - the radio is not linked
  - the radio is linked but has heard nothing on the mesh for QUIET_MIN minutes
A fault lasting ALERT_AFTER_MIN minutes sends one alert, then one "back" message when it recovers.

Alerts run the command in config.json "alert_command" (a list), with the message appended as the
last argument, e.g. ["/home/me/.config/meshradar/alert.sh"]. Without it, alerts only go to the log.
  python3 watchdog.py [--config path] [--dry-run]
"""
import argparse
import json
import os
import subprocess
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ALERT_AFTER_MIN = 25
QUIET_MIN = 90


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.environ.get("MESHRADAR_CONFIG") or os.path.join(HERE, "config.json"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    cfg = {}
    if os.path.exists(args.config):
        with open(args.config, encoding="utf-8") as fh:
            cfg = json.load(fh)
    base = os.path.dirname(os.path.abspath(args.config))
    state_file = os.path.join(base, "watchdog.state.json")
    log_file = os.path.join(base, "watchdog.log")
    port = int(cfg.get("port", 8791))

    def log(msg):
        line = "%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
        with open(log_file, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        print(line)

    def alert(text):
        cmd = cfg.get("alert_command")
        if args.dry_run:
            return log("DRY RUN, would alert: " + text)
        if not cmd:
            return log("ALERT (no alert_command configured): " + text)
        try:
            subprocess.run(list(cmd) + [text], timeout=90, check=True)
            log("alert sent: " + text)
        except Exception as exc:
            log("alert FAILED (%s): %s" % (exc, text))

    st = {"down_since": None, "alerted": False, "reason": "", "radio": ""}
    try:
        with open(state_file, encoding="utf-8") as fh:
            st.update(json.load(fh))
    except Exception:
        pass

    s = None
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/state" % port, timeout=8) as r:
            s = json.load(r)
    except Exception:
        s = None
    if s and (s.get("me") or {}).get("long"):
        st["radio"] = s["me"]["long"]
    radio = ("Radio " + st["radio"]) if st.get("radio") else "The radio"

    now = time.time()
    fault = None
    if not s:
        fault = "The Meshradar console is not answering on port %d." % port
    elif not s.get("connected"):
        fault = "%s is not answering at %s." % (radio, s.get("target"))
    else:
        heard = s.get("last_rx") or s.get("since")
        if heard and now - heard > QUIET_MIN * 60:
            fault = "%s is linked but has heard nothing on the mesh for %d min." % (radio, (now - heard) // 60)

    if fault:
        if not st.get("down_since"):
            st["down_since"] = now
            log("fault: " + fault)
        mins = int((now - st["down_since"]) // 60)
        if not st.get("alerted") and mins >= ALERT_AFTER_MIN:
            alert("%s Down for about %d min. Check its screen: dark means no power; lit means look at the "
                  "Wi-Fi status or switch it off and on." % (fault, mins))
            st["alerted"] = True
        st["reason"] = fault
    else:
        last = s.get("last_rx")
        log("ok: linked to %s, %s stations, %s packets logged, last heard %s" % (
            s.get("target"), s["counts"]["nodes"], s["counts"]["packets"],
            ("%d min ago" % ((now - last) // 60)) if last else "nothing yet since connect"))
        if st.get("alerted"):
            alert("%s is back: linked at %s, %s stations in the register." % (radio, s.get("target"), s["counts"]["nodes"]))
        elif st.get("down_since"):
            log("recovered before the alert threshold, no alert sent")
        st.update(down_since=None, alerted=False, reason="")

    with open(state_file, "w", encoding="utf-8") as fh:
        json.dump(st, fh, indent=2)
    try:
        with open(log_file, encoding="utf-8") as fh:
            lines = fh.readlines()
        if len(lines) > 3500:
            with open(log_file, "w", encoding="utf-8") as fh:
                fh.writelines(lines[-3000:])
    except Exception:
        pass


if __name__ == "__main__":
    main()
