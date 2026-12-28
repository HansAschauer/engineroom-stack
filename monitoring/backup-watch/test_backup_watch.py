"""python3 -B -m unittest test_backup_watch   (nothing leaves this machine)"""
import copy, gzip, http.server, json, lzma, os, pathlib, tempfile, threading, unittest
from unittest import mock

import backup_status
import backup_watch
from backup_watch import DAY, HOUR

C = "/usr/bin/rsnapshot -c /etc/r.conf"
NOW = 1_800_000_000.0
CONFIG = {"max_run_age_hours": {"daily": 26, "weekly": 170}, "disk_warn_percent": 85,
          "files": {"db": {"max_age_hours": 12, "min_bytes": 1000}}}
GOOD = {"now": NOW, "utc_offset": 3600, "disk_used_percent": 68.0, "inodes_used_percent": 11.0,
        "runs": {"daily": {"started": NOW - 6 * HOUR, "finished": NOW - 5 * HOUR, "result": "ok", "errors": []},
                 "weekly": {"started": NOW - 3 * DAY, "finished": NOW - 3 * DAY, "result": "ok", "errors": []}},
        "files": [{"name": "db", "newest": {"modified": NOW - 8 * HOUR, "size": 5000}, "previous": {"modified": NOW - 32 * HOUR, "size": 5000}}]}


class FakeChannel:
    def __init__(self): self.up, self.sent = True, []
    def send(self, title, message, priority, tag):
        if self.up: self.sent.append((title, message, priority))
        return self.up


class Problems(unittest.TestCase):
    def setUp(self):
        self.status = copy.deepcopy(GOOD)
        p = mock.patch.object(backup_watch, "log"); p.start(); self.addCleanup(p.stop)
    def keys(self): return [p["key"] for p in backup_watch.find_problems(self.status, CONFIG)]

    def test_good(self): self.assertEqual(self.keys(), [])
    def test_not_started(self):
        self.status["runs"]["daily"]["started"] -= DAY; self.assertIn("run daily", self.keys())
    def test_no_run(self): del self.status["runs"]["daily"]; self.assertIn("run daily", self.keys())
    def test_errors(self): self.status["runs"]["daily"]["result"] = "errors"; self.assertEqual(self.keys(), ["result daily"])
    def test_unfinished(self): self.status["runs"]["daily"]["result"] = "unfinished"; self.assertEqual(self.keys(), ["result daily"])
    def test_old_data_in_a_new_snapshot(self):
        self.status["files"][0]["newest"]["modified"] -= DAY; self.assertEqual(self.keys(), ["file db"])
    def test_missing(self): self.status["files"][0]["newest"] = None; self.assertEqual(self.keys(), ["file db"])
    def test_unknown_to_server(self): self.status["files"] = []; self.assertEqual(self.keys(), ["file db"])
    def test_empty_dump(self): self.status["files"][0]["newest"]["size"] = 20; self.assertEqual(self.keys(), ["file db"])
    def test_shrunk(self): self.status["files"][0]["newest"]["size"] = 2000; self.assertEqual(self.keys(), ["file db"])
    def test_disk(self): self.status["disk_used_percent"] = 86; self.assertEqual(self.keys(), ["disk"])
    def test_other_interval_names(self):
        runs = self.status["runs"]
        self.status["runs"] = {"alpha": runs["daily"], "beta": runs["weekly"]}
        config = CONFIG | {"max_run_age_hours": {"alpha": 26, "beta": 170}}
        self.assertEqual(backup_watch.find_problems(self.status, config), [])
        runs["daily"]["result"] = runs["weekly"]["result"] = "errors"
        self.assertEqual([p["urgent"] for p in backup_watch.find_problems(self.status, config)], [True, False])
    def test_without_runs_files_count_from_now(self):
        self.status["runs"] = {}
        config = {k: v for k, v in CONFIG.items() if k != "max_run_age_hours"}
        self.assertEqual(backup_watch.find_problems(self.status, config), [])
        self.assertNotIn("run", self.status["summary"])
        self.status["files"][0]["newest"]["modified"] -= 5 * HOUR
        self.assertEqual([p["key"] for p in backup_watch.find_problems(self.status, config)], ["file db"])
    def test_file_without_age_limit(self):
        self.status["files"][0]["newest"]["modified"] -= 99 * DAY
        config = CONFIG | {"files": {"db": {}}}
        self.assertEqual(backup_watch.find_problems(self.status, config), [])
        self.status["files"][0]["newest"]["size"] = 0
        self.assertEqual([p["key"] for p in backup_watch.find_problems(self.status, config)], ["file db"])
    def test_texts_complete(self): self.assertEqual(set(backup_watch.TEXTS["en"]), set(backup_watch.TEXTS["de"]))
    def test_all_texts_german(self):
        with mock.patch.object(backup_watch, "language", "de"):
            self.status["runs"]["daily"].update(result="errors", errors=["ERROR: x"], started=NOW - 3 * DAY)
            self.status["runs"]["weekly"]["result"] = "warnings"
            self.status["files"][0]["newest"]["size"] = 20; self.status["inodes_used_percent"] = 99
            self.assertEqual(len(backup_watch.find_problems(self.status, CONFIG)), 5)


