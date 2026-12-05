# Waypoint handoff (living specification)

## Current state (2026-12-04)

Waypoint is a trip planner for the user and their friends, running behind the group's Cloudflare Access portal. Earlier development wrongly assumed official or military travel, and that assumption added restrictions that are now being removed. Nothing in this project handles controlled or classified information.

Verification at this checkpoint: 46 automated Python tests pass and the JavaScript syntax check passes. The user has previously validated the trip-book PDF preview and Word export.

### Decisions

| Topic | Decision |
|---|---|
| Identity | Cloudflare Access; the user's email is their identity. The start-page account chooser is a development stand-in until this is wired in. |
| Sharing | Trip owner plus individual Editor or Read only grants. Delegation and coordinator roles: **dropped**. |
| Administrators | See and manage everything, including all trip details. |
| AI | Local Ollama on the user's hardware for simple tasks (reading and classifying documents). An admin-console model/agent chooser is planned. |
| External data | Use live, real data to the extent reasonable: flight schedules and status, address and place search. Providers still to be chosen. |
| Email ingestion | Dropped; manual upload and pasted text remain. |
| Legacy single-user app | Retired. Its code path (`WAYPOINT_ACCESS_DEMO=0`, `instance/waypoint.db`) is still present and is scheduled for removal. |
| Name | A new Hawaiian-flavored name is under discussion (candidates: Holoholo, Huakaʻi). |

### Feature status

| Area | Status |
|---|---|
| Trips: create, edit, status, delete/restore, 6-character reference codes | Working |
| Multi-destination itineraries with time-zone resolution, DST and date-line handling | Working |
| Agenda list, calendar (drag/resize) and reservations views, overlap warnings | Working |
| Hotel stays with linked check-in/out markers | Working |
| City autocomplete (offline GeoNames catalog) | Working |
| Sharing (Editor / Read only), per-user change acknowledgment | Working |
| User admin: add, deactivate, remove, promote/demote, last-admin protection | Working |
| Account-removal cleanup and retention (below) | Working |
| Document upload, extraction, local-AI classification and review | Working (requires Ollama) |
| Trip book: PDF preview/print and Word export | Working, but only for trips flagged "personal civilian" (to be removed) |
| Dashboard calendar | Working, but only for trips flagged "personal civilian" (to be removed) |
| Trip assistant | Sample-only: answers only about built-in sample documents |
| Agenda import from documents | Sample-only: recognizes only the bundled sample files |
| Image reading (OCR/vision) | Not implemented |
| Live flight lookup and status | Not implemented (the "Find flight" button reports it isn't configured) |
| Address and place search | Not implemented; manual entry only |
| Cloudflare Access sign-in | Not implemented |

### Retention rules

- Deleted trips are kept for 180 days, then purged automatically (the check runs at startup and every minute).
- Deleting an individual agenda item or document removes it immediately. Attachments of a deleted agenda item move to the trip's documents.
- When a user is removed, trips where they were the only traveler are archived with the 180-day rule. Shared trips they owned transfer alphabetically to another traveler and are archived automatically 30 days after the trip ends.

### Restrictions left over from the official-travel assumption (to remove)

1. The "Include in my personal civilian travel calendar" flag (`trips.personal_civilian_calendar`) gates the dashboard calendar and trip book.
2. The upload checkbox "Approved non-sensitive material only" is required by the server (`intake.upload`).
3. AI prompts in `intake.py` describe documents as "fictional or approved non-sensitive" and forbid extracting locations, schedules or identifiers.
4. Administrators get a reference-code-only "All trips" view with no access to trip details.
5. The trip assistant (`demo_reference.py`) and agenda import (`fixture_agenda.py`) only work with hash-matched sample files.
6. The app makes no external requests, by design. Live data is now wanted.
7. Seeded fictional accounts (`*@example.invalid`, `*@demo.now`), the sample "Community arts conference" trip, and "Fictional demonstration" labels in the UI.
8. "Travel & Engagement", "Engagement", "Talking point" and "Read-ahead" wording, and the military-style date format (`04 Dec 26`).

## Roadmap (agreed order)

1. **Docs and readability** (done at this checkpoint): docs rewritten, and code reformatted with black and prettier with no behavior change (the Python and JavaScript ASTs were verified identical).
2. **Remove the leftover restrictions** listed above and give admins full access.
3. **Cloudflare Access identity:** verify the `Cf-Access-Jwt-Assertion` JWT against the team's keys and audience, map the email to a user, and retire the account chooser. Needs the team domain and application AUD from the user.
4. **AI upgrade:** a real trip assistant over the agenda and documents, AI-drafted agenda items from any document (reviewed before saving), vision/OCR for images, and later an admin model chooser.
5. **Live data:** flight lookup and status, address and place search. Provider choice and API keys come from the user.
6. **Rename and polish.**

Other open requirements to discuss: partial-trip sharing, traveler-specific confirmation numbers, consolidating change history, remaining calendar and trip-book improvements, and production hosting (storage and backups).

## Architecture reference

- **Server:** Python standard-library `ThreadingHTTPServer` (`app.py`), listening on 127.0.0.1 only. One SQLite file. Migrations are additive and run at startup (`init()`). There is no build step.
- **Auth today:** `access_demo.py` keeps sessions in memory (restarting logs everyone out). The cookie is `waypoint_demo_session` (HttpOnly, SameSite=Strict). Write endpoints accept only JSON bodies.
- **Frontend:** a single-page app in `static/app.js` that renders by assigning `innerHTML` built from template strings (escaped with `esc()`). Uses the browser History API for back/forward.
- **Main tables:** `trips`, `events`, `destinations`, `hotel_stays`, `travelers` (legacy), `changes`, `documents`, `preparation_proposals`, `settings`. Access tables: `demo_users`, `demo_trip_owners`, `demo_trip_grants`, `demo_acknowledgments`. Sample-only: `fixture_agenda_imports`.
- **Time handling:** events store local date and time plus an IANA zone per endpoint. UTC instants are derived, never guessed: non-existent DST times are rejected and repeated hours require choosing an occurrence.

### API routes

GET: `/api/health`, `/api/zones`, `/api/session`, `/api/trips`, `/api/trips/{id}`, `/api/admin/trips`, `/api/personal-calendar`, `/api/trips/{id}/personal-book[.docx]`, `/api/trips/{id}/documents/{doc}[/source|/view]`.

POST: `/api/demo-session`, `/api/admin/users`, `/api/location-reference`, `/api/trips`, and `/api/trips/{id}/` followed by `edit`, `lifecycle`, `access`, `acknowledge`, `events`, `events-preview`, `event-action`, `hotel-stays`, `destinations`, `documents`, `travelers` (legacy), `reference-search`, `reference-answer`, `reference-confirm`, `documents/{doc}/{analyze|extract|review|suggest|proposals|remove|restore|fixture-preview|fixture-import}`, and `proposals/{id}/review`.

## History (condensed)

Built in phases: a single-user prototype, then the multi-destination and time-zone model, then document intake and AI-drafted preparation suggestions, then a multi-user model with owner/Editor/Read only sharing (delegation tried and dropped), user administration and retention, and finally the trip-book PDF and Word export. A source-only baseline was published to `traxtar3/Waypoint` at commit `fe78865`. On 2026-12-04 the project was handed to a new agent and refocused as a friends' trip planner.
