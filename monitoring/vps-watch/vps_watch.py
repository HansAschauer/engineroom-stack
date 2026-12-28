#!/usr/bin/env python3
"""Watches the VPS from outside. Runs on another machine, every few minutes, from a systemd timer.

Three jobs:
  1. Can our own ntfy be reached? If not, several times in a row: message through the public ntfy.sh.
  2. Once a day: are the certificates valid, and for how long? Message through our own ntfy.
  3. Once a week: a quiet sign of life on both channels. If it stops coming, this script is broken.
At the end it calls the "heartbeat" address, if there is one (healthchecks.io, for example). It leaves that out if a message was
due and could not be delivered, so that the silence raises the alarm.

The public channel only ever carries fixed sentences without host names: anybody who knows the topic can read it.
Python 3.10 or newer, standard library only. CONFIG is JSON, see config.json.example.

  vps_watch.py CONFIG STATE_DIR              one run, as the timer does it
  vps_watch.py CONFIG STATE_DIR --dry-run    prints messages instead of sending them, does every check, saves nothing
"""

import datetime as dt
import json
import pathlib
import smtplib
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request

DAY = 24 * 3600

TEXTS = {
    "en": {
        "invalid": "{target}: not valid ({reason})", "unreadable": "{target}: could not be checked ({reason})",
        "expires": "{target}: expires in {days:.0f} days", "none": "no certificate could be read",
        "summary": "{count} certificates checked, the next one expires in {days:.0f} days ({target})",
        "back_title": "The server is back", "back": "It could not be reached for about {minutes:.0f} minutes.",
        "down_title": "The server cannot be reached", "down": "Its own message service does not answer. Please have a look.",
        "certificates_title": "Certificates: please have a look", "certificates": "Details are in the journal of the watching machine.",
        "alive_title": "The watcher is running", "alive": "Weekly test message.",
        "public_broken_title": "Emergency channel broken", "public_broken": "The test message through the public ntfy server did not go out.",
        "own_broken_title": "Message service broken", "own_broken": "It answers, but does not accept messages.",
    },
    "de": {
        "invalid": "{target}: ungültig ({reason})", "unreadable": "{target}: nicht prüfbar ({reason})",
        "expires": "{target}: läuft in {days:.0f} Tagen ab", "none": "kein Zertifikat lesbar",
        "summary": "{count} Zertifikate geprüft, das nächste läuft in {days:.0f} Tagen ab ({target})",
        "back_title": "Server wieder da", "back": "Er war etwa {minutes:.0f} Minuten nicht erreichbar.",
        "down_title": "Server nicht erreichbar", "down": "Der eigene Meldedienst antwortet nicht. Bitte nachsehen.",
        "certificates_title": "Zertifikate: bitte nachsehen", "certificates": "Details stehen im Journal des Überwachungsrechners.",
        "alive_title": "Überwachung läuft", "alive": "Wöchentliche Testmeldung.",
        "public_broken_title": "Notfallkanal gestört", "public_broken": "Die Testmeldung über den öffentlichen ntfy-Server ging nicht hinaus.",
        "own_broken_title": "Meldedienst gestört", "own_broken": "Er antwortet, nimmt aber keine Meldung an.",
    },
}
language = "en"


def t(name: str, **values) -> str:
    return TEXTS[language][name].format(**values)


def log(text: str) -> None:
    print(text, flush=True)


def http_json(url: str, *, token: str = "", body: dict | None = None, timeout: float = 15) -> dict:
    request = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None)
    request.add_header("User-Agent", "vps-watch")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read(100_000))


class Channel:
    """One ntfy server and topic."""

    def __init__(self, name: str, settings: dict, dry_run: bool):
        self.name = name
        self.url = settings["url"].rstrip("/")
        self.topic = settings["topic"]
        self.token = settings.get("token", "")
        self.dry_run = dry_run

    def problem(self) -> str:
        """Empty if the server answers, otherwise the reason."""
        try:
            health = http_json(f"{self.url}/v1/health")
        except (OSError, ValueError) as error:  # URLError, timeouts and TLS errors are OSErrors
            return str(getattr(error, "reason", error)) or type(error).__name__
        return "" if health.get("healthy") is True else "answers, but reports itself as not healthy"

    def send(self, title: str, message: str, priority: int, tag: str) -> bool:
        if self.dry_run:
            log(f"[dry run] {self.name}, priority {priority}: {title} | {message}")
            return True
        body = {"topic": self.topic, "title": title, "message": message, "priority": priority, "tags": [tag]}
        try:
            http_json(self.url, token=self.token, body=body)
        except (OSError, ValueError) as error:
            log(f"sending through {self.name} failed: {getattr(error, 'reason', error)}")
            return False
        log(f"sent through {self.name}: {title}")
        return True


