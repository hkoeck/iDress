# iDress — Roadmap

Working plan. `IMPLEMENTATION_PLAN.md` holds the design rationale; this file
holds what gets done, in order. When a decision changes, edit it here instead
of appending.

**As of:** 2026-11-21

## How we work through it

- **One step = one commit.** Each step ends with tests green, `ruff` clean, and
  its heading marked `— done` in this file in the same commit.
- **Done when** is the acceptance check for a step. If it cannot be met, the
  step is not done; change the plan here instead of quietly lowering the bar.
- Commits carry no AI attribution trailers.
- **Bugs and concrete tickets live in the Forgejo issues** of this repo. This file is the plan.
- **Fix order:** test locally, commit, close the issue, then build and release. An issue does not wait for a check in production; reopen it if production shows it is still broken.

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
- Run 10–15 real wardrobe photos through the eval (background removal is decided in 8.1)
- **Done when:** the eval numbers for real photos are written into this file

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

### 4.1 Notifier — done
- Interface with `log` (default) and `ntfy` (URL, topic, publisher user and password from env; click action opens `#today`)
- **Done when:** the `log` notifier is covered by tests. The manual ntfy send was dropped because Web Push (4.3) is the notifier in use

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

## M6 — Profiles: Herwig and Kerstin

Goal: two people share one installation, each with their own wardrobe, dress
code, suggestions and morning notification. No accounts and no permissions:
whoever holds the phone picks the profile.

### 6.1 Data model — done
- Migration: `person` (id, name, colour, temperature offset, morning time, rest days, language, optional Authelia user name)
- `garment.owner_id`, required: every garment belongs to exactly one person, no shared items (your decision, 2026-11-21). Existing garments go to the first profile
- Per person: `day_context` (date, person) — Herwig's Monday is business, Kerstin's may be casual —, `suggestion`, `suggestion_set`, `push_subscription`
- Settings that are personal today move from env into `person`: `IDRESS_TEMP_OFFSET`, `IDRESS_MORNING_AT`, `IDRESS_REST_DAYS`, `IDRESS_LANG`. Env stays for server things (keys, location, notifier)
- **Done when:** the migration turns the current database into one profile without losing anything, and every query that reads garments, context, suggestions or subscriptions is scoped to a person (tests for both profiles side by side)