class Report(unittest.TestCase):
    def setUp(self):
        self.own, self.public, self.state = FakeChannel(), FakeChannel(), {}
        p = mock.patch.object(backup_watch, "log"); p.start(); self.addCleanup(p.stop)
    def run_(self, problems, now): return backup_watch.report(problems, "s", self.own, self.public, self.state, now)
    BAD, LATER = [{"key": "a", "urgent": True, "text": "x"}], [{"key": "disk", "urgent": False, "text": "y"}]

    def test_fine_weekly(self):
        for day in range(15): self.assertTrue(self.run_([], NOW + day * DAY + (day % 3) * 60))
        self.assertEqual(len(self.own.sent), 3)
    def test_daily_until_repaired(self):
        for day in range(3): self.run_(self.BAD, NOW + day * DAY)
        self.run_([], NOW + 3 * DAY); self.run_([], NOW + 4 * DAY)
        self.assertEqual([s[0] for s in self.own.sent], [backup_watch.t("problem_title")] * 3 + [backup_watch.t("again_title")])
    def test_disk_weekly_but_new_problem_at_once(self):
        for day in range(3): self.run_(self.LATER, NOW + day * DAY)
        self.assertEqual(len(self.own.sent), 1)
        self.run_(self.LATER + self.BAD, NOW + 3 * DAY); self.assertEqual(len(self.own.sent), 2)
    def test_public_has_no_details(self):
        self.own.up = False; self.assertTrue(self.run_(self.BAD, NOW))
        self.assertNotIn("x", self.public.sent[0][1].split())
    def test_nobody_told(self):
        self.own.up = self.public.up = False; self.assertFalse(self.run_(self.BAD, NOW)); self.assertEqual(self.state, {})


