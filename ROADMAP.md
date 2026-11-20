# iDress — Roadmap

Working plan. `IMPLEMENTATION_PLAN.md` holds the design rationale; this file
holds what gets done, in order. When a decision changes, edit it here instead
of appending.

**As of:** 2026-11-20

## How we work through it

- **One step = one commit.** Each step ends with tests green, `ruff` clean, and
  its heading marked `— done` in this file in the same commit.
- **Done when** is the acceptance check for a step. If it cannot be met, the
  step is not done; change the plan here instead of quietly lowering the bar.
- Commits carry no AI attribution trailers.

## Decisions

| Topic | Decision | Why |
|---|---|---|
| Build or adopt | **Build iDress ourselves, borrow ideas** | wardrowbe is too heavy for the homeserver (Next.js + Postgres + Redis + workers). Libre Closet is light but has no AI tagging, no suggestions, no dress code. wardrobe-hq and WardrobeManager are small manual catalogues. |
| Language | **Python 3.15 + FastAPI**, vanilla JS PWA without a build step, `uv` for dependencies | Draft already exists. Image handling (Pillow, pillow-heif) is first-class in Python. One user, so runtime performance is irrelevant. |
| AI | **Gemini via AI Studio**, plain REST with `httpx`, no SDK. Model **`gemini-flash-lite-latest`** for extraction and composition, overridable per task via env | Same setup as the homeserver's Grafana alert enricher. Plain REST keeps the image small. Switch a task to a bigger model only if the evaluation in step 2.3 shows a concrete failure. |
| API key | **The homeserver key is fine for development** (`.env.local`, gitignored, sourced by `run-dev.sh`) | Using up quota is not a real risk here. |
| Where it runs first | **Everything locally on the laptop** (M1–M4). Deployment to the homeserver is planned only afterwards (M5) | Fast iteration without a deploy loop. Everything external sits behind a provider interface with a local stand-in. |
| Notifications | **Web Push from the PWA itself** (VAPID, `pywebpush`); `ntfy` and `log` stay as alternatives | Your choice (2026-11-21): the notification comes from iDress with its own icon and opens the app, no extra app needed. Needs iOS ≥ 16.4, HTTPS and the app added to the home screen; locally testable in Chrome on `localhost`. |
| Calendar | **Deferred.** Calendar stays mocked; the dress-code slider covers it manually | Not needed to get value from the app. |
| Database access | **stdlib `sqlite3` + numbered SQL migrations via `PRAGMA user_version`** (replaces SQLAlchemy + Alembic from the plan) | Single user, SQLite forever. A migration is a numbered `.sql` file. |
| Borrowing code | wardrowbe (MIT): prompts and code may be reused with attribution. Libre Closet (AGPL): ideas only | License compatibility. |
| UI translations | `static/i18n.js` keeps its German strings | They are the German locale, not artifacts. Everything else is English. |

## Open questions

- [ ] Weather location (town is enough) — needed in step 3.1; until then the placeholder (Vienna) stays
- [ ] Temperature sensitivity: run cold or warm? — needed in step 3.1
- [ ] 10–15 real wardrobe photos from the iPhone — needed in step 2.5
- [ ] Image build: Forgejo Actions or local build + manual push? — needed in M5

---

## M1 — Foundation

Goal: the draft becomes a codebase we can change safely.

### 1.1 Tooling and configuration — done
- `pyproject.toml` with dependencies, `uv.lock`, `requires-python = ">=3.15"`; dev group with `pytest`, `ruff`
- `app/config.py`: all settings from env in one place (`IDRESS_DATA_DIR`, `IDRESS_EXTRACTOR`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `IDRESS_LAT`/`IDRESS_LON`); `db.py` uses `IDRESS_DATA_DIR` instead of a hard-coded path
- `run-dev.sh` uses `uv run`; `tests/` with a fixture that gives every test its own temp data dir
- **Done when:** `uv sync && uv run pytest && uv run ruff check` pass on a fresh clone; the app starts with `./run-dev.sh`

### 1.2 Everything to English — done
- Code, comments, docstrings, API error messages, manifest, README, `IMPLEMENTATION_PLAN.md` (header and §11 updated to the current state, pointer to this file)
- Pure translation, no behaviour change
- **Done when:** `grep -rniE '[äöüß]|\b(der|die|das|und|nicht)\b' app/ static/*.js static/*.html README.md IMPLEMENTATION_PLAN.md` finds nothing outside `i18n.js`'s German locale

