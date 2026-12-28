"""Tests with two fake ntfy servers on localhost. Nothing leaves this machine.

  python3 -m unittest test_vps_watch -v
"""

import http.server
import json
import pathlib
import tempfile
import threading
import unittest
from unittest import mock

import vps_watch
from vps_watch import DAY, Channel


class FakeNtfy:
    def __init__(self):
        self.up, self.accepts, self.messages = True, True, []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def answer(self, code, body):
                self.send_response(code)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def do_GET(self):
                self.answer(200 if outer.up else 502, {"healthy": outer.up})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if outer.up and outer.accepts:
                    outer.messages.append(body | {"auth": self.headers.get("Authorization")})
                    self.answer(200, {})
                else:
                    self.answer(403 if outer.up else 502, {})

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.settings = {"url": f"http://127.0.0.1:{self.server.server_port}", "topic": "t"}

    def titles(self):
        return [m["title"] for m in self.messages]


class Watch(unittest.TestCase):
    def setUp(self):
        self.fake_own, self.fake_public = FakeNtfy(), FakeNtfy()
        self.own = Channel("own", self.fake_own.settings | {"token": "tk"}, False)
        self.public = Channel("public", self.fake_public.settings, False)
        self.state, self.now = {}, 1_800_000_000.0
        self.addCleanup(self.fake_own.server.server_close)
        self.addCleanup(self.fake_public.server.server_close)
        self.addCleanup(self.fake_own.server.shutdown)
        self.addCleanup(self.fake_public.server.shutdown)
        silence = mock.patch.object(vps_watch, "log")
        silence.start()
        self.addCleanup(silence.stop)

    def reach(self, times=1):
        for _ in range(times):
            result = vps_watch.watch_reachability(self.own, self.public, self.state, self.now, 3)
            self.now += 300
        return result

    def test_all_good_is_silent(self):
        self.assertTrue(self.reach(5))
        self.assertEqual(self.fake_public.messages, [])

    def test_short_failure_is_silent(self):
        self.fake_own.up = False
        self.reach(2)
        self.fake_own.up = True
        self.reach()
        self.fake_own.up = False
        self.reach(2)
        self.assertEqual(self.fake_public.messages, [])

    def test_outage_alerts_once_repeats_daily_and_reports_recovery(self):
        self.fake_own.up = False
        self.reach(20)
        self.assertEqual(self.fake_public.titles(), ["The server cannot be reached"])
        self.now += DAY
        self.reach(3)
        self.assertEqual(len(self.fake_public.messages), 2)
        self.fake_own.up = True
        self.reach(3)
        self.assertEqual(self.fake_public.titles()[2:], ["The server is back"])
        self.assertEqual(self.state, {})

    def test_home_internet_down_does_not_count(self):
        self.fake_own.up = self.fake_public.up = False
        self.reach(20)
        self.fake_public.up = True
        self.reach(2)
        self.assertEqual(self.fake_public.messages, [])

    def test_undelivered_alert_is_retried(self):
        self.fake_own.up = self.fake_public.accepts = False
        self.reach(5)
        self.fake_public.accepts = True
        self.reach()
        self.assertEqual(self.fake_public.titles(), ["The server cannot be reached"])

    def certificates(self, days):
        def fake(target):
            if isinstance(days[target], Exception):
                raise days[target]
            return days[target]

        with mock.patch.object(vps_watch, "certificate_days_left", fake):
            vps_watch.daily_certificates(self.own, self.public, self.state, self.now, {"targets": list(days), "warn_days": 14})

    def test_certificates(self):
        self.certificates({"a:443": 60, "b:443": 30})
        self.assertEqual(self.fake_own.messages, [])
        self.assertIn("30 days (b:443)", self.state["certificate_summary"])
        self.certificates({"a:443": 1})  # same day: not checked again
        self.assertEqual(self.fake_own.messages, [])
        self.now += DAY
        self.certificates({"a:443": 5, "b:443": ConnectionRefusedError("refused"), "c:443": 80})
        text = self.fake_own.messages[0]["message"]
        self.assertIn("a:443: expires in 5 days", text)
        self.assertIn("b:443: could not be checked", text)
        self.assertNotIn("c:443", text)
        self.assertEqual(self.fake_own.messages[0]["auth"], "Bearer tk")

    def test_certificate_warning_falls_back_without_details(self):
        self.fake_own.accepts = False
        self.certificates({"secret-host:443": 5})
        self.assertEqual(len(self.fake_public.messages), 1)
        self.assertNotIn("secret-host", json.dumps(self.fake_public.messages))

    def test_undelivered_certificate_warning_is_retried(self):
        self.fake_own.accepts = self.fake_public.accepts = False
        self.certificates({"a:443": 5})
        self.fake_own.accepts = True
        self.certificates({"a:443": 5})
        self.assertEqual(len(self.fake_own.messages), 1)

    def life(self):
        vps_watch.weekly_sign_of_life(self.own, self.public, self.state, self.now)

    def test_sign_of_life(self):
        self.life()
        self.now += 3 * DAY
        self.life()
        self.assertEqual((len(self.fake_own.messages), len(self.fake_public.messages)), (1, 1))
        self.now += 4 * DAY
        self.life()
        self.assertEqual((len(self.fake_own.messages), len(self.fake_public.messages)), (2, 2))

    def test_broken_token_is_reported_on_the_public_channel(self):
        self.fake_own.accepts = False
        self.life()
        self.now += 300
        self.life()
        self.assertEqual(self.fake_public.titles(), ["The watcher is running", "Message service broken"])

    def test_same_texts_in_every_language(self):
        for name, texts in vps_watch.TEXTS.items():
            self.assertEqual(texts.keys(), vps_watch.TEXTS["en"].keys(), name)

    def full_run(self, directory):
        config = {"own": self.fake_own.settings, "public": self.fake_public.settings, "reachability": {"failures_needed": 3},
                  "certificates": {"warn_days": 14, "targets": ["a:443"]}, "heartbeat": "https://hc.example.com/secret"}
        path = pathlib.Path(directory) / "config.json"
        path.write_text(json.dumps(config))
        with mock.patch.object(vps_watch, "heartbeat") as beat, mock.patch.object(vps_watch, "certificate_days_left", lambda t: 60), \
                mock.patch.object(vps_watch.sys, "argv", ["x", str(path), directory]):
            vps_watch.main()
        return beat.call_count

    def test_heartbeat_only_if_all_is_well_or_the_alarm_went_out(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(self.full_run(directory), 1)
            self.fake_own.up = self.fake_public.accepts = False
            self.assertEqual([self.full_run(directory) for _ in range(4)], [0, 0, 0, 0])
            self.fake_public.accepts = True
            self.assertEqual(self.full_run(directory), 1)
            self.fake_own.up = True
            self.assertEqual(self.full_run(directory), 1)


if __name__ == "__main__":
    unittest.main()
