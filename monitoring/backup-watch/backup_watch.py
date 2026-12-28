#!/usr/bin/env python3
"""Checks once a day whether the last backup is there, complete and fresh. Runs on another machine than the backup.

It does not wait for the backup to complain. It fetches the state over ssh (backup_status.py) and compares it with
what should be there, so it also notices a backup that never started, or that quietly kept old data.

  - Something is wrong: message through our own ntfy, every day until it is repaired.
  - Our own ntfy does not accept it: a fixed sentence through the public ntfy.sh, without details.
  - All is well: a quiet message once a week.
  - At the end a ping to the "heartbeat" address, if one is set (healthchecks.io, for example). It is left out
    if a message could not be delivered at all, so that the silence raises the alarm.

Python 3.10 or newer, standard library only. CONFIG is JSON, see config.json.example.

  backup_watch.py CONFIG STATE_DIR              one run, as the timer does it
  backup_watch.py CONFIG STATE_DIR --dry-run    prints messages instead of sending them, no ping, saves nothing
"""

import datetime as dt
import json
import pathlib
import subprocess
import sys
import time
import urllib.request

HOUR = 3600
DAY = 24 * HOUR

TEXTS = {
    "en": {
        "unreachable": "The backup server does not answer: {reason}",
        "never": "{interval}: no run found in the log", "old": "{interval}: last run started {when}, a newer one is missing",
        "unfinished": "{interval}: started {when} and not finished", "errors": "{interval}: run of {when} ended with errors",
        "warnings": "{interval}: run of {when} ended with warnings", "missing": "{name}: not in the newest backup",
        "stale": "{name}: old, last changed {when}", "small": "{name}: suspiciously small, {size}",
        "shrunk": "{name}: shrunk from {before} to {size}", "disk": "Backup disk {percent:.0f} % full",
        "inodes": "Backup disk: {percent:.0f} % of the inodes used",
        "problem_title": "Backup: please have a look", "public": "Please have a look at the backups.",
        "again_title": "Backups are fine again", "fine_title": "All backups are fine",
        "summary": "Last run {when}, {count} of {count} items fresh, disk {percent:.0f} % full.",
        "summary_files": "{count} of {count} items fresh, disk {percent:.0f} % full.",
    },
    "de": {
        "unreachable": "Der Backup-Server antwortet nicht: {reason}",
        "never": "{interval}: kein Lauf im Protokoll gefunden", "old": "{interval}: letzter Lauf begann {when}, ein neuerer fehlt",
        "unfinished": "{interval}: begann {when} und ist nicht fertig", "errors": "{interval}: Lauf vom {when} endete mit Fehlern",
        "warnings": "{interval}: Lauf vom {when} endete mit Warnungen", "missing": "{name}: fehlt im neuesten Backup",
        "stale": "{name}: veraltet, zuletzt geändert {when}", "small": "{name}: verdächtig klein, {size}",
        "shrunk": "{name}: geschrumpft von {before} auf {size}", "disk": "Backup-Platte zu {percent:.0f} % voll",
        "inodes": "Backup-Platte: {percent:.0f} % der Inodes belegt",
        "problem_title": "Backup: bitte nachsehen", "public": "Bitte die Backups ansehen.",
        "again_title": "Backups wieder in Ordnung", "fine_title": "Alle Backups in Ordnung",
        "summary": "Letzter Lauf {when}, {count} von {count} Inhalten frisch, Platte zu {percent:.0f} % voll.",
        "summary_files": "{count} von {count} Inhalten frisch, Platte zu {percent:.0f} % voll.",
    },
}
language = "en"


def t(name: str, /, **values) -> str:
    return TEXTS[language][name].format(**values)


def log(text: str) -> None:
    print(text, flush=True)


def megabytes(size: float) -> str:
    return f"{size / 1e6:.1f} MB" if size >= 100_000 else f"{size:.0f} bytes"


