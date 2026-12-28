#!/usr/bin/env python3
"""Prints the state of the backups as JSON. Changes nothing, takes no arguments.

Runs where the backups are, as the only command that the SSH key of backup-watch may start.
Reads /etc/backup-status.json. Knows two kinds of backups:

  - rsnapshot ("intervals" is set): how the last runs ended, from the log, and the files in the newest snapshot.
  - plain directories (no "intervals"): the newest file that matches each pattern.

For any other backup program, write your own script that prints the same JSON. The README describes it.
"""

import glob
import json
import lzma
import gzip
import os
import re
import sys
import time

LINE = re.compile(r"^\[(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)\] (.*)$")
START = re.compile(r"rsnapshot (?:.* )?(\w+): started$")


def log_lines(path):
    """The log, preceded by its last two rotated files: right after a rotation the log itself is empty."""
    # log-20261225.xz or log.2.gz, depending on how logrotate is set up. The date of the file gives the order in both cases.
    rotated = sorted(glob.glob(path + "-[0-9]*") + glob.glob(path + ".[0-9]*"), key=os.path.getmtime)[-2:]
    for name in rotated + [path]:
        opener = lzma.open if name.endswith(".xz") else gzip.open if name.endswith(".gz") else open
        try:
            with opener(name, "rt", encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    yield line.rstrip("\n")
        except (OSError, EOFError, lzma.LZMAError):
            continue


def epoch(text):
    return time.mktime(time.strptime(text, "%Y-%m-%dT%H:%M:%S"))


def last_runs(lines, config_name, intervals):
    """For each interval the last run: when it started, how it ended, and its error lines."""
    runs, current = {}, None
    for line in lines:
        match = LINE.match(line)
        if not match:
            continue
        stamp, text = match.groups()
        begun = START.search(text)
        if begun:
            current = None
            # With a "-c" in the log line, several configurations may share one log. Without one, it is the default configuration.
            named = re.search(r" -c (\S+) ", text)
            if named and config_name and named.group(1) != config_name:
                continue
            if begun.group(1) in intervals:
                current = runs[begun.group(1)] = {"started": epoch(stamp), "finished": None, "result": "unfinished", "errors": []}
            continue
        if current is None:
            continue
        if "completed" in text:
            current["finished"] = epoch(stamp)
            current["result"] = ("ok" if text.endswith("completed successfully")
                                 else "warnings" if text.endswith("some warnings") else "errors")
            current = None
        elif "ERROR" in text or text.startswith("WARNING"):
            if len(current["errors"]) < 20:
                current["errors"].append(re.sub(r"^\S*rsnapshot .*?\w+: (?=ERROR|WARNING)", "", text)[:200])
    return runs


def matching(root, pattern):
    """All files that match, newest first."""
    found = []
    for name in glob.glob(os.path.join(root, pattern)):
        try:
            info = os.stat(name)
        except OSError:
            continue
        found.append({"modified": info.st_mtime, "size": info.st_size})
    return sorted(found, key=lambda f: f["modified"], reverse=True)


def files(config):
    """Newest and previous state of every file. In a snapshot directory, that is the same file in the snapshot before."""
    root, result = config["snapshots"], []
    for item in config["files"]:
        if config.get("intervals"):
            first = config["intervals"][0]
            newest = matching(os.path.join(root, first + ".0"), item["path"])[:1]
            previous = matching(os.path.join(root, first + ".1"), item["path"])[:1]
        else:
            found = matching(root, item["path"])
            newest, previous = found[:1], found[1:2]
        result.append({"name": item["name"], "newest": newest[0] if newest else None, "previous": previous[0] if previous else None})
    return result


def main():
    with open("/etc/backup-status.json" if len(sys.argv) < 2 else sys.argv[1], encoding="utf-8") as handle:
        config = json.load(handle)
    disk = os.statvfs(config["snapshots"])
    runs = last_runs(log_lines(config["log"]), config.get("rsnapshot_config"), config["intervals"]) if config.get("intervals") else {}
    print(json.dumps({
        "now": time.time(),
        "utc_offset": time.localtime().tm_gmtoff,
        "runs": runs,
        "files": files(config),
        "disk_used_percent": round(100.0 * (disk.f_blocks - disk.f_bfree) / (disk.f_blocks - disk.f_bfree + disk.f_bavail), 1),
        "inodes_used_percent": round(100.0 * (disk.f_files - disk.f_ffree) / disk.f_files, 1) if disk.f_files else 0,
    }))


if __name__ == "__main__":
    main()
