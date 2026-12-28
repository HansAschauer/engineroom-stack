"""Real version fields from real advisories, plus the reporting rules. Run with: python3 -m unittest"""
import json
import pathlib
import string
import tempfile
import unittest
from unittest import mock

import scanner
import texts
from versions import affected, key


def advisory(*lines, **more):
    entries = [{"package": {"name": name}, "vulnerable_version_range": bad, "patched_versions": good} for name, bad, good in lines]
    return {"ghsa_id": "GHSA-test", "severity": "high", "summary": "Test", "published_at": "2026-12-01T00:00:00Z",
            "vulnerabilities": entries, **more}


def installation(version, exposure="public", built="2026-06-01", packages="."):
    return {"service": {"name": "X", "advisories": "x/x", "packages": packages}, "server": "s", "version": version,
            "where": ["c"], "built": built, "exposure": exposure}


class Versions(unittest.TestCase):
    def check(self, vulnerable, patched, bad=(), good=()):
        for version in bad:
            self.assertIs(affected(version, vulnerable, patched), True, version)
        for version in good:
            self.assertIs(affected(version, vulnerable, patched), False, version)

    def test_order(self):
        ordered = ["9.2.0-rc1", "9.2.0-rc2", "9.2.0", "9.2.1", "9.10.0"]
        self.assertEqual(sorted(reversed(ordered), key=key), ordered)

    def test_traefik_one_branch(self):
        self.check(">= v3.0.0, <= v3.7.22", "v3.7.23", bad=["3.7.22", "3.1.0"], good=["3.7.23", "2.9.1", "3.8.3"])
        self.check(">= v2.4.10, <= v2.11.64", "v2.11.65", bad=["2.9.1"], good=["2.11.65", "3.7.23"])

    def test_valkey_one_limit_per_branch(self):
        self.check("<= 9.2.0-rc2, <= 9.1.3, <= 9.0.7, <= 8.1.11", "9.2.0, 9.1.4, 9.0.8, 8.1.12",
                   bad=["9.0.7", "9.1.3", "7.0.0"], good=["9.0.8", "9.0.9", "9.2.2", "9.1.4"])

    def test_nextcloud_limits_in_the_other_field(self):
        self.check(">= 33.0.0, >= 34.0.0, >= 35.0.0", "33.0.11, 34.0.6, 35.0.3",
                   bad=["34.0.5", "33.0.10", "35.0.0"], good=["34.0.6", "34.0.9", "33.0.11", "35.0.4", "29.0.1"])

    def test_nextcloud_typo_in_operator(self):
        self.check(">= 32.0.0, >= 33.0.0, => 34.0.0", "32.0.13, 33.0.7, 34.0.2", bad=["34.0.1"], good=["34.0.2"])

    def test_swapped_fields(self):
        self.check("28.0.13, 29.0.10, 30.0.3", ">= 28.0.0, >= 29.0.0, >= 30.0.0", bad=["29.0.9"], good=["29.0.10", "34.0.9"])

    def test_ranges_in_words(self):
        self.check("7.2.10 and below, 8.0.5 and below", "7.2.11 and above, 8.0.6 and above", bad=["8.0.5", "7.2.1"], good=["8.0.6", "9.0.0"])
        self.check("2.0 - 2024.06.54", "2024.06.55", bad=["2024.06.50"], good=["2024.06.60"])

    def test_single_version(self):
        self.check("v3.2.2", "v3.2.4", bad=["3.2.2", "3.2.3"], good=["3.2.4", "3.5.0"])

    def test_no_fix_yet(self):
        self.check("<= 32.8.8", "", bad=["31.0.0"], good=["33.0.9"])

    def test_git_commit_is_unreadable(self):
        self.assertIsNone(affected("2024.06.60", "<b6103c0b6a6a0f243a3e607b0db48cf150825c89", "b6103c0b6a6a0f243a3e607b0db48cf150825c89"))
        self.assertIsNone(affected("1.0.0", "", ""))


