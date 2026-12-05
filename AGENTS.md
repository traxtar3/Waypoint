# Waypoint development instructions

## What this is

Waypoint is a trip-planning app for a group of friends. It runs behind the group's own secure portal (Cloudflare Access), and each person's email address is their identity. It is **not** an official, military or government travel system, and nothing in it handles controlled or classified information. Do not add official-travel safeguards, sensitivity attestations, "fictional data only" restrictions or approval gates. Some of these were added by an earlier agent and are being removed (see `docs/HANDOFF.md`).

## Environment

- The installation on port 8790 (`instance/access-demo.db`) is the single interactive development environment. It currently holds test data. Do not create a second interactive app, demo workspace or live database.
- Automated tests use temporary databases. Never run seed or fixture scripts against the interactive database unless the user asks.
- Do not add sample trips or accounts to the interactive database unless the user asks.
- Never commit databases, uploaded documents, API keys, tokens or `.env` files. `.gitignore` already excludes them.

## Product decisions (current)

- **Identity:** Cloudflare Access authenticates users; the app trusts the verified Cloudflare identity (email). The account chooser on the start page is a temporary development tool until that integration lands.
- **Sharing:** each trip has an owner plus individual **Editor** or **Read only** grants. Account-wide delegation and coordinator roles were dropped and should not return unless the user asks.
- **Administrators** can see and manage everything, including all trip details.
- **AI:** keep using the local Ollama model on the user's own hardware for simple tasks such as reading documents. An admin-console model/agent chooser is planned.
- **External data:** use live, real data wherever it's reasonable (flight schedules and status, address and place search, and so on).
- **Automated email ingestion** is out of scope. Manual upload and pasted text stay.

## How to work

- Read `README.md` and the current-state section of `docs/HANDOFF.md` before changing behavior.
- Before building a feature, say what is actually implemented and any real limitations. Don't present a partial or simulated feature as complete.
- Once a task is approved and in scope, carry it through: implement, run the tests, check the UI, and report the results honestly.
- Keep code formatted: Python with `black`, and `static/` with `prettier` (see `README.md`). Formatting-only changes go in their own commit.
- Update `docs/HANDOFF.md` when behavior or decisions change. Record requirements separately from implementation status, and only mark something done once it has been verified.
- GitHub: `traxtar3/Waypoint` (private), branch `main`. Commit or push only when the user asks. Include these `.md` files when publishing.
