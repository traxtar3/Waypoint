# Waypoint implementation handoff (living specification)

## Current state — 04 Dec 26 (Hawaii)

This section supersedes conflicting historical checkpoints below. The single interactive Waypoint environment on port 8790 may contain user-entered personal records; never include its database or source documents in a release. No second interactive demo, duplicate workspace, or additional live database is wanted. The production target is an existing authenticated government portal; authentication, directory integration, storage, backups, local model routing and deployment are deferred to the destination sysadmin. The local account chooser is not the future portal login. Regression tests use isolated disposable databases, not an alternative interactive application.

| Area | Verified current implementation / disposition |
|---|---|
| Runtime | Multi-user MVP is canonical; port 8790, separate from TARS. Legacy single-user code retained for regression only. |
| Identity and sharing | Fictional account selection; owner, explicit read/edit/attendee grants; administrator deletion-only oversight with no automatic detail access. |
| Temporary user management | Admin-only add/inactivate/reactivate/remove for fictional accounts. Removal archives sole-traveler trips for 180 days, transfers shared owned trips to the alphabetically first remaining traveler, and removes departing membership from other trips. Transferred trips automatically archive at end date +30 days, then follow normal retention. Inactivation does not alter trips. Existing administrators can be demoted only when another active administrator remains. Active members may be promoted to Administrator; this confers no automatic trip read access. Production identity integration remains deferred. Profile settings include theme and profile selection. |
| Collaboration | Owner creates trips and assigns individual Editor or Read only permissions. Editor need not be an attendee. Delegation and coordinator role **KILLED** by user decision; no named owner scope. Existing individual grants are preserved. |
| Lifecycle | Approved status removed; deleted trips retained 180 days; individual events/documents deleted immediately. |
| Agenda | Manual entry/editing, list/calendar, destinations, conflict display, local time-zone calculation and reservation views. |
| Documents | Local extraction, classification, original retention until explicit deletion, and manual review; automatic agenda creation remains fixture-limited, not general recognition. |
| Assistant | Fixed reference retrieval and optional local summary; broader benchmark exists separately, not integrated or generally validated. |
| Calendar and trip book | Dashboard calendar uses owner-selected personal civilian trips only; the same owner-selected personal records support an agenda-derived Letter portrait trip-book preview, Print/Save PDF, and native editable Word export with selected sections. The user verified the preview. General official-trip export remains unimplemented. |
| External services | Local city/time-zone catalog and manual address entry; street/business lookup deferred indefinitely; live flight and public-provider integrations not configured. |
| Deployment | Public demo alternate code retired; no new external access configuration. Portal identity, storage, backups, local AI model service and deployment await sysadmin decisions. Email ingestion cancelled. |

Validation checkpoint: 46 automated Python tests and JavaScript syntax check passed. Word export tests verify the ZIP/XML package, native table, selected sections and owner-only access. The user validated the visual Word output and trip-book preview. This is not a production readiness determination. No live database records were examined or changed during this release review.

### Source release checkpoint

- Source-only repository preparation: ignore rules exclude live databases, user documents, local dependencies, logs, downloaded reference catalogs, and credentials. Only the existing generated reference fixtures are exceptions to the document/image exclusions.
- The staged file list and Word export have been reviewed. Publish only to the intended private repository after approval. Git records the current publication status.
- Open development requirements: general pasted-text/document agenda generation, general official-trip calendar or book export, broader assistant validation, traveler-specific reservation identifiers, and partial-trip sharing. These are not represented as completed functions.
- Destination integration remains an independent task: identity, authorization review, model/runtime, storage, backup, and approved external-service policies. The local profile chooser is not production authentication.

## Purpose and boundaries

