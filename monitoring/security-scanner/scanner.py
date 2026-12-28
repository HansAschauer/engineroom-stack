#!/usr/bin/env python3
"""Compares what runs on your servers with published security advisories, and reports through ntfy.

Fixed rules decide, nothing else: is our version affected, how serious is it, can it be reached from outside,
is it already being exploited? Every few hours from a systemd timer. Python 3.11 or newer, standard library only.
At the end it calls the "heartbeat" address, if there is one, unless a message could not be delivered.

  scanner.py CONFIG STATE_DIR                          one run
  scanner.py CONFIG STATE_DIR --dry-run                prints messages instead of sending them, saves nothing
  scanner.py CONFIG STATE_DIR --dry-run --inventory F  reads the version list from file F instead of asking the servers
"""
import argparse
import datetime as dt
import json
import pathlib
import re
import subprocess
import sys
import time
import urllib.request

from texts import LANGUAGES, t, use
from versions import affected, fixed_in_own_branch, has_upper_limit, key, nearest_fix

DAY = 24 * 3600
RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1}
KEV = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
LIMITS = {  # defaults, "limits" in the config file overrides them
    "urgent_reminder_days": 3, "silent_source_days": 1, "silent_source_reminder_days": 7, "sign_of_life_days": 7,
    "reboot_due_days": 2, "many_packages": 30, "end_of_life_days_ahead": 90}
# Warnings of the German BSI, in German. Sorted by number, so by first publication. The RSS feed is no use: 250 entries, and on days when old notices are refreshed
# that is less than an hour.
BSI = "https://wid.cert-bund.de/content/public/securityAdvisory?size=200&sort=name,desc"


def log(text: str) -> None:
    print(text, flush=True)


def read_config(path: pathlib.Path) -> dict:
    config = json.loads(path.read_text())
    unknown = set(config.get("limits", {})) - set(LIMITS)
    if unknown:
        raise SystemExit(f"unknown limits in {path}: {', '.join(sorted(unknown))}")
    config["limits"] = {**LIMITS, **config.get("limits", {})}
    if config.setdefault("language", "en") not in LANGUAGES:
        raise SystemExit(f"unknown language in {path}: {config['language']}")
    exposures = [s["exposure"] for s in config["services"]]
    exposures += [e for s in config["servers"] for e in s.get("exposure", {}).values()]
    if wrong := set(exposures) - {"public", "login", "internal"}:
        raise SystemExit(f"unknown exposure in {path}: {', '.join(sorted(wrong))}")
    return config


def fetch(url: str, *, body: dict | None = None, token: str = "", limit: int = 30_000_000) -> bytes:
    request = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None)
    request.add_header("User-Agent", "security-scanner")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=30) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("answer too large")
    return data


def clean(text: str, length: int = 160) -> str:
    """Foreign text on one line, without control characters."""
    text = " ".join("".join(c if c.isprintable() else " " for c in str(text or "")).split())
    return text if len(text) <= length else text[:length - 1] + "…"


class Sources:
    """Fetches, and remembers what failed. A source that fails must never look like 'nothing found'."""

    def __init__(self):
        self.failed: dict[str, str] = {}
        self.answered: set[str] = set()

    def get(self, name: str, function, default):
        try:
            result = function()
        except Exception as error:  # whatever is wrong with one source, the others still count
            self.failed[name] = clean(error) or type(error).__name__
            log(f"{name}: {self.failed[name]}")
            return default
        self.answered.add(name)
        return result


def inventory(server: dict) -> dict:
    command = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-i", server["key"], server["ssh"]]
    result = subprocess.run(command, capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)
    if result.returncode:
        raise RuntimeError(clean(result.stderr) or f"ssh ended with {result.returncode}")
    data = json.loads(result.stdout)
    if data.get("format") != 1:
        raise ValueError("unknown format")
    data["exposure"] = server.get("exposure", {})  # overrides the exposure of single services on this server
    return data