def fetch_status(command: list[str], attempts: int, pause: float) -> tuple[dict | None, str]:
    """Runs the command. Several attempts, because a restart or a hiccup is not a broken backup."""
    reason = ""
    for attempt in range(attempts):
        if attempt:
            time.sleep(pause)
        try:
            done = subprocess.run(command, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
            if done.returncode == 0:
                return json.loads(done.stdout), ""
            reason = (done.stderr.strip().splitlines() or [f"exit code {done.returncode}"])[-1][:200]
        except subprocess.TimeoutExpired:
            reason = "timeout"
        except (OSError, ValueError) as error:
            reason = str(error)[:200]
        log(f"attempt {attempt + 1}: {reason}")
    return None, reason


def find_problems(status: dict, config: dict) -> list[dict]:
    """Every problem has a key, a text, and says whether it is about the backup itself (urgent) or can wait."""
    problems = []

    def add(key: str, urgent: bool, text: str) -> None:
        problems.append({"key": key, "urgent": urgent, "text": text})

    def when(timestamp: float) -> str:
        zone = dt.timezone(dt.timedelta(seconds=status["utc_offset"]))
        return dt.datetime.fromtimestamp(timestamp, zone).strftime("%d.%m. %H:%M" if language == "de" else "%d %b %H:%M")

    # The first interval is the one that fetches data. The others only move old snapshots around, so they can wait.
    intervals = config.get("max_run_age_hours", {})
    first = next(iter(intervals), None)
    for interval, max_hours in intervals.items():
        run, urgent = status["runs"].get(interval), interval == first
        if not run:
            add(f"run {interval}", urgent, t("never", interval=interval))
            continue
        if status["now"] - run["started"] > max_hours * HOUR:
            add(f"run {interval}", urgent, t("old", interval=interval, when=when(run["started"])))
        if run["result"] != "ok":
            text = t(run["result"], interval=interval, when=when(run["started"]))
            details = [e for e in run["errors"] if "completed, but" not in e]
            add(f"result {interval}", urgent and run["result"] != "warnings", "\n".join([text] + ["  " + e for e in details[:4]]))

    # Files are judged by the start of the last run, so the hour of this check does not matter. Without runs, by the time now.
    last_run = (status["runs"].get(first) or {}).get("started")
    reference = last_run or status["now"]
    found = {f["name"]: f for f in status["files"]}
    for name, limits in config["files"].items():
        file = found.get(name) or {}
        newest, previous = file.get("newest"), file.get("previous")
        if not newest:
            add(f"file {name}", True, t("missing", name=name))
        elif "max_age_hours" in limits and reference - newest["modified"] > limits["max_age_hours"] * HOUR:
            add(f"file {name}", True, t("stale", name=name, when=when(newest["modified"])))
        elif newest["size"] < limits.get("min_bytes", 1):
            add(f"file {name}", True, t("small", name=name, size=megabytes(newest["size"])))
        elif previous and newest["size"] < previous["size"] / 2:
            add(f"file {name}", True, t("shrunk", name=name, before=megabytes(previous["size"]), size=megabytes(newest["size"])))

    for key in ("disk", "inodes"):
        if status[f"{key}_used_percent"] >= config["disk_warn_percent"]:
            add(key, False, t(key, percent=status[f"{key}_used_percent"]))
    if not problems:
        status["summary"] = t("summary" if last_run else "summary_files", when=when(reference), count=len(config["files"]),
                              percent=status["disk_used_percent"])
        log(status["summary"])
    return problems


class Channel:
    """One ntfy server and topic."""

    def __init__(self, name: str, settings: dict, dry_run: bool):
        self.name, self.settings, self.dry_run = name, settings, dry_run

    def send(self, title: str, message: str, priority: int, tag: str) -> bool:
        if self.dry_run:
            log(f"[dry run] {self.name}, priority {priority}: {title}\n{message}")
            return True
        body = {"topic": self.settings["topic"], "title": title, "message": message, "priority": priority, "tags": [tag]}
        request = urllib.request.Request(self.settings["url"], data=json.dumps(body).encode(), headers={"User-Agent": "backup-watch"})
        if self.settings.get("token"):
            request.add_header("Authorization", f"Bearer {self.settings['token']}")
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                response.read(100_000)
        except (OSError, ValueError) as error:
            log(f"sending through {self.name} failed: {getattr(error, 'reason', error)}")
            return False
        log(f"sent through {self.name}: {title}")
        return True


def report(problems: list[dict], summary: str, own: Channel, public: Channel, state: dict, now: float) -> bool:
    """Returns False if something had to be said and nobody could be told."""
    keys = sorted(p["key"] for p in problems)
    if problems:
        urgent = any(p["urgent"] for p in problems)
        # What can wait is repeated once a week, a broken backup every day.
        if not urgent and keys == state.get("told") and now - state.get("told_at", 0) < 7 * DAY - HOUR:
            return True
        text = "\n".join("• " + p["text"] for p in sorted(problems, key=lambda p: not p["urgent"]))[:3500]
        log(text)
        delivered = own.send(t("problem_title"), text, 4 if urgent else 3, "warning") or public.send(
            t("problem_title"), t("public"), 4, "warning")
        if delivered:
            state.update(told=keys, told_at=now)
        return delivered
    if state.get("told"):
        title, priority = t("again_title"), 3
    elif now - state.get("fine_at", 0) >= 7 * DAY - HOUR:
        title, priority = t("fine_title"), 2
    else:
        return True
    if own.send(title, summary, priority, "white_check_mark"):
        state.pop("told", None)
        state.pop("told_at", None)
        state["fine_at"] = now
        return True
    return False


def heartbeat(url: str) -> None:
    """Tells an outside service that this script ran to its end. The address is a secret, so it is never logged."""
    if not url:
        return
    for attempt in range(3):
        if attempt:
            time.sleep(5)
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "backup-watch"})
            with urllib.request.urlopen(request, timeout=10) as response:
                answer = response.read(200).decode(errors="replace").strip()
        except (OSError, ValueError) as error:
            log(f"heartbeat failed: {type(error).__name__} {getattr(error, 'code', '')}")
            continue
        log("heartbeat sent" if answer == "OK" else f"heartbeat: unexpected answer {answer!r}, is the address right?")
        return


