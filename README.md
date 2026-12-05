# Waypoint

A shared trip planner for a group of friends: trips, multi-city itineraries, flights and hotels, documents, and printable trip books. It is meant to run behind the group's own secure portal (Cloudflare Access), where each person signs in with their email address.

> **Status:** active development. Some restrictions left over from an earlier "official travel" assumption are still in the code and are being removed. `docs/HANDOFF.md` has the current state and roadmap.

## Run locally

Requires Python 3.10+ and a modern browser.

```sh
cd Waypoint
python3 -m pip install --target .deps -r requirements.txt   # optional: PDF text extraction (pypdf)
python3 app.py
```

Open http://127.0.0.1:8790. The server listens on loopback only, and data lives in `instance/access-demo.db`. Restart the server after changing Python code; changes under `static/` take effect on page reload.

| Variable | Purpose | Default |
|---|---|---|
| `WAYPOINT_PORT` | HTTP port | `8790` |
| `WAYPOINT_AI_API` | Model service type: `ollama` or `openai` (any OpenAI-compatible API) | `ollama` |
| `WAYPOINT_AI_URL` | Model service address | `http://127.0.0.1:11434` |
| `WAYPOINT_AI_KEY` | API key for the model service, if it needs one | none |
| `WAYPOINT_MODEL` | Default model name, or `auto` | `auto` |
| `WAYPOINT_AI_AUTO_MODEL` | Model name to send for "auto" when the host has a model router (for example `auto`) | none |
| `WAYPOINT_AI_TIMEOUT` | Seconds to wait for a model reply | `120` |
| `WAYPOINT_AI_MAX_CONTEXT` | Largest context window (tokens) to request from Ollama; requests are sized to the prompt | `32768` |
| `WAYPOINT_CITY_DATA` | City/time-zone reference file (CSV `label,city,zone`, or GeoNames `.txt`/`.tsv`/`.zip`) | `reference-data/cities500.zip` if present |
| `WAYPOINT_ADDRESS_DATA` | Address reference CSV | sample file in `fixtures/` |

Administrators can change all of the AI settings in the app (dashboard → **AI settings**); saved settings override the environment variables. Each AI task can use the default model, a specific installed model, or **Auto**. Auto sends the router name if one is set, so a model-routing service on the host can choose; otherwise Waypoint picks the largest installed model that can do the task. Without a reachable model service, the app still works and AI features say the model is unavailable.

City autocomplete uses the GeoNames `cities500` catalog when it's downloaded into `reference-data/` (with `admin1CodesASCII.txt` and `countryInfo.txt`). GeoNames data is [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Test and format

```sh
python3 -m unittest discover -s tests
node --check static/app.js
```

Tests create temporary databases and never touch `instance/`.

Formatting (Python with black, frontend with prettier):

```sh
pipx run black *.py tests/*.py fixtures/*.py
npx prettier@3 --write static/app.js static/style.css static/index.html
```

## What it does today

- **Trips:** create and edit trips, set status (Proposed, Planning, Ready, In progress, Complete, Cancelled), and filter the dashboard. Each trip gets a unique six-character reference code. Deleted trips can be restored for 180 days.
- **Itinerary:** multiple destinations with automatic time zones, flights with separate departure and arrival dates and zones, linked hotel check-in/check-out, plus restaurants, tours, car rentals and other events. List, calendar (drag to move or resize) and reservations views, overlap warnings, and change history.
- **People:** trip owners share with individual Editor or Read only access. Admins have full access to every trip and can add, deactivate, remove, promote and demote users. Each person can mark changes as reviewed.
- **Calendar:** a month view of the trips you own or are traveling on.
- **Documents:** upload TXT, MD, EML, PDF or images, or paste text. Originals are kept, text is extracted, and the local AI can draft a title, type and summary for review.
- **Agenda from documents:** the local AI reads any document or pasted text (confirmations, itineraries, notes) and drafts flights, hotel stays and activities. Each item is checked against the trip (dates, cities and time zones, duplicates) and only the ones you select are added. New cities are added as destinations from the city catalog.
- **Trip assistant:** ask questions about a trip; the local AI answers from the trip's agenda, hotel stays, travelers and saved documents, and links to the items it used. It only reads; it never changes the trip.
- **Trip book:** printable PDF preview and Word export with selectable sections, for any trip you can open.

Known gaps (being worked on): no real portal sign-in yet (a development account chooser stands in), photos and scanned PDFs aren't read by AI, and there are no live flight or address lookups. See `docs/HANDOFF.md`.

## Project layout

| Path | Contents |
|---|---|
| `app.py` | HTTP server, database setup and migrations, all API routes, retention job |
| `access_demo.py` | Accounts, sessions, trip ownership and sharing, admin user management |
| `itinerary.py` | Destinations, time-zone math, agenda items, hotel stays |
| `ai.py` | Model service settings, model discovery and selection (including auto), chat calls |
| `intake.py` | Document upload, text extraction, AI drafts, preparation suggestions |
| `agenda_draft.py` | AI-drafted agenda items from documents: draft, check against the trip, import |
| `assistant.py` | Trip assistant: builds the trip context, asks the model, checks citations |
| `book_export.py` | Word (.docx) trip-book export |
| `location_reference.py` | Offline city/address autocomplete |
| `sample_data.py` | Sample documents for the sample trip in a brand-new development database |
| `seed_*.py`, `fixtures/` | Sample data generators, for tests only |
| `static/` | Single-page frontend (`index.html`, `app.js`, `style.css`) |
| `tests/` | Automated tests |