class Judging(unittest.TestCase):
    PHP = advisory(("php-src", "< 8.3.36", "8.3.36"), ("php-src", "< 8.4.27", "8.4.27"), ("php-src", "< 8.5.12", "8.5.12"))

    def test_one_line_per_branch(self):
        self.assertEqual(scanner.judge(installation("8.4.29"), self.PHP), (False, ""))
        self.assertEqual(scanner.judge(installation("8.4.26"), self.PHP), (True, "8.4.27"))
        self.assertEqual(scanner.judge(installation("8.5.13"), self.PHP), (False, ""))

    def test_other_packages_do_not_count(self):
        runc = advisory(("github.com/opencontainers/runc", "<=1.4.0-rc.2", "1.4.0-rc.3"), ("github.com/opencontainers/selinux", "<=1.12.0", "1.13.0"))
        self.assertEqual(scanner.judge(installation("1.4.0", packages="runc$"), runc), (False, ""))

    def test_no_limit_at_all(self):
        self.assertEqual(scanner.judge(installation("8.2.0"), advisory(("redis-server", ">= 7.2", "TBD")))[0], None)

    def findings(self, installed, entry, exploited=frozenset(), accepted=()):
        sources = scanner.Sources()
        original, scanner.github_advisories = scanner.github_advisories, lambda repository: [entry]
        self.addCleanup(setattr, scanner, "github_advisories", original)
        return scanner.advisory_findings({"accepted": list(accepted)}, [installed], sources, set(exploited))

    def test_urgency(self):
        self.assertTrue(self.findings(installation("8.4.26"), self.PHP)[0]["urgent"])
        self.assertFalse(self.findings(installation("8.4.26", "internal"), self.PHP)[0]["urgent"])
        self.assertFalse(self.findings(installation("8.4.26"), {**self.PHP, "severity": "medium"})[0]["urgent"])
        exploited = self.findings(installation("8.4.26", "internal"), {**self.PHP, "cve_id": "CVE-1", "severity": "low"}, {"CVE-1"})[0]
        self.assertEqual((exploited["urgent"], exploited["priority"]), (True, 5))
        self.assertTrue(self.findings(installation("8.4.26"), {**self.PHP, "severity": None})[0]["urgent"])  # unknown is serious

    def test_unreadable_only_if_newer_than_our_build(self):
        entry = advisory(("Mailu", "<934ee98cebea9271f54a28e07b51ea0e2c608e0e", "master"))
        self.assertEqual(len(self.findings(installation("1.0.0", built="2026-06-01"), entry)), 1)
        self.assertEqual(self.findings(installation("1.0.0", built="2026-12-20"), entry), [])

    def test_accepted_until(self):
        self.assertEqual(self.findings(installation("8.4.26"), self.PHP, accepted=[{"id": "GHSA-test"}]), [])
        self.assertEqual(len(self.findings(installation("8.4.26"), self.PHP, accepted=[{"id": "GHSA-test", "until": "2020-01-01"}])), 1)


