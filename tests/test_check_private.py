"""The commit check blocks real trips and people, using a made-up example."""

import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import check_private  # noqa: E402

# A made-up "real" trip and person, standing in for the user's own data.
FAKE_TRIP = "Moonbase Lantern Expedition"
FAKE_EVENT = "Briefing with the Lantern crew"
FAKE_EMAIL = "pat.private@example.net"


def git(repo, *args):
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout


class CheckPrivateTest(unittest.TestCase):
    def make_repo(self, tmp):
        repo = Path(tmp)
        git(repo, "init", "-q")
        git(repo, "config", "user.email", "test@example.invalid")
        git(repo, "config", "user.name", "Test")
        (repo / "instance").mkdir()
        db = sqlite3.connect(repo / "instance" / "access-demo.db")
        db.executescript("""CREATE TABLE demo_users(email TEXT, name TEXT);
            CREATE TABLE trips(title TEXT);
            CREATE TABLE events(title TEXT, confirmation_number TEXT);""")
        db.execute("INSERT INTO demo_users VALUES(?,?)", (FAKE_EMAIL, "Pat Private"))
        db.execute(
            "INSERT INTO demo_users VALUES('alex@example.invalid','Alex Morgan')"
        )
        db.execute("INSERT INTO trips VALUES(?)", (FAKE_TRIP,))
        db.execute("INSERT INTO trips VALUES('Sample shipped trip')")
        db.execute("INSERT INTO events VALUES(?, 'ZXQ981')", (FAKE_EVENT,))
        db.commit()
        db.close()
        (repo / "sample.py").write_text("TITLE = 'Sample shipped trip'\n")
        git(repo, "add", "sample.py")
        git(repo, "commit", "-q", "-m", "init")
        (repo / ".private-terms").write_text("# comment\nsecret.person@example.org\n")
        return repo

    def test_terms_come_from_the_database_and_the_private_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.make_repo(tmp)
            terms = check_private.private_terms(repo)
            for term in (FAKE_TRIP, FAKE_EVENT, FAKE_EMAIL, "Pat Private"):
                self.assertIn(term, terms)
            self.assertIn("secret.person@example.org", terms)
            self.assertIn("ZXQ981", terms)
            # Demo accounts and names the project already ships stay allowed.
            self.assertNotIn("alex@example.invalid", terms)
            self.assertNotIn("Sample shipped trip", terms)

    def test_finds_terms_ignoring_case_in_text_and_binary(self):
        terms = [FAKE_TRIP, FAKE_EMAIL]
        self.assertEqual(
            check_private.find_terms(b"x moonbase LANTERN expedition y", terms),
            [FAKE_TRIP],
        )
        self.assertEqual(
            check_private.find_terms(b"\x00\x01PAT.private@example.net\xff", terms),
            [FAKE_EMAIL],
        )
        self.assertEqual(check_private.find_terms(b"nothing here", terms), [])

    def test_blocked_paths(self):
        for name in (
            "instance/access-demo.db",
            "data/copy.sqlite3",
            "notes.db-wal",
            ".env",
            "config/.env.local",
            ".private-terms",
        ):
            self.assertTrue(check_private.blocked_path(name), name)
        for name in ("app.py", "docs/HANDOFF.md", "static/app.js"):
            self.assertFalse(check_private.blocked_path(name), name)

    def test_hint_does_not_repeat_the_term(self):
        self.assertEqual(check_private.hint(FAKE_EMAIL), "pat…")


if __name__ == "__main__":
    unittest.main()