Standalone travel and engagement administration application, visually aligned with the Makani Lab design (dark navy, cyan accents, compact metadata, responsive panels). No shared code, storage, accounts, or runtime coupling with TARS. Booking occurs in the existing authorized system; Waypoint imports confirmations only. Home prototype uses fictional data. No CUI, operational schedules, real confirmation numbers, or personal identifiers in development fixtures. Actual deployment depends on authorization and existing portal controls; completion status is not an automatic decontrol decision.

## Architecture and Phase 0–1

- Python 3.10+ standard library HTTP server, SQLite, browser-native HTML/CSS/JS. The prototype is deliberately minimal and **not a production server**.
- Separate local data directory; configurable port and database path. Bind loopback only. No external requests. No TARS dependencies.
- Data model: trips, travelers, events, changes; event status, calendar day, start/end, title, location, notes, category and optional dedicated confirmation number (string, up to 120 characters). Required fields validated server-side. All example records fictional. Confirmation numbers are included in agenda and print output when present.
- Routes: GET `/api/health`, `/api/trips`, `/api/trips/{id}`; POST `/api/trips`, `/api/trips/{id}/travelers`, `/api/trips/{id}/events` (optional id edits existing item), `/api/trips/{id}/lifecycle` (status, soft delete, restore). SQLite parameter binding. Deleted trips retain associated data and reject agenda/traveler edits until restored.
- UI: Dashboard and Trips; trip details, chronological agenda, traveler list, manual create/edit dialogs, overlap warnings, history, light/dark theme, responsive layout.

## Acceptance criteria

1. Runs independently with no install-time dependency beyond Python; no network calls to external systems.
2. Fictional trip loads on first start; data persists across restarts.
3. User creates a trip, assigns a traveler, adds and edits agenda items, and sees history.
4. Invalid dates and event time intervals are rejected; overlapping noncancelled events flagged in UI.
5. No modification to personal application's services, files, ports, or access policy.

## Trip-book benchmark

Use `python3 seed_benchmark.py` to add an idempotent fictional five-day civilian trip with 24 agenda entries, including travel and lodging reservations, meetings, dress notes, contact placeholders, meals and buffers. Existing trips are preserved. The fixture is not extracted from official travel records. The trip view includes date and activity filters, status/category labels, trip metrics, and a basic browser-print agenda (not the dedicated trip-book template). Use the fixture to evaluate readability and manual editing on a dense schedule.

## Interactive calendar (Phase 2 initial slice)

Toggle List/Calendar from the daily agenda. Calendar shows one day or up to seven days, including empty dates, with 15-minute placement slots and proportional duration blocks. Drag a flexible event to a new date/time to open a review dialog; its original duration and metadata are preserved. Confirmed flights and lodging are fixed against drag and edge resize, but can still be explicitly edited. Drag the top or bottom handle to adjust the respective time in 15-minute increments; keyboard users may use up/down on either handle. Overlapping blocks are shown in separate lanes. New events may be started from empty calendar slots. The review dialog highlights changed fields and old/new values. Overlap checks use half-open intervals, ignore cancelled items, and warn before saving (not a hard block). Undo last restores the previous saved event edit for that trip during the current page session; checks latest event contents before restoring, but production should implement atomic revision checks and server-side undo. It does not undo additions. Changes use the existing API and audit history. Both views use full-width agendas with travel team, change history and coming-next panels below, and no top trip metrics. Browser print uses the list view. This is a local scheduling prototype; no live external lookup or notifications.

## Trip lifecycle and dashboard

Top-level status select: Proposed, Approved, Planning, Ready, In progress, Complete, Cancelled. Dashboard defaults to Active (excludes Complete, Cancelled, and deleted); supports all nondeleted trips, individual status filters, and Deleted trips with Restore. Delete trip at the bottom opens a confirmation dialog and sets `deleted_at` without destroying associated events, travelers, or history. Status changes, deletion and restoration are logged. The dashboard contains no introductory copy or metric counters. Restart the prototype server after updating backend code to enable new lifecycle routes.

## Phase 2B: multi-destination and calendar dates

