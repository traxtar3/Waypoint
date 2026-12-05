# Waypoint handoff (living specification)

## Current state (2026-12-04)

Waypoint is a trip planner for the user and their friends, running behind the group's Cloudflare Access portal. Earlier development wrongly assumed official or military travel, and that assumption added restrictions that are now being removed. Nothing in this project handles controlled or classified information.

Verification at this checkpoint (roadmap steps 4b and 4c): 54 automated Python tests pass (AI features are tested against a fake model server; the sample-only tests were removed with the sample-only code) and the JavaScript syntax check passes. Run live against local Ollama (`qwen3.5:9b`): agenda drafting from a pasted itinerary (7 of 7 items: overnight flight, two hotels, meals and tours, about 30 seconds) and from a real airline receipt PDF (4 of 4 flights); trip-assistant answers with correct sources, including declining a question the trip details don't answer (about 1–3 seconds each). The review and assistant screens were checked in the browser. Earlier: document summaries and preparation suggestions run live; the user validated the trip-book PDF preview and Word export.

### Decisions

| Topic | Decision |
|---|---|
| Identity | Cloudflare Access; the user's email is their identity. **Deferred to the host server:** the start-page account chooser stays as-is for development. See "Moving to the host server" below. |
| Hosting | The whole system will move to a friend's server with more GPUs and local models. That server's admin will set up Cloudflare Access. |
| Sharing | Trip owner plus individual Editor or Read only grants. Delegation and coordinator roles: **dropped**. |
| Administrators | See and manage everything, including all trip details (implemented in step 2). |
| AI | Local models on the user's or host's hardware. Admins choose the model service and a model per task, or Auto (implemented in step 4a). The host server has a model-routing agent; its exact interface is still unknown. |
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
| Document upload, extraction, AI classification and review | Working (needs a reachable model service) |
| AI settings (admin) | Working: Ollama or OpenAI-compatible service, address, optional API key, default model, per-task model (specific or Auto), router name for Auto, timeout, connection check |
| Trip book: PDF preview/print and Word export | Working for any trip the user can open |
| Dashboard calendar | Working; shows trips the user owns or travels on (attendee), excluding deleted and cancelled |
| Administrators | Full access to every trip (view, edit, share, delete, restore, permanently delete), including ownerless archives; "All trips" scope on the dashboard |
| Trip assistant | Working (needs a reachable model service): answers from the trip's agenda, hotel stays, travelers and saved (approved) documents, with links to the items used; keeps the last 4 exchanges as context; read only. Long documents are searched by keyword overlap and the best passages are sent (about 14,000 characters). |
| Agenda drafting from documents | Working (needs a reachable model service): any document with text or pasted text → draft of flights, stays and activities → checked against trip dates, cities/time zones and existing items → only selected items are added. Drafts are stored per document ("Draft again" re-runs the model). Long documents are read in 8,000-character parts, up to 48,000 characters. Missing hotel times default to 15:00/11:00 and missing end times to one hour, with a visible warning. Cities resolve to trip destinations or the city catalog, using state/country when given; an unqualified name picks the most populous match (for example Melbourne, Australia) and the review shows which. |
| Image reading (OCR/vision) | Not implemented |
| Live flight lookup and status | Not implemented (the "Find flight" button reports it isn't configured) |
| Address and place search | Not implemented; manual entry only |
| Cloudflare Access sign-in | Not implemented |

### Retention rules

- Deleted trips are kept for 180 days, then purged automatically (the check runs at startup and every minute).
- Deleting an individual agenda item or document removes it immediately. Attachments of a deleted agenda item move to the trip's documents.
- When a user is removed, trips where they were the only traveler are archived with the 180-day rule. Shared trips they owned transfer alphabetically to another traveler and are archived automatically 30 days after the trip ends.

### Restrictions left over from the official-travel assumption

Removed in roadmap steps 4b–4c: the sample-only trip assistant (`demo_reference.py`) and agenda import (`fixture_agenda.py`), which accepted only hash-matched sample files (the cause of "can't import real documents"), their `fixture_agenda_imports` table (dropped at startup) and the old benchmark harness. Sample documents for a new database moved to `sample_data.py`.

Removed in roadmap step 2:

- The "personal civilian calendar" opt-in. The `trips.personal_civilian_calendar` column remains only so existing databases stay compatible; nothing reads or writes it.
- The required "Approved non-sensitive material only" upload checkbox (the server no longer checks `non_sensitive`).
- The "fictional / non-sensitive / don't extract locations or booking codes" limits in the AI prompts. Summaries now keep practical travel details.
- The admin reference-code-only view (`/api/admin/trips` is gone) and admin-blind trip access.
- Owner-only rules for sharing and permanent deletion now also allow administrators.
- "Travel & Engagement" branding and "Engagement reference" labels; dates now display US style (`Dec 4, 2026`), including the Word export.

Still to remove:

1. The app makes no external requests. Live data is step 5.
2. Seeded fictional accounts (`*@example.invalid`, `*@demo.now`), the sample "Community arts conference" trip, and the development account chooser. Kept for development; replace during the move to the host server.
3. "Talking point" and "Read-ahead" proposal types and document category: revisit what preparation suggestions should be for a friends' trip in step 4.

## Roadmap (agreed order)

1. **Docs and readability** (done): docs rewritten, and code reformatted with black and prettier with no behavior change (the Python and JavaScript ASTs were verified identical).
2. **Remove the leftover restrictions and give admins full access** (done; see above for what remains and where it moves).
3. **Cloudflare Access identity:** deferred to the host server move (see below).
4. **AI upgrade**, in parts:
   - 4a. **Model settings** (done): `ai.py` and the admin AI settings screen.
   - 4b. **Trip assistant** (done): `assistant.py`.
   - 4c. **Agenda drafting** (done): `agenda_draft.py`.
   - 4d. Reading images (screenshots and photos of confirmations) with a vision model.
   - Each new task gets its own entry in `ai.TASKS`, so it shows up in AI settings automatically.
5. **Live data:** flight lookup and status, address and place search. Provider choice and API keys come from the user.
6. **Rename and polish.**

Other open requirements to discuss: partial-trip sharing, traveler-specific confirmation numbers, consolidating change history, remaining calendar and trip-book improvements, and production hosting (storage and backups).

## Moving to the host server

These notes are for whoever sets Waypoint up on the friend's server (person or agent).

- **What to copy:** the git repository, plus `reference-data/` (GeoNames city files) and, if the group wants to keep existing records, `instance/access-demo.db`. Databases, uploads and keys are deliberately not in git.
- **Runtime:** Python 3.10+, standard library only; `pypdf` is optional for PDF text (`pip install --target .deps -r requirements.txt`). Start with `python3 app.py`. Port via `WAYPOINT_PORT`.
- **Local AI:** set the model service in AI settings (or with the `WAYPOINT_AI_*` variables in `README.md`). If the host's model-routing agent offers an OpenAI-compatible API, choose "OpenAI-compatible", set its address, and put its auto model name in "Router name for Auto". If it only routes behind Ollama's API, choose "Ollama". Saved settings live in the database `settings` table under `ai_config`; the API key is stored there in plain text and never sent to the browser.
- **Network:** the server binds to `127.0.0.1` only, so put Cloudflare Tunnel (`cloudflared`) on the same machine in front of it, with a Cloudflare Access application protecting the hostname.
- **Identity work still to do (code):**
  1. On each request, verify the `Cf-Access-Jwt-Assertion` header as a JWT (RS256) against the team's public keys at `https://<team>.cloudflareaccess.com/cdn-cgi/access/certs`, checking the application's AUD tag and expiry. Do not trust the `Cf-Access-Authenticated-User-Email` header on its own.
  2. Use the token's `email` claim as the user, replacing the cookie session in `access_demo.current()`. Decide whether unknown emails are auto-created as members or rejected.
  3. Bootstrap administrators, for example from a `WAYPOINT_ADMIN_EMAILS` setting, and remove the seeded sample accounts and sample trip from first-run setup.
  4. Hide or remove the account chooser and `/api/demo-session` when Cloudflare identity is enabled; keep the chooser available for local development.
  5. Verifying RS256 needs a crypto library (for example `PyJWT[crypto]`); this would be the app's first required dependency.
- **Ownership data:** trip owners and sharing are keyed by email in `demo_trip_owners` and `demo_trip_grants`, so accounts carry over as long as people sign in with the same email.

## Architecture reference

- **Server:** Python standard-library `ThreadingHTTPServer` (`app.py`), listening on 127.0.0.1 only. One SQLite file. Migrations are additive and run at startup (`init()`). There is no build step.
- **Auth today:** `access_demo.py` keeps sessions in memory (restarting logs everyone out). The cookie is `waypoint_demo_session` (HttpOnly, SameSite=Strict). Write endpoints accept only JSON bodies.
- **Frontend:** a single-page app in `static/app.js` that renders by assigning `innerHTML` built from template strings (escaped with `esc()`). Uses the browser History API for back/forward.
- **Main tables:** `trips`, `events`, `destinations`, `hotel_stays`, `travelers` (legacy), `changes`, `documents`, `preparation_proposals`, `settings`. Access tables: `demo_users`, `demo_trip_owners`, `demo_trip_grants`, `demo_acknowledgments`. AI drafts: `agenda_drafts` (one stored draft per document).
- **Time handling:** events store local date and time plus an IANA zone per endpoint. UTC instants are derived, never guessed: non-existent DST times are rejected and repeated hours require choosing an occurrence.

### API routes

GET: `/api/health`, `/api/zones`, `/api/session`, `/api/trips`, `/api/trips/{id}`, `/api/personal-calendar`, `/api/trips/{id}/personal-book[.docx]`, `/api/trips/{id}/documents/{doc}[/source|/view]`.

POST: `/api/demo-session`, `/api/admin/users`, `/api/location-reference`, `/api/trips`, and `/api/trips/{id}/` followed by `edit`, `lifecycle`, `access`, `acknowledge`, `events`, `events-preview`, `event-action`, `hotel-stays`, `destinations`, `documents`, `travelers` (legacy), `assistant`, `documents/{doc}/{analyze|extract|review|suggest|proposals|remove|restore|agenda-draft|agenda-import}`, and `proposals/{id}/review`.

## History (condensed)

Built in phases: a single-user prototype, then the multi-destination and time-zone model, then document intake and AI-drafted preparation suggestions, then a multi-user model with owner/Editor/Read only sharing (delegation tried and dropped), user administration and retention, and finally the trip-book PDF and Word export. A source-only baseline was published to `traxtar3/Waypoint` at commit `fe78865`. On 2026-12-04 the project was handed to a new agent and refocused as a friends' trip planner.