def main() -> int:
    global language
    arguments = [a for a in sys.argv[1:] if a != "--dry-run"]
    dry_run = "--dry-run" in sys.argv
    if len(arguments) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    config = json.loads(pathlib.Path(arguments[0]).read_text())
    language = config.get("language", "en")
    if language not in TEXTS:
        raise SystemExit(f"unknown language: {language}")
    state_file = pathlib.Path(arguments[1]) / "state.json"
    try:
        state = {} if dry_run else json.loads(state_file.read_text())
    except (FileNotFoundError, ValueError):
        state = {}

    # {credentials} in the command stands for the directory of the config: systemd puts key and known_hosts there as well.
    here = str(pathlib.Path(arguments[0]).parent)
    command = [part.replace("{credentials}", here) for part in config["status_command"]]
    status, reason = fetch_status(command, config.get("attempts", 3), config.get("pause_seconds", 300))
    if status is None:
        problems = [{"key": "unreachable", "urgent": True, "text": t("unreachable", reason=reason)}]
        summary = ""
    else:
        problems = find_problems(status, config)
        summary = status.get("summary", "")

    own, public = Channel("own ntfy", config["own"], dry_run), Channel("public ntfy", config["public"], dry_run)
    delivered = report(problems, summary, own, public, state, dt.datetime.now().timestamp())
    if dry_run:
        return 0
    temporary = state_file.with_suffix(".new")
    temporary.write_text(json.dumps(state, indent=2, ensure_ascii=False))
    temporary.replace(state_file)
    if delivered:
        heartbeat(config.get("heartbeat", ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
