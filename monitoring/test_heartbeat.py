"""heartbeat.sh against a small server on localhost. Run with: python3 -m unittest"""
import http.server
import pathlib
import subprocess
import tempfile
import threading
import unittest

SCRIPT = pathlib.Path(__file__).parent / "heartbeat.sh"


class Heartbeat(unittest.TestCase):
    def setUp(self):
        self.calls, self.answer = [], b"OK"
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer.calls.append(self.path)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(outer.answer)

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.file = pathlib.Path(directory.name) / "address"
        self.file.write_text(f"http://127.0.0.1:{server.server_port}/secret\n")

    def run_script(self, *command):
        return subprocess.run([SCRIPT, self.file, *command], capture_output=True, text=True)

    def test_success(self):
        done = self.run_script("echo", "two words")
        self.assertEqual((done.returncode, done.stdout, done.stderr, self.calls), (0, "two words\n", "", ["/secret"]))

    def test_failure_is_silence(self):
        self.assertEqual(self.run_script("sh", "-c", "exit 7").returncode, 7)
        self.assertEqual(self.run_script("no-such-command").returncode, 127)
        self.assertEqual(self.calls, [])

    def test_wrong_address(self):
        self.answer = b"OK (not found)"
        done = self.run_script("true")
        self.assertEqual(done.returncode, 0)
        self.assertIn("not found", done.stderr)
        self.assertNotIn("secret", done.stderr)

    def test_unreachable_does_not_fail_the_job(self):
        self.file.write_text("http://127.0.0.1:1/secret\n")
        done = self.run_script("true")
        self.assertEqual(done.returncode, 0)
        self.assertIn("call failed", done.stderr)
        self.assertNotIn("secret", done.stderr)

    def test_no_address(self):
        self.file.unlink()
        self.assertIn("no address", self.run_script("true").stderr)


if __name__ == "__main__":
    unittest.main()