### 6.2 API and profile switch — done
- Every request carries the person (`X-Person` header, set by the UI); a missing or unknown person is a 400, not a silent default
- `GET/POST/PATCH /api/persons` to list, add and edit profiles
- Each device picks its profile once and remembers it; it stays switchable. Pre-selecting through the Authelia `Remote-User` header exists in the API but is deliberately not linked (#11)
- UI: avatar chip in the top bar, switch in one tap, choice remembered per device; first start asks who you are
- **Done when:** switching profile changes wardrobe, Today and settings without a reload, and two browsers with different profiles do not see each other's suggestions

### 6.3 Morning notification per person — done
- The scheduler loops over persons; each gets their outfit at their own time on their own subscribed devices
- **Done when:** two profiles with different times each receive exactly one notification (test)

### 6.4 Clothes beyond a men's wardrobe — done
- Extraction prompt and anchors cover skirts, dresses, heels, ballet flats, blouses, tights, bags and jewellery
- New category `legwear` (tights, leggings): warmth matters under skirts and dresses in winter; the composer may add it to a skirt or dress outfit
- Composition shapes: top + bottom, dress (+ legwear), and optional outer layer; up to three accessories
- Sample set gets women's garments; eval thresholds as in 2.3
- **Done when:** the eval passes for the extended sample set and a dress outfit with tights is composed at 5 °C
- **Result:** 22 women's samples added (Commons has few modern pieces, several are museum objects). Eval over 64 samples: category 100 %, main colour 92 %, pattern 98 %, warmth 98 %, formality 100 %. Whether a bottom or one-piece leaves the legs bare is read from its type (skirt, dress, Rock, Kleid …), not a new field.

## M7 — Edit everything — done

Goal: nothing Gemini decided is final, and no setting needs a server restart.

- Garment sheet: colours (swatches with a colour picker and name), materials (chips with add/remove), seasons (four toggles), owner (Herwig / Kerstin), status including "retired" (out of suggestions, kept for history)
- Photo: replace, rotate 90°, crop; re-runs the extraction on request
- Add a garment by hand when there is no photo yet (placeholder image)
- Outfit on Today: swap one piece ("another top"), remove an accessory, or add one from the candidates; the edited outfit is what "Wearing it" records
- Profile settings in the UI: name, colour, temperature offset, morning time, rest days, language
- Wear history per garment: list of days worn, with undo of a wrong "Wearing it"
- **Done when:** every attribute shown in the sheet can be changed and is validated by the same Pydantic models, and swapping a piece is checked by the composition rules
- **Notes:** wear counts are now computed from the worn outfits instead of incremented, so undo is exact. Cropping works on the stored 1600 px image; there is no separate original to go back to. Photo URLs carry the file name as a version, so edited photos are never served from the browser cache.

## M8 — Visual redesign — done

Goal: from "iOS settings screen" to a calm, image-led wardrobe app.

### Findings
- **The photos carry the look, and ours are messy:** hangers, beds, shop shelves, people. wardrowbe shows every garment on the same light neutral background; Libre Closet removes the background and arranges cut-outs as a flat-lay. With mixed backgrounds no styling saves the grid
- **Today has no hierarchy:** weather card, segmented control and five 60 px thumbnails per outfit carry the same weight; the rationale is small grey text. In wardrowbe the outfit is the hero: large item tiles, a headline ("Chic black ensemble for a rainy date"), two or three bullet points, and two clear actions
- **No identity:** system font, system blue, grouped grey background — it is the look of the iOS Settings app, not of a wardrobe. Neither reference app is special here either (wardrowbe is plain shadcn, Libre Closet a dark admin theme); this is where iDress can be better than both
- **Settings sit at the bottom of Today**, the dress-code reason is a sentence of grey text, and there is no personal greeting

### 8.1 Background removal — decided: not now
- Cut-outs as transparent WebP next to the original; the original stays for re-extraction
- Candidates, measured on the sample set (quality of edges, hangers and hands removed, time per photo, image size): `rembg` with a small model (`u2netp` or `isnet`, CPU, adds onnxruntime), and a Gemini image model (`gemini-*-flash-image`, no new dependency, cost per photo; risk: generative edits change the garment)
- **Done when:** a comparison sheet of both on all samples exists and the decision is written here
- **Result (2026-11-21): no background removal for now.** Neither candidate works with the current setup:
  - `rembg` needs `onnxruntime`, which has no wheels for Python 3.15 yet; using it means going back to Python 3.13 for the whole project.
  - Gemini image models (`gemini-*-flash-image`) have no free-tier quota on our key (HTTP 429, limit 0); they need a billing account. Cost per photo would be cents.
  - Segmentation masks from the Flash text models arrive as segment tokens (`<seg_54>…`), not as images, and the boxes are rough.
  - The redesign therefore works with the photos as they are: uniform tiles on a calm background, plus manual cropping (M7). **Your decision when you want cut-outs:** enable billing for the image model, or accept Python 3.13 for `rembg`.

### 8.2 Design direction — done
- Two static mockups of Today and Wardrobe, rendered as screenshots for you to choose from:
  - **A "Atelier":** warm off-white background, one deep accent colour, a serif display face for headings (self-hosted, no font CDN), cut-outs on soft tinted tiles
  - **B "Studio":** cool neutral greys, near-black text and buttons, a geometric sans, high contrast, large imagery — closer to wardrowbe, more restrained
- Both: light and dark, phone and desktop
- **Done when:** you have picked one (or a mix)
- **Result:** both styles are built as design tokens over one layout, so the mockups are the real app. No craft colours: Atelier is warm near-black on off-white with taupe as the only accent, profile colours come from a muted palette. Default is **Atelier**; switch under profile → Design (stored per device). Screenshots of both, light and dark, phone and desktop, were reviewed.

### 8.3 Implementation — done
- Design tokens (colours, type scale, radii, spacing) in one place in `app.css`; fonts self-hosted
- Today: greeting with name and weather in one line ("Good morning, Kerstin · 5–11° · rain"), dress code as compact pills with the reason on tap, outfits as a swipeable carousel of large flat-lay collages with a Gemini headline, bullets and the three actions
- Wardrobe: cut-outs on uniform tiles, category tabs, colour filter, badges for "to review", "in the laundry", "never worn"
- Settings move into a profile sheet behind the avatar
- Empty states and loading skeletons in the new style; the detail sheet as a full page on desktop
- **Done when:** screenshots of every screen in light and dark, phone and desktop, match the chosen mockup, and no screen still uses the old grouped-list look

## M9 — Own style — done

Goal: each person says what they like; suggestions follow it.

- Per person (migration 010, `person.style`): up to four styles, colours liked and avoided (colour keys), patterns avoided, own rules in plain words. Favourite garments get a star (`garment.favorite`)
- Soft preferences, never filters: the heuristic ranks favourites and liked colours first and avoided colours and patterns last; the composition prompt carries the style and marks favourites. A tight day still gets an outfit
- "Suggest from my feedback": Gemini reads the last 30 decisions with comments, the most worn and the favourite garments, and proposes a profile; empty fields of the proposal keep the current values, and nothing is saved until the person saves it
- Edited under profile → My style

## M10 — Rules compared with wardrowbe — done

wardrowbe scores every item and sends the best 70 to the model; iDress filters
with hard rules first. Taken over where it fits:

- **No empty roles:** when the rules leave a needed role empty, the two closest pieces come back as stopgaps; they rank last, the model sees them as stopgaps, and the UI says which kind of garment is missing (wardrowbe keeps 4 per essential role)
- **Feels-like temperature** from Open-Meteo instead of the plain average; the weather line shows it when it differs
- **Day swing:** from 8 °C spread, layerable tops and outer layers rank first and the prompt asks for layers that work without the outer one
- **Styling principles** in the prompt (colour schemes, at most three colours, texture contrast, balanced volume) and **rotation** (times worn per candidate)
- Not taken: time of day, body measurements, pair scores from feedback (pairings stay in the backlog)

## M11 — Motto of the day — done

- Each person can set a free-text motto (max 80 characters) for today or tomorrow on the Today screen, so a motto set in the evening reaches the next morning's push (migration 014)
- The motto steers Gemini within the rules: weather and dress code still filter the candidates and validate the result. It takes priority over the styling advice, and the text must not claim colours the pieces do not have
- It is the one free text about the day that is sent to Gemini. The heuristic ignores it, and the UI says so
- Tomorrow is a preview: looks can be edited and rated, but not marked as worn
- **Checked (2026-11-21):** with "alles in Blau" on a demo wardrobe that has only two blue main pieces, 11 of 24 main pieces across six looks were blue (at most 12 were possible), up from 4 of 24 with the first prompt

## Beta 0.1.0-beta.1 — 2026-11-21

- `Containerfile` (python:3.15-slim, uv from the lockfile, unprivileged user, `/data` volume, health check, `TZ=Europe/Vienna`, forwarded headers trusted); built and tested with podman: health, demo wardrobe, Gemini outfits, data kept across container recreation
- Demo mode: empty profiles can load a bundled men's or women's wardrobe (49 pieces each, attributes extracted beforehand, no model calls), marked as demo and removable in one go (migration 012)
- Version from `pyproject.toml` in `/api/health` and the sidebar
- Release: git tag `0.1.0-beta.1` on Forgejo. **The image is not in the Forgejo registry:** `/v2/` sits behind Authelia, so `podman push` from the laptop cannot authenticate. The image is saved as `dist/idress-0.1.0-beta.1.tar` (local only)

## Beta 0.1.0-beta.2 — 2026-11-21

- Demo mode replaces loading example garments into a real profile: a separate data set in `<data>/demo` (own SQLite file and photos), selected per browser by a cookie and a plain ASGI middleware (`db.use_dataset`). Built on first use from the bundle (no model calls) with two demo people, Max and Lena, their style profiles and six worn days; "Reset" rebuilds it. The worker serves both data sets; the morning job only the real one
- Tested in the browser: enter from an empty wardrobe, banner, 49 garments and three looks, delete stays in the demo, reset restores, exit returns to the untouched real data

## Release 0.1.0 — 2026-11-21

- Tagged as `0.1.0` because the homeserver roles pin strict `X.Y.Z` tags (decision in infra#470). The registry image comes from the release workflow once the runner from infra#471 is up

## Release 0.1.1 — 2026-11-21

- Fixes from the first production day: push delivery, expired sessions, demo mode and container shutdown (Forgejo issues #1–#10, details in `CHANGELOG.md`)
- All of these issues are closed after local verification

## Release 0.1.2 — 2026-11-21

- The scan screen can also choose existing photos on a phone (Forgejo issue #12)

## Release 0.1.3 — 2026-11-21

- Two new visual styles, Material and iOS, checked against the Material 3 tokens and Apple's Human Interface Guidelines
- Outfit collages without holes

## Release 0.1.4 — 2026-11-21

- Motto of the day for today or tomorrow (M11, migration 014)

## Release 0.1.5 — 2026-11-28

- Categories dress, skirt, coat and bag (migrations 015 and 016)

## Release 0.1.6 — 2026-11-28

- More varied suggestions: memory of recent days, wider choice where only one piece fits

## Release 0.1.7 — 2026-11-28

- Wardrobe rotation, a dress or skirt look, outfit around a garment, more filters, "worn" from the notification

## CI and releases — done

- Forgejo Actions with a runner on the homeserver (infra#471). The chain: tag `X.Y.Z` → runner tests and builds → registry → `container_sources.yml` picks up the tag like for any upstream image
- `.forgejo/workflows/ci.yml` runs ruff and pytest on pushes to `main`; `release.yml` builds and pushes the image on a tag and can be re-run by hand for an existing tag

## M5 — Homeserver — live (infra#470)

iDress runs in production behind Authelia, with the image from the Forgejo registry and backups of the database, photos and VAPID key. Still open:

- One tap on a push notification on the iPhone and on Android, with a valid session (closes infra#470)
- Scan the real wardrobe

## Backlog (ideas, unordered)

- Upload queue in IndexedDB so a scanning session survives a dropped connection
- Worn-history calendar (Libre Closet, wardrowbe); history per garment exists
- Plan an outfit for a later day, e.g. a trip (Libre Closet)
- Wash notes (the laundry status exists)
- Duplicate an item (several identical shirts)
- Pairings: "what goes with this piece?" from the garment sheet (wardrowbe)
- Statistics: most, least and never worn, colour distribution (wardrowbe)
- Activity flag for sport days (separate axis from formality, see plan §6.1)
- iCloud CalDAV or ICS subscription, derived dress code from real events