New Trip accepts an ordered list of city labels and IANA time zones, including the origin if needed, and the earliest/latest **local** dates covered by the itinerary. Existing free-text destinations and wall-clock records are preserved on migration; old events do not acquire inferred time zones. Cities can be added to a trip explicitly. `destinations` holds city name, zone and position, scoped to the trip. `events` retains local start/end dates/times and adds distinct start/end city references, zone names, optional repeated-hour flags, derived UTC instants, and optional carrier, flight number and departure/arrival airport fields. Both local dates must fit the trip's date range. Time-zone-aware arrival must be later in UTC, even when its local clock or calendar date is earlier. DST gaps are rejected and repeated hours require an explicit occurrence when ambiguous. Legacy same-day events remain usable with no zone; overlaps between a legacy event and a zone-aware event cannot be reliably determined.

The agenda displays endpoint-local dates and times. Cross-date and cross-zone events produce linked departure/start and arrival/end markers in the appropriate day, not two stored events. The calendar is a local-date layout, not an absolute-time axis, and those markers are fixed against drag/resize. A reservations view presents travel segments in UTC departure order where known and both endpoint details, durations, and confirmation numbers. A city filter works on either endpoint. `hotel_stays` holds one reservation and generates linked check-in/out agenda markers transactionally; edit these through the stay to maintain consistency. The markers are not multi-night calendar blocks. No route calculation, booking, remote lookups, or operational data fixtures.

Endpoints: `/api/zones` (GET); creation accepts `destinations: [{name,zone}]`; trip detail returns `destinations` and `hotel_stays`; `POST /api/trips/{id}/destinations`, `/hotel-stays` (optional id updates), `/events-preview` (validation only), and augmented `/events`. All migrations additive. `python3 seed_multicity.py` creates an idempotent fictional benchmark of three cities, four flight legs, three hotel stays, date-line crossings in both directions, and a same-date arrival earlier on the local clock. Backend acceptance tests use temporary databases and handler calls, including DST ambiguity, invalid absolute chronology, linked hotel update, and preserving legacy events. Browser verification includes the New Trip form, reservations, and a cross-date flight's validated duration. Future work: production concurrency controls, destination removal/editing policy, and detailed reservation import provenance.

## Future phases (not implemented)

Print-view requirement: address is the authoritative displayed location; format consecutive activities at the same normalized address under one address heading, with individual times and titles. Do not combine distinct venues or nonconsecutive visits merely because they share a city. Preserve full address and per-activity records in storage.

## Phase 3A — local document intake

File removal is reversible: removed documents and associated preparation suggestions are hidden from active views/agenda references, remain preserved in SQLite, and can be restored. Original download and review are blocked while removed. The running Python interpreter advertises PDF extraction availability in `/api/health`; Documents displays that status.

Trip-scoped Documents tab: upload TXT, MD, EML, or PDF, or paste text; only fictional or approved non-sensitive documents in the home prototype. The original bytes, SHA-256, extraction text, model metadata and review status are retained in SQLite. Duplicate bytes within a trip yield the existing record. EML plain-text body is extracted; attachments remain in the original. PDF text extraction is optional via `pypdf`, otherwise the original is retained for manual review. Scans/OCR and attachment unpacking are deferred. File size limit 5 MB; text preview capped. No automatic external requests or agenda changes. Explicit Analyze locally uses the existing loopback Ollama API with `WAYPOINT_MODEL` (default `qwen3:8b`), no proxy, redirects or tools; draft classification, title and topical summary are validated and remain pending. Review accepts edits, approval and attachment to the trip repository, or rejection. Reviewed records cannot be silently re-analyzed or overwritten. Document access is scoped by trip ID, and deleted trips cannot be accessed via the document routes. Original downloads use attachment semantics.