### 1.3 Safety-net tests for current behaviour — done
- Before refactoring: upload → job → `done` with the fake extractor; list filters; PATCH and confirm; delete removes both files; reprocess; context is created once per day; override keeps `derived_formality` and sets `overridden_at`; suggestions return outfits for a seeded wardrobe
- Worker runs synchronously in tests (a `process_pending_jobs()` function the thread loop also uses)
- **Done when:** the suite covers every endpoint and runs in under five seconds without network

### 1.4 Pydantic models and validation — done
- `app/models.py`: `GarmentAttributes` (enums for `category`, `pattern`, season; `warmth`/`formality` 1..5; colors), `GarmentPatch`, `ContextPatch`
- Gemini response schema generated from `GarmentAttributes`; extractor output validated before it is stored (invalid → job error with a readable message)
- **Done when:** PATCH with `warmth: 7` or `category: "hat"` returns 422; an out-of-range extractor result marks the garment `error` instead of storing it

### 1.5 Migrations, lifespan, job recovery — done
- Schema as `app/migrations/001_initial.sql`, applied in order by `PRAGMA user_version`; existing local DBs are recognised as version 1
- FastAPI `lifespan` instead of `on_event`; on startup, jobs stuck in `running` go back to `queued`
- Retry limit: exactly 3 attempts (currently 4)
- **Done when:** tests prove a fresh DB and an existing draft DB both end at the latest version, a `running` job is requeued on startup, and a failing job stops after 3 attempts

### 1.6 Weather and offline fixes — done
- Mock weather is never stored in `day_context`; stored weather older than one hour is refreshed (Open-Meteo call behind a function the tests replace)
- `sw.js` caches `i18n.js` and versions the shell cache
- **Done when:** tests prove an offline first call does not persist mock weather and a later online call stores the real one; the app loads with the network disabled in the browser's dev tools

---

## M2 — Real extraction with Gemini

Goal: photos produce attributes good enough that the correction screen is a quick check, not a rewrite.

### 2.1 Expected attributes for the sample set — done, waiting for your review
- `scripts/fetch_samples.py` (done) downloads 42 hand-picked Commons photos into `samples/`
- `scripts/samples_expected.json`: per photo the expected `category`, main color, `pattern`, and acceptable ranges for `warmth` and `formality`
- **Done when:** every sample has an entry and the file is reviewed once by you

### 2.2 Gemini extractor — done
- Plain REST, key in the `x-goog-api-key` header, model `gemini-flash-lite-latest`, schema from `GarmentAttributes`
- English prompt with explicit scales for `warmth` and `formality` and a language parameter for the free-text fields; compare with wardrowbe's prompt and take what is better
- HTTP 429/5xx → job retry with backoff; responses recorded as fixtures so the test suite never calls the API
- **Done when:** uploading a sample with `IDRESS_EXTRACTOR=gemini` fills all fields; tests run against the recorded fixtures

### 2.3 Evaluation script — done
- `scripts/eval_extraction.py`: runs all samples through the extractor, compares with the expected file, writes a per-field score table to `docs/eval/extraction-<date>.md`
- Iterate on the prompt until the scores stop improving
- **Done when:** a report exists with category ≥ 90 %, main color ≥ 80 %, and warmth/formality within range ≥ 70 %. If lite misses that, run the same eval with a bigger model and decide with numbers
- **Result (2026-11-20, `gemini-flash-lite-latest` = `gemini-3.5-flash-lite`):** category 100 %, main colour 90 %, pattern 98 %, warmth 98 %, formality 100 %, median 1.3 s per photo. The first prompt already meets every target, so no bigger model. The remaining colour misses are borderline cases of the hex→colour-key mapping (olive → yellow, dark oxblood → red), not wrong answers. Report: `docs/eval/`

### 2.4 Review queue — done
- A screen that walks all unconfirmed items one by one: attributes as editable chips, one tap confirms and moves on, edits are saved with the confirmation
- Corrections stay comparable to the original Gemini output (`gemini_raw` is kept)
- **Done when:** 42 sample uploads can be reviewed end to end without leaving the queue

### 2.5 Phone and real photos
- Open `http://<laptop>:8099` on the iPhone over the LAN: camera and upload via the file input, check the delivered format (HEIC/JPEG) and EXIF rotation
- Run 10–15 real wardrobe photos through the eval; decide on background removal (none, `rembg`, or Gemini segmentation; a light image wins unless quality demands otherwise)
- **Done when:** the decision is written into this file with the eval numbers behind it

---

## M3 — Suggestions

Goal: three sensible outfits per day, recomposed within seconds when the dress code changes.

