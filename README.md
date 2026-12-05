# WAYPOINT — multi-user MVP

Independent travel-management development application with its own source, SQLite database, and runtime; no TARS dependencies. The existing multi-user environment is the only interactive MVP. The original single-user workflow is retired from active development; its database is retained unchanged. The interactive environment may contain user-entered personal records; never publish its database or documents. Temporary test databases are for regression testing only, not additional interactive workspaces.

For development instructions, see `AGENTS.md`. The current-state section of `docs/HANDOFF.md` takes precedence over its historical checkpoints. The target deployment will use the destination portal's existing authenticated identity, with environment-specific integration deferred to the sysadmin.

## Run locally

Requires Python 3.10+ and a modern browser. Install the standalone PDF reader in the same Python environment used to run Waypoint (or install into the local `.deps` directory).

```sh
cd Waypoint
python3 -m pip install --target .deps -r requirements.txt
python3 app.py
```

Open `http://127.0.0.1:8790`. The default executable launch uses the existing multi-user database `instance/access-demo.db`. Override the port with `WAYPOINT_PORT`. Stop with Ctrl-C. No public endpoint, access-policy modifications or portal integration are configured. The legacy `instance/waypoint.db` is not migrated or modified by this launch. Historical single-user behavior remains available for isolated regression tests, not as a maintained product.

## Validation

```sh
python3 -m unittest discover -s tests
node --check static/app.js
```

## Local location reference lookup

City inputs use inline autocomplete from the local reference catalog; address entry remains manual with the existing optional reference suggestions. Selecting a city supplies its IANA time zone. Unknown locations remain manually editable. No addresses, searches or trip metadata are sent to a third-party service. The city catalog now defaults to the locally downloaded GeoNames cities500 archive when installed in `reference-data/`, with human-readable region and country mappings. The address catalog still defaults to fictional examples until a real approved dataset is supplied.

For an approved public reference dataset, set `WAYPOINT_CITY_DATA` to a local UTF-8 CSV (`label,city,zone`) or a GeoNames-format city TSV (`.txt`, `.tsv` or single-file `.zip`). For addresses, set `WAYPOINT_ADDRESS_DATA` to an approved local CSV with the same columns. Restart to reload. Invalid time zones are excluded; no result never causes an automatic substitution. The old offline city list remains a fallback. City reference data: [GeoNames](https://www.geonames.org/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); labels are transformed using the public admin1 and country reference tables. It is not a street-address database.

## Scope

Trip creation, lifecycle status, traveler assignment, chronological agenda, interactive calendar, manual event creation/editing, overlap indicators, change history, structured destinations/time zones, flight segments with separate departure and arrival dates, linked hotel stays, and a reservations view. `python3 seed_multicity.py` loads a fictional date-line benchmark. Restart the server after backend updates. The local demo is intentionally not authentication-enabled and must not be exposed remotely as-is. Use fictional or formally approved non-sensitive data only. Work deployment and remote demo access require independent review.

See `docs/HANDOFF.md` for requirements, acceptance criteria and migration boundaries.

Phase 3A: Documents accepts TXT/MD/EML/PDF or pasted text. Original files are preserved locally; explicit analysis uses the configured local Ollama model, followed by human review. Optional `pypdf` enables PDF text extraction (the file is retained even without it). Use only fictional or approved non-sensitive material in this prototype.

## Multi-user demonstration (canonical MVP)

The explicit equivalent of the default launch is:

```sh
cd Waypoint
WAYPOINT_ACCESS_DEMO=1 WAYPOINT_PORT=8790 python3 app.py
```

Open `http://127.0.0.1:8790`. This mode uses `instance/access-demo.db`, populated with fictional accounts and a fictional civilian example; it does not attach the original database. My trips includes owned and attendee trips; Shared trips includes individually shared trips. Administrators have an All trips scope with unique six-character trip reference, owner account and deletion state only; recoverable deletion is permitted, but no itinerary, documents, agenda or other trip details are available without a separate explicit grant. Create trips under your own account, then use Travel team to assign Editor or Read only permission. Editors need not be attendees. Existing individual grants are preserved. Delegation is **KILLED** by user decision; no coordinator role, account-wide creation delegation, or named owner scope remains. The test account selector is not production authentication; never expose it or use it with real data. No production portal, external notifications, live flight feeds, or CUI processing are connected.

The dashboard also supports Edit trip, inclusive date counts, relative dates, and equal-size cards. Click the account email to open profile settings, change the appearance, or switch profiles. Administrators have a temporary Manage users panel for adding fictional member accounts, inactivating/reactivating them, and removing accounts. Inactivation ends access without changing trips. Removal revokes memberships and acknowledgments, archives sole-traveler trips for 180 days without an owner, and transfers shared owned trips to the alphabetically first remaining traveler (name, then email). Transferred active trips are automatically archived 30 days after the current end date, then follow the normal 180-day retention policy. Ownerless archives appear in the administrative deleted-record view; ordinary trip access is not available. Existing administrators can be demoted if another active administrator remains; administrators cannot be removed or inactivated until demoted. Active members may be promoted to the deletion-only Administrator role. This does not replace production identity management. Date changes reject agenda or lodging entries outside the new range, and referenced cities cannot be removed. The reference assistant retrieves and optionally summarizes only supplied fictional workshop references; the trip-book preview and editable Word export use the saved agenda for an owner-selected personal civilian trip; PDF and Word exports share the selected sections. The dashboard Calendar in My trips displays only trips the signed-in owner has explicitly designated for their personal civilian calendar; shared and administrator scopes have no calendar. Change acknowledgments are per account. No external delivery is performed. General document classification is available; automatic agenda proposals are limited to supplied fictional fixtures. These limitations are not production-ready capabilities.