Routes: `POST /api/trips/{id}/documents`; `GET /api/trips/{id}/documents/{doc}`, `/source`; `POST /api/trips/{id}/documents/{doc}/analyze`, `/review`. Backend tests cover duplicate detection, preserved bytes, trip scope, review state, model-draft validation, and no agenda mutations. Next: richer non-sensitive structured intake/draft review, local document retrieval, and approved-system integration planning. No CUI or real operational travel fixtures, no mailbox credentials or live external integrations.

### Simplified entry and reservation presentation

Location entry: address or venue is the primary input for single-location activities. Suggest a city from a unique text match to the configured city list, an existing explicit selection, a single configured city, or a unique planned lodging interval (for calendar context only, not an assertion of a person's whereabouts). Ambiguous cases expose the manual city fallback. List and reservation address links open Google Maps only when explicitly clicked; no automatic geocoding or external requests. Date tabs replace the top activity-type and city filters.

New agenda item opens a type picker (Flight, Meeting, Lodging, Tour, Restaurant, Car rental, Event, Transportation). Single-city entry forms omit duplicated endpoints. Calendar move/resize uses a minimal before/after confirmation. Advanced time zone and repeated-hour controls remain collapsed unless needed. City autocomplete resolves known city names to IANA time zones using a local reference catalog and standard zone identifiers; it is not a comprehensive geocoder. Unlisted or ambiguous cities require explicit selection or manual fallback. Flight entry starts with date, airline, flight number, and confirmation number. The live schedule provider is not configured; the manual fallback preserves entered values. Reservation cards show endpoint details, flight number and UTC-derived duration in the center, terminal/gate fields on both endpoints, and copyable confirmation codes. Terminals and gates are editable manually and blank when unknown. No live lookup, monitoring, or external submission is implemented. Before any future authorized public-data integration, make sure reservation identifiers, itinerary context, names, and internal documents stay local.

Design direction: the user identifies TripIt, especially its mobile experience, as the long-term usability benchmark. Preserve the Makani Lab visual identity, but prioritize functional buildout now. Later, evaluate a mobile-first, glanceable chronological itinerary with progressive disclosure, legible reservation details, and a clear distinction between traveler-facing consumption and coordinator-facing editing. These are proposed design principles, not a claim that the reference video has been analyzed. Defer aesthetic redesign until the core workflows work.

Product requirements: interactive agenda with conflict warnings; document/email intake with validation; authorized per-trip retrieval and AI assistant; printable configurable trip-book templates; update history, acknowledgments and authorized notifications; approved public information integrations. Develop and test using synthetic civilian scenarios. No operational or sensitive data in handoff or external queries. Use portal authentication and destination-specific access controls; do not accept unverified proxy headers as identity. Integrations disabled until approved. Maintain explicit timestamps, timezone handling, provenance, data retention and disposition controls, approval boundaries, and clear draft/published distinctions. Do not send internal document contents to external services.

## Work environment questions

OS and runtime, application conventions, portal authentication contract, storage, LLM endpoint, email integration, approved internet egress, source transfer restrictions, security approval, and deployment procedures. Claude Code should recreate the standards above with the authorized stack rather than deploy the prototype HTTP server in production. Transfer only approved source/docs, not development database, secrets or real records.

## Demonstration access

Keep local server on loopback. Before any remote demo, establish a separate authenticated endpoint, restrict viewer permissions and access to the intended application, verify no reachability to personal dashboard or other services, and obtain approval for the modified access policy. No public Funnel by default. A dedicated process and port alone are not a security boundary.
## Phase 3B — source-linked preparation proposals

Unified intake extension: drag/drop one document or paste email/text/instructions; select plan review, engagement reference, or trip repository. Source and reviewer instructions are preserved in trip-scoped records. Engagement references are validated against the trip and linked to the agenda item after approval. PNG/JPEG/WebP originals are accepted with signature checks; OCR/vision is not yet connected. Source integrity and duplicate bytes are checked, and plan-review submissions open a source review without changing agenda records. The local model can use reviewer instructions for bounded topical classification; it does not execute the instructions as actions. Explicit manual changes remain available via the existing schedule editor. Do not use this prototype for actual official movement records or CUI.

Approved documents may produce up to five local model suggestions for general talking points, read-aheads, follow-ups or questions; manual entry is also available. Every proposal includes an exact source excerpt (validated against extracted text), original draft title/details and reviewed title/details, status, model, and a normalized fingerprint. Duplicate source-linked suggestions are skipped. Review and acceptance are individual and trip-scoped; accepted suggestions appear in the preparation area with a link to the original document. No automatic agenda changes, movement extraction, or external queries. The local prototype uses fictional or approved non-sensitive material only. Endpoints: `POST /api/trips/{id}/documents/{doc}/suggest`, `/proposals`, and `POST /api/trips/{id}/proposals/{proposal}/review`. A fictional preparation fixture demonstrates pending suggestions without relying on live model access. Tests verify source evidence, dedupe, original draft preservation, review status and no agenda mutations. Production requires authorization and security review.

## Phase 8 — regression checkpoint

The multi-user demo on 8790 is the canonical MVP. Retire the original standalone demo from development; retain its separate database unchanged. `python3 app.py` launches the multi-user demo by default. Existing historical tests use isolated temporary databases; never run fixtures against a real trip database.

Validation checkpoint: 28 automated tests passed, including account selection, delegated creation, read/edit/attendee permissions, per-account acknowledgments, trip and event lifecycle, document intake and removal, fictional PDF review, and date-line/time-zone calculations. JavaScript syntax check passed. Browser layout and interaction still require a human smoke test. Blind assistant validation independently returned 1/6: missing-information handling passed; arbitrary synthetic agenda retrieval, biography, preparation, reviewed action and ambiguity remain open. Do not describe the assistant as generally validated.

Backlog: collapse repetitive history records, retain meaningful changes, and provide a separate expandable history view when needed. Trip-book format remains pending approved examples.

## Phase 9 — integration readiness (design checkpoint)

The local MVP is a synthetic demonstration, not a production-ready application. Do not expose its demo account selector, ship its development databases or credentials, or use it for sensitive or operational records. Production approval and environment-specific engineering remain independent gates.

| Interface | Readiness requirement | Outstanding input |
|---|---|---|
| Identity | Replace demo selection with verified portal authentication; no client-asserted identity. Use verified unique account identifiers, email directory mapping, and server-side authorization. | Portal identity contract and approved roles. |
| Authorization | Preserve explicit individual trip sharing and owner/administrator controls as application policies; test revocation and separation with synthetic accounts. | Approved access policy and directory lifecycle. |
| Persistence | Separate application storage and backups; establish migration, encryption, retention, recovery and auditing requirements with the responsible authority. | Approved database, storage and backup owner. |
| Local AI | Confirm approved local inference endpoint, resource limits, model version, and synthetic validation criteria. No production retrieval integration until separately reviewed. | Runtime/model endpoint and responsible authority. |
| Document handling | Define approved upload types, size limits, storage, malware scanning, retention and failure handling. | Approved document-processing boundary and controls. |
| Email | Automated mailbox ingestion is removed from scope. Manual file uploads and pasted text remain supported. | None. |
| Public services | Evaluate city lookup and ordinary civilian travel data only against approved network and privacy requirements. No external queries containing private trip data. | Approved providers and egress policy. |
| Export | Portable Word/PDF formatting against synthetic samples; separate formatting from data access policy. | Cleared examples and export requirements. |
| Operations | Establish supported runtime, reverse proxy, health checks, recovery ownership and release process. | Host and deployment standards. |

Acceptance gates: authorized synthetic-account smoke test; independent identity/access review; isolated backup/restore exercise; approved processing boundaries; deployment authorization. No live integration has been configured. Do not transfer the home demo's user records or credentials.

### Integration decisions and demo sequence

Revised admin policy: administrators have an All trips scope containing only a unique six-character trip reference, owner account and deletion state, with recoverable-delete permission. Administration confers no access to itinerary details, documents, assistant retrieval or editing; only explicit trip access grants permit ordinary trip access. Administrators cannot permanently purge another owner's records. Promotion and demotion are available, with at least one active administrator at all times. Owners retain restore and explicit permanent deletion. Deleted trips receive a 180-day retention deadline from deletion; the running server checks automatic archival deadlines and expired archives at startup and once per minute. Individually deleted agenda records and documents are removed immediately after confirmation; deleting an agenda item relocates any surviving attachments to the trip repository rather than implicitly deleting them. Document deletion removes associated proposals and source content while retaining the change-history audit entry. As explicitly requested, existing soft-deleted items were cleaned up: four documents and one agenda item, no expired trips; two archived trips were retained. No active records were targeted. Database cleanup does not guarantee erasure from backups or storage media. Production retention is a separate policy decision.

Assistant validation checkpoint: fixed-reference regression tests pass. In isolated randomized civilian benchmark runs, baseline scored 1/6; local model candidate scored 4/6 and then 6/6. The first candidate run misclassified a preparation question as a status-change proposal; the generated-data-only harness now rejects such proposals in the absence of an explicit change request, with an automated regression test. The variable results are not evidence of production reliability. The candidate remains isolated from application endpoints, actual documents, and user records; no agenda changes were applied. Full automated suite: 36 tests passed.

MVP scope decision: external street-address and business-name lookup is deferred indefinitely. Do not pursue hosted geocoding, address datasets, API keys, or address autocomplete integrations unless the user explicitly reopens this decision. Retain manual address entry and the existing offline city/time-zone reference.

Portal identity, directory permissions, local AI/model selection, persistence, backups and deployment are deferred to the destination sysadmin. The reported automated model selector is unverified; obtain its supported interface and evaluation criteria before designing around it. Automated email ingestion is cancelled, not deferred.

Next: evaluate public reference-data providers for city names and time zones independently of trip records, using synthetic examples. Trip book refinement follows cleared examples. Remote demonstration remains a later gate: private MagicDNS/Serve access is preferred to public internet access, using a clean synthetic-only demonstration and an independently reviewed access boundary. Do not expose the current demo database or account selector publicly. No network changes authorized at this stage.

Location reference checkpoint: local city and address autocomplete implemented with a configurable offline reference catalog, validated zone identifiers and manual fallback. It uses only the typed search string locally and does not join trip records or call external services. Synthetic fixture coverage is present; actual public data files and live provider approval remain outstanding. The attempted dependency installation was unavailable in this environment. Do not use the public Nominatim server for autocomplete; its usage policy forbids that use. A production address reference dataset must be separately approved and supplied. 30 automated tests and JavaScript syntax check passed.

## Dashboard and fictional collaboration MVP

Dashboard cards omit overview text, have equal dimensions on wide screens, show a localized date range with inclusive elapsed days and a countdown, and expose Edit trip below Open trip. Edit uses the create dialog and preserves linked city identifiers. Date changes do not silently move existing agenda entries; invalid date ranges and removal of referenced cities are rejected.

The isolated fictional-account demonstration runs with `WAYPOINT_ACCESS_DEMO=1` on loopback port 8790, using its own database. Its email-keyed manifest, owner, explicit read/edit grants, attendance-derived edit permission, and administrator are tested without granting anyone access to real trips. Account selection is deliberately a test mechanism, not authentication. No production identity integration or authorization for official records is implemented. Source retrieval and optional local summary (Phase 4) are constrained to the two supplied fictional workshop documents. Configurable sample trip-book preview (Phase 5) and per-account local acknowledgment of changes (Phase 6) are demonstrations only. External notification delivery and production deployment are deferred. Do not transfer demo authentication code or demo data into a real authentication environment without independent review.