def github_advisories(repository: str, pages: int = 3) -> list[dict]:
    result: list[dict] = []
    url = f"https://api.github.com/repos/{repository}/security-advisories?state=published&sort=published&direction=desc&per_page=100"
    for _ in range(pages):
        request = urllib.request.Request(url, headers={"User-Agent": "security-scanner", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(request, timeout=30) as response:
            page = json.load(response)
            following = re.search(r'<([^>]+)>; rel="next"', response.headers.get("Link", ""))
        if not isinstance(page, list):
            raise ValueError("unexpected answer")
        result += page
        if not following or not following.group(1).startswith("https://api.github.com/"):
            break
        url = following.group(1)
    return result


def releases(settings: dict) -> list[dict]:
    base = {"github": "https://api.github.com/repos/", "codeberg": "https://codeberg.org/api/v1/repos/"}[settings["host"]]
    size = "per_page" if settings["host"] == "github" else "limit"
    found = json.loads(fetch(f"{base}{settings['repository']}/releases?{size}=30"))
    return [r for r in found if not r.get("prerelease") and not r.get("draft") and re.fullmatch(r"v?\d+(\.\d+)+", r["tag_name"])]


def service_version(service: dict, container: dict) -> str:
    if "variable" in service:
        text = container["variables"].get(service["variable"], "").rpartition(":")[2]  # "1:11.8.2+maria" -> "11.8.2+maria"
    else:
        text = container["image"].partition("@")[0].rpartition(":")[2]
    found = re.match(r"v?(\d+(?:\.\d+)+)", text)
    return found.group(1) if found else ""


def installations(config: dict, inventories: list[dict]) -> tuple[list[dict], list[str]]:
    """Every program we know how to check, once per server and version. And the containers nobody checks."""
    found: dict[tuple, dict] = {}
    unwatched = []

    def add(service: dict, server: dict, version: str, where: str, built: str) -> None:
        name = server["host"]["name"]
        entry = found.setdefault((service["name"], name, version), {
            "service": service, "server": name, "version": version, "where": [], "built": built,
            "exposure": server.get("exposure", {}).get(service.get("part_of", service["name"]), service["exposure"])})
        entry["where"].append(where)
        entry["built"] = min(entry["built"], built) if built else entry["built"]

    for server in inventories:
        for container in server["containers"]:
            matching = [s for s in config["services"] if "image" in s and re.search(s["image"], container["image"])]
            for service in matching:
                version = service_version(service, container)
                if version:
                    add(service, server, version, container["name"], container["built"])
                for app, app_version in container.get("apps", {}).items():
                    if app in service.get("apps", {}):
                        app_service = {**service, "name": t("app", service=service["name"], app=service["apps"][app]),
                                       "packages": f"^{re.escape(service['apps'][app])}$", "eol": None, "part_of": service["name"]}
                        add(app_service, server, app_version, container["name"], "")
            if not any(service_version(s, container) for s in matching):
                if not re.search(config.get("not_checked_on_purpose") or "$^", container["image"]):
                    unwatched.append(f"{container['name']} ({server['host']['name']})")
        for service in config["services"]:
            version = server["host"]["software"].get(service.get("software", ""), "")
            if version:
                add(service, server, version, "", "")
    return list(found.values()), unwatched


def judge(installation: dict, advisory: dict) -> tuple[bool | None, str]:
    """Affected (or None for 'cannot tell'), and the version with the fix."""
    packages = re.compile(installation["service"].get("packages", "."), re.IGNORECASE)
    version = installation["version"]
    results, fixes, limited = [], [], False
    for entry in advisory.get("vulnerabilities") or []:
        name = ((entry.get("package") or {}).get("name") or "").strip()
        if name and not packages.search(name):
            continue
        vulnerable, patched = entry.get("vulnerable_version_range") or "", entry.get("patched_versions") or ""
        result = affected(version, vulnerable, patched)
        results.append(result)
        fixes.append(patched)
        limited = limited or (result is True and has_upper_limit(vulnerable, patched))
    if True in results and fixed_in_own_branch(version, fixes):
        return False, ""
    if True in results:
        # ">= 7.2" without any fix would stay true forever, so it only counts if it is newer than our build.
        return (True if limited else None), nearest_fix(version, fixes)
    if False in results or not results:
        return False, ""
    return None, ""


def advisory_findings(config: dict, installed: list[dict], sources: Sources, exploited: set[str]) -> list[dict]:
    findings = []
    accepted = {a["id"]: a for a in config.get("accepted", [])}
    today = dt.date.today().isoformat()
    advisories: dict[str, list[dict]] = {}
    for installation in installed:
        service = installation["service"]
        repository = service.get("advisories")
        if not repository:
            continue
        if repository not in advisories:
            advisories[repository] = sources.get(f"GitHub {repository}", lambda: github_advisories(repository), [])
        for advisory in advisories[repository]:
            result, fix = judge(installation, advisory)
            if result is False:
                continue
            published = (advisory.get("published_at") or "")[:10]
            if result is None and (not installation["built"] or published <= installation["built"]):
                continue  # unreadable, but older than our build
            exception = accepted.get(advisory["ghsa_id"])
            if exception and exception.get("until", "9999") >= today:
                continue
            identifiers = {advisory["ghsa_id"], advisory.get("cve_id") or ""}
            is_exploited = bool(identifiers & exploited)
            severity = advisory.get("severity") if advisory.get("severity") in RANK else "high"  # unknown counts as serious
            urgent = result is True and (is_exploited or (RANK[severity] >= 3 and installation["exposure"] == "public"))
            where = ", ".join(sorted(filter(None, installation["where"]))) or t("host")
            findings.append({
                "key": f"{advisory['ghsa_id']}|{installation['server']}|{service['name']}|{installation['version']}",
                "urgent": urgent, "priority": 5 if is_exploited or severity == "critical" else 4,
                "group": t("group", program=service["name"], version=installation["version"], server=installation["server"]), "rank": RANK[severity],
                "text": (f"[{t(severity)}{t('exploited') if is_exploited else ''}{t('unclear') if result is None else ''}] "
                         + clean(advisory.get("summary")) + (t("fixed_in", fix=fix) if fix else t("no_fix") if result else "")),
                "kind": "check" if result is None else "update" if fix else "wait", "fix": fix, "exploited": is_exploited,
                "severity": severity, "exposure": installation["exposure"],
                "where": where, "link": f"https://github.com/{repository}/security/advisories/{advisory['ghsa_id']}"})
    return findings


def release_findings(installed: list[dict], sources: Sources) -> list[dict]:
    """For projects that publish no advisories: a newer release in our own branch."""
    findings = []
    for installation in installed:
        settings = installation["service"].get("releases")
        if not settings:
            continue
        name = f"Releases {settings['repository']}"
        mine, depth = installation["version"], settings["branch_depth"]
        newer = [r for r in sources.get(name, lambda: releases(settings), [])
                 if key(r["tag_name"].lstrip("v")) > key(mine) and key(r["tag_name"].lstrip("v"))[0][:depth] == key(mine)[0][:depth]]
        if newer:
            newest = max(newer, key=lambda r: key(r["tag_name"].lstrip("v")))["tag_name"]
            finding = simple(f"release|{installation['server']}|{installation['service']['name']}|{newest}",
                             t("group", program=installation["service"]["name"], version=mine, server=installation["server"]),
                             t("release", version=newest), settings.get("notes", ""), kind="release")
            if settings.get("alert") and installation["exposure"] == "public":
                finding.update(urgent=True, priority=4, rank=3)
            findings.append(finding)
    return findings


def simple(identifier: str, group: str, text: str, link: str = "", rank: int = 2, kind: str = "plan", exploited: bool = False) -> dict:
    return {"kind": kind, "exploited": exploited, "key": identifier, "urgent": False, "priority": 3, "group": group, "rank": rank, "text": text, "where": "", "link": link}


def host_findings(inventories: list[dict], now: float, limits: dict) -> list[dict]:
    findings = []
    for server in inventories:
        host = server["host"]
        since = host["reboot_required_since"]
        if since and now - since > limits["reboot_due_days"] * DAY:
            findings.append(simple(f"reboot|{host['name']}", host["name"], t("reboot", n=round((now - since) / DAY))))
        waiting = host["packages_waiting"]
        docker = [p for p in waiting if re.match(r"docker-ce$|containerd\.io$|docker\.io$", p)]
        if docker:
            findings.append(simple(f"docker|{host['name']}", host["name"], t("docker", packages=", ".join(docker))))
        if len(waiting) >= limits["many_packages"]:
            findings.append(simple(f"packages|{host['name']}", host["name"], t("packages", n=len(waiting)), rank=1))
    return findings


def end_of_life_findings(installed: list[dict], inventories: list[dict], sources: Sources, now: float, limits: dict) -> list[dict]:
    wanted = [(i["service"]["eol"], i["version"], i["service"]["name"], i["server"]) for i in installed if i["service"].get("eol")]
    wanted += [(s["host"]["os"], s["host"]["os_version"], s["host"]["os"].capitalize(), s["host"]["name"])
               for s in inventories if s["host"]["os"] in ("ubuntu", "debian")]
    soon = dt.datetime.fromtimestamp(now + limits["end_of_life_days_ahead"] * DAY).date().isoformat()
    findings = []
    lists: dict[str, list] = {}
    for product, version, name, server in wanted:
        if product not in lists:
            lists[product] = sources.get(f"endoflife.date {product}", lambda: json.loads(fetch(f"https://endoflife.date/api/{product}.json")), [])
        cycle = next((c for c in lists[product] if (version + ".").startswith(str(c["cycle"]) + ".")), None)
        end = cycle["eol"] if cycle else False
        if end is True or (isinstance(end, str) and end <= soon):
            text = t("unsupported") if end is True else t("support_ended" if end < dt.date.today().isoformat() else "support_ends", date=end)
            findings.append(simple(f"eol|{server}|{name}|{cycle['cycle']}", t("group", program=name, version=version, server=server), text))
    return findings


def bsi_findings(config: dict, exploited: set[str]) -> list[dict]:
    """New serious notices about programs that have no better source. They do not say whether our version is affected."""
    names = re.compile(config["bsi_words"], re.IGNORECASE)
    notices = json.loads(fetch(BSI))["content"]
    if len(notices) < 100:
        raise ValueError(f"only {len(notices)} notices, expected 200")
    findings = []
    for notice in notices:
        number, title = notice["name"], notice["title"]
        severity = {"hoch": "high", "kritisch": "critical"}.get(notice["classification"])
        if not severity or not names.search(title) or not re.fullmatch(r"WID-SEC-\d+-\d+", number):
            continue
        known = t("exploited") if exploited & set(notice.get("cves") or []) else ""
        findings.append(simple(f"bsi|{number}", f"BSI: {clean(title.partition(':')[0], 60)}",
                               f"[{t(severity)}{known}] {clean(title.partition(':')[2])}{t('not_compared')}",
                               f"https://wid.cert-bund.de/portal/wid/securityadvisory?name={number}", rank=4 if known else 3,
                               kind="check", exploited=bool(known)))
    return findings


def exploited_vulnerabilities() -> set[str]:
    return {entry["cveID"] for entry in json.loads(fetch(KEV))["vulnerabilities"]}


class Channel:
    def __init__(self, settings: dict, dry_run: bool):
        self.settings, self.dry_run, self.failed = settings, dry_run, False

    def send(self, title: str, message: str, priority: int, tag: str, link: str = "") -> bool:
        if self.dry_run:
            log(f"\n--- {self.settings['name']}, priority {priority}: {title}\n{message}" + (f"\n    {link}" if link else ""))
            return True
        body = {"topic": self.settings["topic"], "title": title, "message": message, "priority": priority, "tags": [tag]}
        if link:
            body["click"] = link
        try:
            fetch(self.settings["url"], body=body, token=self.settings.get("token", ""))
        except (OSError, ValueError) as error:
            log(f"sending through {self.settings['name']} failed: {getattr(error, 'reason', error)}")
            self.failed = True
            return False
        log(f"sent through {self.settings['name']}: {title}")
        return True


def listing(findings: list[dict], limit: int = 3500) -> str:
    """Grouped by program, most serious first, short enough for one ntfy message (4096 bytes)."""
    groups: dict[str, list[dict]] = {}
    for finding in sorted(findings, key=lambda f: -f["rank"]):
        groups.setdefault(finding["group"], []).append(finding)
    lines, shown = [], 0
    for group, members in groups.items():
        block = [group + ":"] + [f"• {m['text']}" for m in members[:5]]
        if len(members) > 5:
            block.append("• " + t("more", n=len(members) - 5))
        if len("\n".join(lines + block).encode()) > limit:
            lines.append(t("more_programs", n=len(groups) - shown))
            break
        lines += block
        shown += 1
    return "\n".join(lines)


def digest(new: list[dict], urgent_open: int, silent: int = 0) -> tuple[str, str, int]:
    """Title, text and priority of the daily summary: first the verdict, then what to do, one line per program."""
    to_check = [f for f in new if f["kind"] == "check"]
    if any(f["exploited"] for f in to_check):
        verdict, priority = "exploited", 4
    elif urgent_open:
        verdict, priority = "open", 3
    elif any(f["rank"] >= 3 for f in to_check):
        verdict, priority = "check", 3
    else:
        verdict, priority = "calm", 2
    title, text = t(f"{verdict}_title", n=urgent_open), t(f"{verdict}_text")
    if silent:
        title += t("incomplete")
        text += "\n" + t("incomplete_text", n=silent)

    lines = [text]
    sections: dict[str, list[str]] = {"check": [], "update": [], "wait": [], "plan": []}
    groups: dict[str, list[dict]] = {}
    for finding in sorted(new, key=lambda f: -f["rank"]):
        groups.setdefault(finding["group"], []).append(finding)
    for group, members in groups.items():
        holes = [f for f in members if f["kind"] in ("update", "wait")]
        if holes:
            fixes = sorted((f["fix"] for f in holes if f["fix"]), key=key)
            open_ones = sum(not f["fix"] for f in holes)
            line = f"• {group}: " + t("holes", n=len(holes), severity=t(holes[0]["severity"]), exposure=t(holes[0]["exposure"]))
            if fixes:
                line += t("newer", fix=fixes[-1])
                if open_ones:
                    line += t("without_fix", n=open_ones)
            sections["update" if fixes else "wait"].append(line)
        unclear = [f for f in members if f["kind"] == "check"]
        sections["check"] += [f"• {group}: {f['text']}" for f in unclear[:3]]
        if len(unclear) > 3:
            sections["check"].append(f"• {group}: " + t("more", n=len(unclear) - 3))
        sections["update"] += [f"• {group}: {f['text']}" for f in members if f["kind"] == "release"]
        sections["plan"] += [f"• {group}: {f['text']}" for f in members if f["kind"] == "plan"]

    for name, entries in sections.items():
        if entries:
            lines += ["", t(f"section_{name}") + ":"] + entries
    text = ""
    for number, line in enumerate(lines):
        if len((text + line).encode()) > 3500:
            text += t("more_journal", n=sum(rest.startswith("•") for rest in lines[number:]))
            break
        text += line + "\n"
    return title, text.strip(), priority


def report(findings: list[dict], unwatched: list[str], sources: Sources, state: dict, own: Channel, public: Channel | None, now: float,
           limits: dict) -> None:
    seen = state.setdefault("seen", {})

    # 1. Urgent: at once, and again every few days until it is fixed. A message counts only once it was delivered.
    due = [f for f in findings if f["urgent"] and now - seen.get(f["key"], 0) >= limits["urgent_reminder_days"] * DAY]
    groups: dict[str, list[dict]] = {}
    for finding in due:
        groups.setdefault(finding["group"], []).append(finding)
    alarmed = False
    for group, members in groups.items():
        first = max(members, key=lambda f: (f["priority"], f["rank"]))
        if own.send(t("urgent_title", group=group), listing(members), first["priority"], "rotating_light", first["link"]):
            seen.update({f["key"]: now for f in members})
        alarmed = True
    if alarmed and public and now - state.get("public_at", 0) >= DAY:
        if public.send(t("public_title"), t("public_text"), 4, "warning"):
            state["public_at"] = now

    # 2. Everything else that is new: once a day.
    if now - state.get("digest_at", 0) >= DAY - 3600:
        new = [f for f in findings if not f["urgent"] and f["key"] not in seen]
        title, text, priority = digest(new, sum(f["urgent"] for f in findings), len(sources.failed))
        if not new or own.send(title, text, priority, "mag", new[0]["link"] if len(new) == 1 else ""):
            seen.update({f["key"]: now for f in new})
            state["digest_at"] = now

    # 3. Sources that have not answered for a while.
    failing = state.setdefault("failing", {})
    for name in list(failing):
        if name in sources.answered:
            del failing[name]
    for name in sources.failed:
        failing.setdefault(name, {"since": now, "told": 0})
    silent = [n for n, f in failing.items() if now - f["since"] >= limits["silent_source_days"] * DAY
              and now - f["told"] >= limits["silent_source_reminder_days"] * DAY]
    if silent and own.send(t("silent_title"), t("silent_text") + "\n" + "\n".join(silent), 4, "warning"):
        for name in silent:
            failing[name]["told"] = now

    # 4. Now and then: still alive, and what is open.
    if now - state.get("sign_of_life_at", 0) >= limits["sign_of_life_days"] * DAY:
        text = t("alive_text", answered=len(sources.answered), failed=len(sources.failed),
                 urgent=sum(f["urgent"] for f in findings), other=sum(not f["urgent"] for f in findings))
        if unwatched:
            text += "\n" + t("unwatched", names=", ".join(unwatched))
        if own.send(t("alive_title"), text[:3500], 2, "eyes"):
            state["sign_of_life_at"] = now

    # Forget what is fixed, so that it is reported again should it come back. Not if a source is missing today.
    if not sources.failed:
        current = {f["key"] for f in findings}
        state["seen"] = {k: t for k, t in seen.items() if k in current or (k.startswith("bsi|") and now - t < 30 * DAY)}


def heartbeat(url: str) -> None:
    """Tells an outside service that this script ran to its end. The address is a secret, so it is never logged."""
    if not url:
        return
    for attempt in range(3):
        if attempt:
            time.sleep(5)
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "security-scanner"})
            with urllib.request.urlopen(request, timeout=10) as response:
                answer = response.read(200).decode(errors="replace").strip()
        except (OSError, ValueError) as error:
            log(f"heartbeat failed: {type(error).__name__} {getattr(error, 'code', '')}")
            continue
        log("heartbeat sent" if answer == "OK" else f"heartbeat: unexpected answer {answer!r}, is the address right?")
        return


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("config", type=pathlib.Path)
    parser.add_argument("state_dir", type=pathlib.Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--inventory", type=pathlib.Path, action="append")
    options = parser.parse_args()
    if options.inventory and not options.dry_run:
        parser.error("--inventory only works together with --dry-run")
    config = read_config(options.config)
    use(config["language"])
    state_file = options.state_dir / "state.json"
    state = {}
    if state_file.exists() and not options.dry_run:
        state = json.loads(state_file.read_text())

    now = dt.datetime.now().timestamp()
    sources = Sources()
    if options.inventory:
        inventories = [json.loads(path.read_text()) for path in options.inventory]
    else:
        found = [sources.get(f"Server {s['name']}", lambda: inventory(s), None) for s in config["servers"]]
        inventories = [i for i in found if i]
    installed, unwatched = installations(config, inventories)
    exploited = sources.get("CISA KEV", exploited_vulnerabilities, set())
    findings = advisory_findings(config, installed, sources, exploited)
    findings += release_findings(installed, sources)
    findings += host_findings(inventories, now, config["limits"])
    findings += end_of_life_findings(installed, inventories, sources, now, config["limits"])
    if config.get("bsi_words"):
        findings += sources.get("BSI", lambda: bsi_findings(config, exploited), [])
    findings = list({f["key"]: f for f in findings}.values())
    log(f"{len(installed)} installations, {len(findings)} findings, {len(sources.failed)} sources failed")
    for finding in findings:
        log(f"{'URGENT ' if finding['urgent'] else ''}{finding['group']}: {finding['text']} {finding['where']} {finding['link']}")

    public = Channel(config["public"], options.dry_run) if "public" in config else None
    own = Channel(config["own"], options.dry_run)
    report(findings, unwatched, sources, state, own, public, now, config["limits"])
    if not options.dry_run:
        temporary = state_file.with_suffix(".new")
        temporary.write_text(json.dumps(state, indent=1, ensure_ascii=False))
        temporary.replace(state_file)
        if not own.failed:  # an undelivered message must not look like "all is well" from outside
            heartbeat(config.get("heartbeat", ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
