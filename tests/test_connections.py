"""Database connections close after use, so the server can run for a long time."""

import os
import sqlite3
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import app


class QuietHandler(app.Handler):
    def log_message(self, *args):
        pass


class ConnectionsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for patcher in (
            patch.object(app, "DB", Path(tmp.name) / "test.db"),
            patch.object(app, "ACCESS_DEMO", True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        app.init()

    def test_with_block_commits_or_rolls_back_then_closes(self):
        with app.connect() as db:
            db.execute("INSERT INTO settings VALUES('kept','1')")
        with self.assertRaises(sqlite3.ProgrammingError):
            db.execute("SELECT 1")
        with self.assertRaises(RuntimeError):
            with app.connect() as db:
                db.execute("INSERT INTO settings VALUES('dropped','1')")
                raise RuntimeError("stop")
        with self.assertRaises(sqlite3.ProgrammingError):
            db.execute("SELECT 1")
        with app.connect() as db:
            keys = {r["key"] for r in db.execute("SELECT key FROM settings")}
        self.assertIn("kept", keys)
        self.assertNotIn("dropped", keys)

    @unittest.skipUnless(os.path.isdir("/dev/fd"), "needs /dev/fd")
    def test_requests_do_not_leave_files_open(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
        server.daemon_threads = False  # server_close() then waits for requests.
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/api/session"
        before = len(os.listdir("/dev/fd"))
        try:
            for _ in range(30):
                with urllib.request.urlopen(url, timeout=5) as response:
                    response.read()
        finally:
            server.shutdown()
            thread.join()
            server.server_close()
        self.assertLess(len(os.listdir("/dev/fd")) - before, 5)


if __name__ == "__main__":
    unittest.main()