def certificate_days_left(target: str) -> float:
    """Connects like a client would, checks chain and host name. target is host:port or smtp://host:port (STARTTLS)."""
    starttls = target.startswith("smtp://")
    host, _, port = target.removeprefix("smtp://").rpartition(":")
    context = ssl.create_default_context()
    if starttls:
        with smtplib.SMTP(host, int(port), timeout=15) as client:
            client.starttls(context=context)
            certificate = client.sock.getpeercert()
    else:
        with socket.create_connection((host, int(port)), timeout=15) as raw:
            with context.wrap_socket(raw, server_hostname=host) as connection:
                certificate = connection.getpeercert()
    expires = ssl.cert_time_to_seconds(certificate["notAfter"])
    return (expires - dt.datetime.now(dt.timezone.utc).timestamp()) / DAY


def check_certificates(targets: list[str], warn_days: float) -> tuple[list[str], str]:
    """Returns the problems, and one line about the certificate that expires first."""
    problems, days = [], {}
    for target in targets:
        try:
            days[target] = certificate_days_left(target)
        except ssl.SSLCertVerificationError as error:
            problems.append(t("invalid", target=target, reason=error.verify_message))
        except (OSError, ValueError, smtplib.SMTPException) as error:
            problems.append(t("unreadable", target=target, reason=str(error) or type(error).__name__))
        else:
            if days[target] < warn_days:
                problems.append(t("expires", target=target, days=days[target]))
    if not days:
        return problems, t("none")
    first = min(days, key=days.get)
    return problems, t("summary", count=len(days), days=days[first], target=first)


def watch_reachability(own: Channel, public: Channel, state: dict, now: float, failures_needed: int) -> bool:
    """Job 1. Returns True if our own ntfy can be used."""
    reason = own.problem()
    if not reason:
        if state.get("alerted_at"):
            minutes = (now - state["down_since"]) / 60
            if not public.send(t("back_title"), t("back", minutes=minutes), 3, "white_check_mark"):
                return True  # keep the state, so that the all-clear is tried again
        for key in ("failures", "down_since", "alerted_at"):
            state.pop(key, None)
        return True

    if public.problem():
        # Neither server answers: most likely this machine's own internet connection. Nothing to report, and nobody to report to.
        log(f"own ntfy: {reason}. The public one does not answer either, so this does not count.")
        return False
    state["failures"] = state.get("failures", 0) + 1
    state.setdefault("down_since", now)
    log(f"own ntfy: {reason} (failure {state['failures']})")
    if state["failures"] >= failures_needed and now - state.get("alerted_at", 0) >= DAY:
        if public.send(t("down_title"), t("down"), 5, "rotating_light"):
            state["alerted_at"] = now
    return False


def daily_certificates(own: Channel, public: Channel, state: dict, now: float, config: dict) -> None:
    """Job 2. Counts as done only once a warning has been delivered."""
    if now - state.get("certificates_at", 0) < DAY:
        return
    problems, summary = check_certificates(config["targets"], config["warn_days"])
    log(summary)
    state["certificate_summary"] = summary
    if problems:
        text = "\n".join(problems)
        log(text)
        delivered = own.send(t("certificates_title"), text, 4, "warning") or public.send(
            t("certificates_title"), t("certificates"), 4, "warning")
        if not delivered:
            return
    state["certificates_at"] = now


def weekly_sign_of_life(own: Channel, public: Channel, state: dict, now: float) -> None:
    """Job 3. Also proves that token, topics and phone still work."""
    if now - state.get("sign_of_life_at", 0) < 7 * DAY:
        return
    own_ok = own.send(t("alive_title"), state.get("certificate_summary", ""), 2, "eyes")
    public_ok = public.send(t("alive_title"), t("alive"), 2, "eyes")
    if own_ok and public_ok:
        state["sign_of_life_at"] = now
    elif own_ok:
        own.send(t("public_broken_title"), t("public_broken"), 4, "warning")
    elif public_ok:
        public.send(t("own_broken_title"), t("own_broken"), 4, "warning")
    if own_ok != public_ok:
        state["sign_of_life_at"] = now - 6 * DAY  # try again tomorrow, not in five minutes


def heartbeat(url: str) -> None:
    """Tells an outside service that this script ran to its end. The address is a secret, so it is never logged."""
    if not url:
        return
    for attempt in range(3):
        if attempt:
            time.sleep(5)
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "vps-watch"})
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
        state = json.loads(state_file.read_text())
    except (FileNotFoundError, ValueError):
        state = {}
    if dry_run:
        state = {}

    own = Channel("own ntfy", config["own"], dry_run)
    public = Channel("public ntfy", config["public"], dry_run)
    now = dt.datetime.now(dt.timezone.utc).timestamp()
    if watch_reachability(own, public, state, now, config["reachability"]["failures_needed"]):
        daily_certificates(own, public, state, now, config["certificates"])
        weekly_sign_of_life(own, public, state, now)
        delivered = now - state.get("certificates_at", 0) < DAY
    else:
        delivered = "alerted_at" in state  # until then somebody has to notice the silence

    if not dry_run:
        temporary = state_file.with_suffix(".new")
        temporary.write_text(json.dumps(state, indent=2, ensure_ascii=False))
        temporary.replace(state_file)
        if delivered:
            heartbeat(config.get("heartbeat", ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