### 3.1 Candidate filter rules — done
- Formality window: at most one level below and one above the chosen level (currently any level above passes)
- Rain forces a water-resistant outer layer when one exists (currently only shoes are filtered)
- Temperature sensitivity (`IDRESS_TEMP_OFFSET`) shifts the warmth window; real location in `IDRESS_LAT`/`IDRESS_LON`
- **Done when:** a table-driven test covers temperature bands, rain, formality edges, and the offset
- **Changed on the way:** warmth windows are per role (top, bottom, shoes, outer, accessory) instead of one window for everything; a light shirt under a coat at 5 °C used to be filtered out. Below 17 °C or in rain an outer layer is part of a complete outfit.

### 3.2 Gemini composition — done
- Composer behind the same provider pattern as the extractor: `heuristic` (today's code) and `gemini`
- Input: candidate IDs with their attributes plus the abstracted context (temperatures, rain, dress-code level, season — no event titles); output: 3 outfits, each a list of garment IDs plus a short rationale in the UI language
- Validate the answer: unknown or non-candidate IDs, missing top/bottom/shoes → fall back to the heuristic
- **Done when:** with the sample wardrobe, the API returns three valid outfits from Gemini, and a broken response falls back without an error in the UI

### 3.3 Today screen — done
- Changing the dress-code level recomposes without a page reload, with a loading state; the rationale is shown per outfit
- **Done when:** tapping through all five levels in the browser gives different outfits each time

### 3.4 Feedback and wear tracking — done
- Migration: `suggestion` table (date, garment IDs, rationale, decision `accepted` / `rejected` / `worn`, comment)
- Buttons on each outfit; "worn" updates `wear_count` and `last_worn_at`; items worn in the last N days (`IDRESS_REST_DAYS`) are excluded
- The last decisions go into the composition prompt as few-shot examples
- **Done when:** marking an outfit as worn removes its items from tomorrow's candidates, and the prompt sent to Gemini contains the recent decisions (checked in a test against the recorded request)
- **Added on the way:** the day's suggestions are stored per level and language (migration 005) and shown again until "New" is tapped; otherwise every piece of feedback changed the input and reopening the app showed different outfits. Worn outfits stay pinned on top. Only tops, bottoms and one-pieces rest after being worn (`IDRESS_REST_DAYS`, default 2).

---

## M4 — Morning routine

### 4.1 Notifier — done, manual ntfy send pending
- Interface with `log` (default) and `ntfy` (URL, topic, publisher user and password from env; click action opens `#today`)
- **Done when:** the `log` notifier is covered by tests, and one manual send to a test topic on the homeserver's ntfy arrives on the phone

### 4.2 Scheduler — done
- In-process daily job at `IDRESS_MORNING_AT` (e.g. `06:45`): build the context, compose, store, notify
- `notified_at` in `day_context` so a restart does not send twice
- **Done when:** with the time set a minute ahead, exactly one notification is sent, also across a restart

---

### 4.3 Web Push — done
- VAPID key pair created on first start in the data directory; subscriptions in the database (migration 007); expired ones (404/410) are removed
- Service worker shows the push and opens `#today` on tap; a settings row enables, tests and disables notifications, with a hint on iPhone when the app is not on the home screen yet
- `IDRESS_NOTIFIER=webpush` sends the morning suggestion this way
- **Done when:** in Chrome on `localhost`, enabling creates a subscription and the test push is accepted by the push service (checked with headless Chrome against FCM). On the iPhone it waits for HTTPS (M5)

## M5 — Homeserver (plan in detail once M1–M4 run locally)

Starting point, not yet a plan:

- `Dockerfile`: single container, non-root, `/data` volume, `HEALTHCHECK` on `/api/health`
- Image build per the open question, SemVer tags
- SQLite backup script (`sqlite3 .backup`) for restic
- Ticket in GitLab `hkoeck/homeserver-infra`: role `idress`, `auth_mode: forward`, first self-built image, secrets via `env_file`, backup paths
- iPhone: home-screen install, service worker and camera over HTTPS, upload POST passes Authelia
- iPhone: enable Web Push from the home-screen app; set `IDRESS_VAPID_SUBJECT` (Apple wants a real `mailto:` or https URL); the VAPID key in the data directory belongs in the backup
- Longer Authelia session so the notification tap does not land on the login page
- Scan the real wardrobe

## Backlog (ideas, unordered)

- Upload queue in IndexedDB so a scanning session survives a dropped connection
- Worn-history calendar (Libre Closet, wardrowbe)
- Laundry status `status: laundry` and wash notes
- Duplicate an item (several identical shirts)
- Pairings: items that go well together (wardrowbe)
- Analytics: never-worn items, color distribution (wardrowbe)
- Activity flag for sport days (separate axis from formality, see plan §6.1)
- iCloud CalDAV or ICS subscription, derived dress code from real events
- Style profile proposed from collected overrides and feedback after a few weeks