class Status(unittest.TestCase):
    def runs(self, *lines): return backup_status.last_runs(lines, "/etc/r.conf", ["daily", "weekly"])
    def test_errors_and_other_configs(self):
        r = self.runs(f"[2026-12-13T03:20:01] {C} daily: started",
                      f"[2026-12-13T03:21:02] {C} daily: ERROR: /usr/bin/rsync returned 255 while processing root@h:/x/",
                      '[2026-12-13T03:21:03] WARNING: Rolling back "h"',
                      f"[2026-12-13T03:32:54] {C} daily: ERROR: {C} daily: completed, but with some errors",
                      "[2026-12-13T04:00:00] /usr/bin/rsnapshot -c /etc/other.conf daily: started",
                      "[2026-12-13T04:01:00] /usr/bin/rsnapshot -c /etc/other.conf daily: completed successfully")
        self.assertEqual(r["daily"]["result"], "errors"); self.assertEqual(len(r["daily"]["errors"]), 2)
    def test_died(self):
        r = self.runs(f"[2026-12-13T03:20:01] {C} daily: started", f"[2026-12-13T03:30:00] {C} weekly: started",
                      f"[2026-12-13T03:31:00] {C} weekly: completed successfully")
        self.assertEqual((r["daily"]["result"], r["weekly"]["result"]), ("unfinished", "ok"))
    def test_without_dash_c_and_with_options(self):
        r = backup_status.last_runs(["[2026-12-13T03:20:01] /usr/bin/rsnapshot -q alpha: started",
                                     "[2026-12-13T03:21:02] /usr/bin/rsnapshot -q alpha: ERROR: x failed",
                                     "[2026-12-13T03:22:00] /usr/bin/rsnapshot -q alpha: ERROR: /usr/bin/rsnapshot -q alpha: completed, but with some errors",
                                     "[2026-12-13T04:20:01] /usr/bin/rsnapshot beta: started",
                                     "[2026-12-13T04:22:00] /usr/bin/rsnapshot beta: completed successfully"], None, ["alpha", "beta"])
        self.assertEqual((r["alpha"]["result"], r["alpha"]["errors"], r["beta"]["result"]), ("errors", ["ERROR: x failed"], "ok"))
    def test_rotated_with_numbers(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "log")
            for age, (name, opener) in enumerate([("log", open), ("log.1", open), ("log.2.gz", gzip.open), ("log.3.gz", gzip.open)]):
                with opener(os.path.join(d, name), "wt") as f: f.write("%d\n" % age)
                os.utime(os.path.join(d, name), (NOW - age * DAY, NOW - age * DAY))
            self.assertEqual(list(backup_status.log_lines(p)), ["2", "1", "0"])
    def test_plain_directory(self):
        with tempfile.TemporaryDirectory() as d:
            for name, age, size in (("a.gz", 0, 30), ("b.gz", 1, 20), ("c.gz", 2, 10)):
                with open(os.path.join(d, name), "wb") as f: f.write(b"x" * size)
                os.utime(os.path.join(d, name), (NOW - age * DAY, NOW - age * DAY))
            found = backup_status.files({"snapshots": d, "files": [{"name": "db", "path": "*.gz"}, {"name": "gone", "path": "*.zip"}]})
        self.assertEqual((found[0]["newest"]["size"], found[0]["previous"]["size"]), (30, 20))
        self.assertIsNone(found[1]["newest"])
    def test_examples_fit_together(self):
        here = pathlib.Path(__file__).parent
        status, watch = (json.loads((here / n).read_text()) for n in ("backup-status.json.example", "config.json.example"))
        self.assertEqual([f["name"] for f in status["files"]], list(watch["files"]))
        self.assertEqual(status["intervals"], list(watch["max_run_age_hours"]))
    def test_rotated_log(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "log"); open(p, "w").close()
            with lzma.open(p + "-20261225.xz", "wt") as f: f.write("old line\n")
            self.assertEqual(list(backup_status.log_lines(p)), ["old line"])


class WholeRun(unittest.TestCase):
    """main() with a fake ntfy and a fake heartbeat server; the status comes from a file."""
    def setUp(self):
        self.got = got = []
        self.reject = False
        outer = self
        class H(http.server.BaseHTTPRequestHandler):
            def reply(self, code, text): self.send_response(code); self.end_headers(); self.wfile.write(text)
            def do_GET(self): got.append(self.path); self.reply(200, b"OK")
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if outer.reject: return self.reply(403, b"{}")
                got.append(body["topic"]); self.reply(200, b"{}")
            def log_message(self, *a): pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.dir = pathlib.Path(d.name)
        url = f"http://127.0.0.1:{server.server_port}"
        self.config = CONFIG | {"language": "de", "attempts": 2, "pause_seconds": 0, "own": {"url": url, "topic": "own", "token": "x"},
                                "public": {"url": url, "topic": "public"}, "heartbeat": url + "/beat",
                                "status_command": ["cat", "{credentials}/status"]}
        self.lines = []
        p = mock.patch.object(backup_watch, "log", self.lines.append); p.start(); self.addCleanup(p.stop)
    def go(self, *extra):
        self.got.clear(); (self.dir / "config.json").write_text(json.dumps(self.config))
        with mock.patch.object(backup_watch.sys, "argv", ["x", str(self.dir / "config.json"), str(self.dir), *extra]):
            self.assertEqual(backup_watch.main(), 0)
        return list(self.got)
    def test_all(self):
        self.assertEqual(self.go(), ["own", "/beat"])          # status missing: server unreachable
        (self.dir / "status").write_text(json.dumps(GOOD))
        self.assertEqual(self.go("--dry-run"), [])
        self.assertEqual(self.go(), ["own", "/beat"])          # fine again
        self.assertEqual(self.go(), ["/beat"])                 # silent
        (self.dir / "status").write_text("not json")
        self.reject = True
        self.assertEqual(self.go(), [])                        # nobody can be told: no heartbeat
        self.assertNotIn("/beat", " ".join(self.lines))        # the address never reaches the log


if __name__ == "__main__":
    unittest.main()
