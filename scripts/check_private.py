"""Refuse a commit that would publish real trips or real people.

Run by the pre-commit and commit-msg hooks in `.githooks/` (enable them once
with `git config core.hooksPath .githooks`). It looks at what is staged, not
the working folder, and blocks:

- databases, the `instance/` folder and `.env` files;
- any staged text containing a private term: each line of `.private-terms`
  (not tracked; one email, name or phrase per line), plus, read from the
  local databases in `instance/`, every account email and name except the
  built-in demo accounts, every trip title and every longer agenda-item or
  document title.

With a file argument (the commit-msg hook) it checks that file's text instead.
Exit status 1 means "blocked"; the matching term is not printed in full, so the
output can be pasted safely.
"""

import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TERMS_FILE = ROOT / ".private-terms"
BLOCKED_SUFFIXES = (".db", ".sqlite", ".sqlite3", ".db-wal", ".db-shm", ".db-journal")
MIN_TITLE = 12  # Shorter agenda titles ("Lunch") are too common to block.


def demo_accounts():
    sys.path.insert(0, str(ROOT))
    try:
        import access_demo

        return {e.lower() for e, *_ in access_demo.ACCOUNTS} | {
            n.lower() for _, n, _ in access_demo.ACCOUNTS
        }
    except Exception:
        return set()


def database_terms(folder):
    """Real-looking names and titles from the local databases."""
    terms, demo = set(), demo_accounts()
    for path in sorted(Path(folder).glob("*.db")):
        try:
            db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        except sqlite3.Error:
            continue
        queries = [
            ("SELECT email FROM demo_users", 1),
            ("SELECT name FROM demo_users", 1),
            ("SELECT title FROM trips", 4),
            ("SELECT title FROM events", MIN_TITLE),
            ("SELECT title FROM documents", MIN_TITLE),
            ("SELECT filename FROM documents", MIN_TITLE),
            ("SELECT title FROM hotel_stays", MIN_TITLE),
            ("SELECT confirmation_number FROM hotel_stays", 5),
            ("SELECT confirmation_number FROM events", 5),
            ("SELECT name FROM travelers", 4),
        ]
        for sql, shortest in queries:
            try:
                for (value,) in db.execute(sql):
                    value = (value or "").strip()
                    if len(value) >= shortest and value.lower() not in demo:
                        terms.add(value)
            except sqlite3.Error:
                pass
        db.close()
    return terms


def committed_text(root):
    """Everything already in the last commit, lowercased (empty if none).

    Names from the local database that the project already ships (the
    made-up sample trip and demo people) are not treated as private.
    """
    try:
        names = subprocess.run(
            ["git", "ls-tree", "-r", "-z", "--name-only", "HEAD"],
            cwd=root,
            capture_output=True,
            check=True,
        ).stdout.decode()
    except (subprocess.CalledProcessError, OSError):
        return b""
    chunks = []
    for name in filter(None, names.split("\0")):
        chunks.append(
            subprocess.run(
                ["git", "show", "HEAD:" + name], cwd=root, capture_output=True
            ).stdout.lower()
        )
    return b"\n".join(chunks)


def private_terms(root=ROOT):
    terms = set()
    terms_file = Path(root) / ".private-terms"
    if terms_file.exists():
        for line in terms_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                terms.add(line)
    found = database_terms(Path(root) / "instance")
    if found:
        shipped = committed_text(root)
        terms |= {t for t in found if t.lower().encode() not in shipped}
    return sorted(terms, key=str.lower)


def blocked_path(name):
    lower = name.lower()
    return (
        lower.startswith("instance/")
        or lower.endswith(BLOCKED_SUFFIXES)
        or lower.split("/")[-1] == ".env"
        or lower.split("/")[-1].startswith(".env.")
        or lower.split("/")[-1] == ".private-terms"
    )


def find_terms(data, terms):
    """The terms that appear in data (bytes), ignoring case."""
    text = data.lower()
    return [t for t in terms if t.lower().encode() in text]


def hint(term):
    return term[:3] + "…" if len(term) > 3 else "…"


def staged():
    out = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout
    return [n for n in out.decode().split("\0") if n]


def staged_bytes(name):
    return subprocess.run(
        ["git", "show", ":" + name], cwd=ROOT, capture_output=True, check=True
    ).stdout


def main(argv):
    terms = private_terms()
    problems = []
    if len(argv) > 1:  # commit-msg hook: check the message.
        found = find_terms(Path(argv[1]).read_bytes(), terms)
        problems += [
            f"commit message: contains a private term ({hint(t)})" for t in found
        ]
    else:
        for name in staged():
            if blocked_path(name):
                problems.append(
                    f"{name}: databases, instance data and .env files are never committed"
                )
                continue
            if name == "scripts/check_private.py":
                continue
            found = find_terms(staged_bytes(name), terms)
            problems += [f"{name}: contains a private term ({hint(t)})" for t in found]
    if problems:
        print("Commit blocked: it would publish private trip or account data.")
        for p in problems:
            print("  " + p)
        print(
            "Remove it (use the made-up demo accounts and trips instead) and try again."
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