class Configuration(unittest.TestCase):
    SERVER = {"host": {"name": "s", "software": {}}, "containers": [
        {"name": "forge", "image": "codeberg.org/forgejo/forgejo:15.0.14", "built": "2026-12-01", "variables": {}}]}
    SERVICE = {"name": "Forgejo", "image": "forgejo/forgejo", "exposure": "public",
               "releases": {"host": "codeberg", "repository": "forgejo/forgejo", "branch_depth": 1, "alert": True}}

    def releases(self, server):
        config = {"services": [self.SERVICE], "not_checked_on_purpose": "whoami"}
        installed, unwatched = scanner.installations(config, [server])
        self.assertEqual(unwatched, [])
        original, scanner.releases = scanner.releases, lambda settings: [{"tag_name": t} for t in ("v17.0.5", "v15.0.15", "v15.0.14")]
        self.addCleanup(setattr, scanner, "releases", original)
        return scanner.release_findings(installed, scanner.Sources())

    def test_new_release_alerts(self):
        finding, = self.releases(self.SERVER)
        self.assertTrue(finding["urgent"])
        self.assertIn("v15.0.15", finding["text"])  # our branch, not 17

    def test_exposure_per_server(self):
        finding, = self.releases({**self.SERVER, "exposure": {"Forgejo": "internal"}})
        self.assertFalse(finding["urgent"])

    def test_example_is_valid(self):
        config = scanner.read_config(pathlib.Path(__file__).with_name("config.json.example"))
        self.assertEqual(config["limits"], scanner.LIMITS)

    def test_unknown_language(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
            file.write('{"language": "xx", "services": [], "servers": []}')
            file.flush()
            self.assertRaises(SystemExit, scanner.read_config, pathlib.Path(file.name))

    def test_typo_in_limits(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
            file.write('{"limits": {"remindr": 1}, "services": [], "servers": []}')
            file.flush()
            self.assertRaises(SystemExit, scanner.read_config, pathlib.Path(file.name))


class Bsi(unittest.TestCase):
    def answer(self, *notices, filler=200):
        everything = list(notices) + [{"name": "WID-SEC-2026-1", "title": "Other: x", "classification": "hoch", "cves": []}] * filler
        original, scanner.fetch = scanner.fetch, lambda url: json.dumps({"content": everything}).encode()
        self.addCleanup(setattr, scanner, "fetch", original)
        return scanner.bsi_findings({"bsi_words": "^(nginx|MariaDB)"}, {"CVE-1"})

    def test_filter(self):
        nginx = {"name": "WID-SEC-2026-1234", "title": "nginx: Mehrere Schwachstellen", "classification": "hoch", "cves": ["CVE-1"]}
        found = self.answer(nginx, {**nginx, "name": "WID-SEC-2026-1235", "classification": "mittel"})
        self.assertEqual([f["key"] for f in found], ["bsi|WID-SEC-2026-1234"])
        self.assertIn("already being exploited", found[0]["text"])

    def test_short_answer_is_an_error(self):
        self.assertRaises(ValueError, self.answer, filler=3)


class Languages(unittest.TestCase):
    def test_same_texts_and_values_in_every_language(self):
        def values(text):
            parts = text if isinstance(text, tuple) else (text,)
            return len(parts), {name for part in parts for _, name, _, _ in string.Formatter().parse(part) if name}

        for name, language in texts.LANGUAGES.items():
            self.assertEqual(language.keys(), texts.ENGLISH.keys(), name)
            for key_, text in language.items():
                self.assertEqual(values(text), values(texts.ENGLISH[key_]), f"{name}: {key_}")

    def test_german(self):
        texts.use("de")
        self.addCleanup(texts.use, "en")
        self.assertEqual(texts.t("reboot", n=1), "Neustart nötig, seit mindestens 1 Tag")
        self.assertEqual(scanner.digest([Reporting.NORMAL], 0)[0], "Nichts Dringendes, neue Hinweise")


class FakeChannel:
    def __init__(self, works=True):
        self.works, self.sent = works, []

    def send(self, title, message, priority, tag, link=""):
        if self.works:
            self.sent.append((title, message, priority))
        return self.works


class Heartbeat(unittest.TestCase):
    """main() without any service to check: only the messages are due."""
    def run_main(self, fetch):
        with tempfile.TemporaryDirectory() as directory:
            config = json.loads((pathlib.Path(__file__).parent / "config.json.example").read_text())
            config |= {"servers": [], "services": [], "heartbeat": "https://hc.example.com/secret"}
            path = pathlib.Path(directory) / "config.json"
            path.write_text(json.dumps(config))
            with mock.patch.object(scanner, "heartbeat") as beat, mock.patch.object(scanner, "fetch", fetch), \
                    mock.patch.object(scanner, "exploited_vulnerabilities", set), mock.patch.object(scanner, "log"), \
                    mock.patch.object(scanner.sys, "argv", ["x", str(path), directory]):
                scanner.main()
            return beat.call_count

    def test_only_if_the_messages_were_delivered(self):
        self.assertEqual(self.run_main(lambda *a, **k: "{}"), 1)
        self.assertEqual(self.run_main(mock.Mock(side_effect=OSError("refused"))), 0)


class Reporting(unittest.TestCase):
    URGENT = {"key": "a", "urgent": True, "priority": 5, "group": "X 1.0", "rank": 4, "text": "hole", "where": "", "link": "",
              "kind": "update", "fix": "1.1", "exploited": False, "severity": "high", "exposure": "internal"}
    NORMAL = {**URGENT, "key": "b", "urgent": False, "priority": 3, "text": "small"}
    NOW = 1_800_000_000

    def run_report(self, findings, state, own=None, hours=0, sources=None):
        own, public = own or FakeChannel(), FakeChannel()
        scanner.report(findings, [], sources or scanner.Sources(), state, own, public, self.NOW + hours * 3600, scanner.LIMITS)
        return [title for title, _, _ in own.sent], public.sent

    def test_urgent_once_then_reminder(self):
        state = {}
        own, public = self.run_report([self.URGENT], state)
        self.assertIn("Security hole: X 1.0", own)
        self.assertNotIn("X 1.0", str(public))  # the public channel names nothing
        self.assertEqual(len(public), 1)
        self.assertEqual(self.run_report([self.URGENT], state, hours=3), ([], []))
        self.assertIn("Security hole: X 1.0", self.run_report([self.URGENT], state, hours=73)[0])

    def test_without_a_public_channel(self):
        own = FakeChannel()
        scanner.report([self.URGENT], [], scanner.Sources(), {}, own, None, self.NOW, scanner.LIMITS)
        self.assertEqual(own.sent[0][0], "Security hole: X 1.0")

    def test_undelivered_is_tried_again(self):
        state = {}
        self.assertEqual(len(self.run_report([self.URGENT], state, own=FakeChannel(works=False))[1]), 1)
        self.assertIn("Security hole: X 1.0", self.run_report([self.URGENT], state, hours=3)[0])

    def test_digest_once_a_day(self):
        state = {}
        self.assertIn("Nothing urgent, new findings", self.run_report([self.NORMAL], state)[0])
        other = {**self.NORMAL, "key": "c"}
        self.assertEqual(self.run_report([self.NORMAL, other], state, hours=6)[0], [])
        self.assertEqual(self.run_report([self.NORMAL, other], state, hours=24)[0], ["Nothing urgent, new findings"])

    def test_fixed_then_back(self):
        state = {}
        self.run_report([self.URGENT], state)
        self.run_report([], state, hours=3)
        self.assertIn("Security hole: X 1.0", self.run_report([self.URGENT], state, hours=6)[0])

    def test_silent_source(self):
        state, sources = {}, scanner.Sources()
        sources.get("GitHub x/x", lambda: 1 / 0, [])
        self.run_report([self.URGENT], state)
        self.assertEqual(self.run_report([], state, hours=3, sources=sources)[0], [])
        self.assertIn("a", state["seen"])  # nothing counts as fixed while a source is missing
        self.assertIn("Security check has gaps", self.run_report([], state, hours=28, sources=sources)[0])
        self.assertNotIn("Security check has gaps", self.run_report([], state, hours=52, sources=sources)[0])

    def test_digest_verdict(self):
        check = {**self.NORMAL, "key": "c", "group": "BSI: Y", "kind": "check", "fix": "", "rank": 3}
        self.assertEqual(scanner.digest([self.NORMAL], 0)[0], "Nothing urgent, new findings")
        self.assertIn("something to check", scanner.digest([self.NORMAL, check], 0)[0])
        self.assertIn("2 urgent", scanner.digest([self.NORMAL, check], 2)[0])
        title, _, priority = scanner.digest([self.NORMAL, {**check, "exploited": True}], 0)
        self.assertEqual((title, priority), ("Please check today: already being exploited", 4))

    def test_digest_admits_gaps(self):
        title, text, _ = scanner.digest([self.NORMAL], 0, silent=2)
        self.assertIn("incomplete", title)
        self.assertIn("2 sources", text)

    def test_digest_one_line_per_program(self):
        holes = [{**self.NORMAL, "key": str(i), "fix": fix} for i, fix in enumerate(("9.0.8", "9.0.10", ""))]
        text = scanner.digest(holes, 0)[1]
        self.assertIn("3 holes, highest level high, internal only → 9.0.10 or newer (1 without a named fix)", text)

    def test_message_fits_into_ntfy(self):
        many = [{**self.NORMAL, "key": str(i), "group": f"Program {i}", "text": "ü" * 160} for i in range(200)]
        self.assertLess(len(scanner.listing(many).encode()), 4000)
        self.assertLess(len(scanner.digest([{**f, "kind": "plan"} for f in many], 0)[1].encode()), 4000)

    def test_foreign_text_is_harmless(self):
        self.assertEqual(scanner.clean("a\n\x1b[31mb\u202e  c"), "a [31mb c")


if __name__ == "__main__":
    unittest.main()
