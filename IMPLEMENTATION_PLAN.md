# iDress — Implementation plan

**First written:** 2026-10-17 · **Updated:** 2026-12-03

This document holds the design and the reasons behind it. The working plan
(what gets done next, in which order, with acceptance checks) is
**[ROADMAP.md](ROADMAP.md)**. Where the two disagree, ROADMAP.md wins; the
superseded decisions are marked below.

---

## 1. The product in one sentence

An installable web app (PWA) for the iPhone that suggests what to wear today
from the photographed wardrobe, the calendar and the weather. Gemini reads the
photos and composes the outfits.

## 2. Architecture decisions (made, with reasons)

| Decision | Chosen | Why, and what was rejected |
|---|---|---|
| Client | **PWA**, added to the home screen | Native iOS is out: without a Mac it would need xtool/rcodesign, a 10 GB Xcode SDK and, with a free Apple ID, weekly re-signing over USB. The only real loss is a home-screen widget. A native app could use the same backend later. |
| Calendar | **CalDAV against `caldav.icloud.com`, server-side** — *deferred, see ROADMAP.md* | Browsers have no calendar API. EventKit would only see events on the device and only while the app is open, which makes a push at 06:45 impossible. CalDAV decouples the calendar from the client platform entirely. |
| Database | **SQLite (WAL)** | One user, ~100 items, one write per day. Postgres would be a second container, a volume, a health check and a pool that never do anything. *Access via stdlib `sqlite3` with numbered migrations instead of SQLAlchemy, see ROADMAP.md.* |
| Processes | **One container**: FastAPI serves the API *and* the static PWA assets | Same origin, no CORS, one Traefik router, one image. |
| Auth | **Authelia ForwardAuth** (`auth_mode: forward`) | A PWA is a browser context, session cookies work normally. So no bearer token of its own and no bypass on `/api/*`; that would only be needed for a native app. |
| Weather | **Open-Meteo** | Free, no API key, no registration. |
| Outfit logic | **Two stages: deterministic filter in Python, then Gemini composes** | See §7. Sending the whole wardrobe to the model would be more expensive and worse. |
| Dress code | **Derived, but visible and overridable with one tap** | Deriving it from the calendar is a guess. Keeping it invisible means a wrong guess gives a wrong suggestion with no visible reason. As a pre-set control, the failure case becomes a two-second correction, and the correction is the learning signal at the same time (§7). |
| Embeddings / vector search | **Not in v1** | Gemini reasons over the extracted attributes. Embeddings would be needed for visual similarity and duplicate detection, which are not v1 problems. No speculative column in the schema. |
| Background jobs | **Job table in SQLite + in-process worker task** | No Celery, no Redis. One user, jobs are Gemini calls of a few seconds. |

## 3. Repository layout

| What | Where |
|---|---|
| App code (FastAPI + PWA) | repo `iDress` in Forgejo, working copy `~/Projects/iDress` on the laptop |
| Container image | built per the open question in ROADMAP.md, pushed to the Forgejo registry, SemVer tags |
| Ansible role `idress` | `homeserver-infra/roles/idress/` (requested via a GitLab ticket; the homeserver is developed on the server itself) |
| Image pin, service registration | `homeserver-infra/group_vars/all/` |
| Secrets (Gemini key, ntfy publisher) | `homeserver-config` vault |

`idress` would be the **first self-built image** in the infrastructure; all
existing roles pull upstream images. `container_sources.yml` therefore needs an
entry pointing at the Forgejo registry instead of Docker Hub, with a simple tag
regex (`^\d+\.\d+\.\d+$`).

---

## 4. Phase 0 — spikes before real code

Three tests, each with a clear pass/fail. Each can overturn the plan.

### S1 — iCloud CalDAV (deferred)
A script that lists the calendars with an Apple ID + app-specific password and
prints today's events (`python-caldav`, discovery via `/.well-known/caldav`,
then PROPFIND on the principal).

- **Pass:** calendar list and events arrive.
- **Fail:** fall back to an iCloud share link as an ICS subscription
  (read-only, delayed; the link is a secret and belongs in the vault).
- **Note:** the Apple ID needs 2FA. Managed Apple IDs cannot create
  app-specific passwords. A browser `GET` returns HTTP 400; that is expected.

### S2 — Gemini photo → structured attributes
Photograph a garment, send it through a vision model with a response schema,
get the attributes from §5 back.

- **Pass:** category, colours and material are usable.
- **Partial fail (expected):** `warmth` and `formality` are off. Not a blocker,
  but the reason for the correction screen in phase 1.
- In ROADMAP.md this became steps 2.1–2.3: a sample set, an evaluation script
  and score thresholds.

### S3 — PWA on the real iPhone
Minimal PWA with manifest and service worker, behind Traefik, added to the home
screen: take a photo and upload it to a stub endpoint.

- **Pass:** installation, camera and upload work in standalone mode.
- Check **which format Safari delivers** (HEIC or JPEG); that decides whether
  `pillow-heif` is mandatory.
- Also check that Authelia lets the upload POST through untouched.

---

## 5. Phase 1 — backend skeleton and wardrobe capture

**Scan first.** No calendar, no weather, no suggestions in this phase.

### Data model

```
garment
  id              integer pk
  created_at, updated_at
  photo_path      text        -- original, EXIF stripped, long edge 1600px
  thumb_path      text        -- 400px
  category        text        -- top | bottom | outer | shoes | accessory | onepiece
  subcategory     text        -- "oxford shirt", "chinos"
  colors          json        -- [{name, hex}]
  pattern         text        -- solid | striped | checked | printed
  materials       json        -- ["cotton", "elastane"]
  warmth          integer     -- 1..5
  formality       integer     -- 1..5  (1 lounge … 5 formal)
  water_resistant boolean
  layerable       boolean
  season_tags     json
  status          text        -- active | laundry | retired
  last_worn_at    date
  wear_count      integer
  user_notes      text
  gemini_raw      json        -- raw output, for debugging and reprocessing
  confirmed_at    timestamp   -- NULL = not yet checked by the user
  extract_state   text        -- pending | done | error

job
  id, kind, payload json, status, attempts, last_error, created_at, updated_at
```

Keep `gemini_raw`: when the extraction prompt improves, the whole wardrobe can
be re-evaluated without taking new photos.

### Upload and scan pipeline

You stand in front of the wardrobe and photograph 30 items in a row. **Nobody
waits for Gemini after each photo.**

1. `POST /api/garments` takes the image as multipart, stores the file
   immediately, creates a `garment` row and answers `202` with the id
2. Image processing: HEIC→JPEG if needed, **apply the EXIF orientation**
   (iPhone photos arrive rotated), strip the remaining EXIF (GPS!), resize,
   thumbnail
3. Job `extract_attributes` goes into the table; the worker picks it up, calls
   Gemini, writes the attributes and `gemini_raw`
4. The PWA shows the tile immediately with a local thumbnail and an
   "analysing" state, and polls the status

Prompt note: tell the model explicitly to ignore background, hanger and
lighting. Background removal (`rembg`) is an option if results are poor; the
decision is roadmap step 2.5.

### Correction screen

Not optional. Gemini will regularly misjudge `warmth` and `formality`, and the
whole recommendation logic rests on these two fields. After a scanning session,
a review queue of all items with `confirmed_at IS NULL`: attributes as editable
chips, one tap confirms. The corrections are later the material for improving
the prompt.

### API (phase 1)

```
GET    /                         PWA shell
GET    /sw.js
GET    /api/health
POST   /api/garments             multipart → 202 {id}
GET    /api/garments             filters: category, status, unconfirmed, q
GET    /api/garments/{id}
PATCH  /api/garments/{id}        user corrections, sets confirmed_at
DELETE /api/garments/{id}
GET    /api/garments/{id}/photo?size=thumb|full
POST   /api/garments/{id}/reprocess
```

### PWA skeleton

Manifest (`display: standalone`, icons 192/512, theme colour), a service worker
for the app shell. No framework: the app has three screens (scan, wardrobe,
today).

### Tests

`pytest` with the `httpx` test client. Gemini sits behind a protocol and is
replaced in tests by a fake with recorded responses; no real API calls in the
suite.

---

## 6. Phase 2 — context: weather and calendar

- **Open-Meteo**: daily forecast for the fixed location, cached (hourly is
  enough). Relevant: min/max temperature, precipitation, probability, wind.
- **CalDAV sync** (deferred): poll every 15 minutes, store events of the next
  48 h.
- **Dress-code derivation**: local rules — calendar name (`Work` vs
  `Private`), keyword list, external attendees, all-day events. No Gemini call
  for the classification: for unclear titles the most likely level is pre-set
  and the user corrects it if it does not fit (§6.1). A human who is looking at
  the screen anyway is faster and more accurate than a model call, and no event
  content leaves the house.
- **Season** goes into the context as `season`. It is a *soft* hint for stage
  2, not a filter: the weather carries most of it through the temperature, but
  not all — linen at 22 °C in October is not the same as at 22 °C in June.
  Hard exclusions only for the few real cases (no sandals in rain); otherwise a
  calendar date would block an item that fits the actual weather.
- **Privacy, deliberate decision:** Gemini gets **abstracted labels**, not
  event titles. Because classification is not done by Gemini (above), the model
  effectively sees only the chosen dress-code level of the calendar data.

### 6.1 Dress code as an overridable suggestion

The day screen shows the weather and the dress-code level at the top as a
pre-set segmented control. The derived level is pre-selected, a tap changes it,
and a line below says *why* this level was pre-selected ("calendar 'Work',
event with external attendees").

**Both values** are stored:

```
day_context
  date                pk
  weather_json        -- snapshot at creation time
  derived_formality   integer   -- what the rules said
  derived_reason      text      -- reason key for the explanation line
  derived_reason_args json      -- its parameters
  chosen_formality    integer   -- what the user actually wanted
  overridden_at       timestamp -- NULL = suggestion accepted
```

The difference between `derived_` and `chosen_` is the real gain: systematic
deviations become visible and let the rules be sharpened without anyone having
to put their style into words up front. If Friday was turned down from
business casual to casual three times, that is a rule, not a hunch.

Two more things fall out of it: an empty calendar is no longer a special case
(default plus control is enough), and "today I want to dress up anyway" becomes
expressible without a feature for it.

Dress-code levels, identical to `formality` 1..5:

`1 Lounge · 2 Casual · 3 Smart casual · 4 Business · 5 Formal`

Sport is not a formality level but a separate axis (activity). A scale with
sport in the middle cannot be ordered, and the filter in §7 would give
nonsensical results. Sportswear comes later via an activity flag on the day
context.

### 6.2 Multiple languages (German and English to start)

Rule: **nothing language-dependent in the database.** `category`, `pattern`,
`season_tags` and colour names are keys; the dress-code reason is stored as a
key plus parameters (`derived_reason` = `"reason.external"`,
`derived_reason_args` = `{"time": "11:00"}`), not as a finished sentence.
Weather codes stay codes. The language switches without touching data.

Translation happens in the frontend (`static/i18n.js`); language detection via
`localStorage` → `navigator.languages` → German as the fallback.

One exception remains: `subcategory` and colour names from real Gemini calls
are free text in the language that was active while scanning. The upload
endpoint therefore takes a `lang` parameter that goes into the extraction
prompt, and the display falls back to the raw value for unknown keys. A cleaner
solution would be a fixed catalogue of canonical garment types Gemini has to
map to; deliberately not built for v1.

## 7. Phase 3 — recommendation logic

Two stages:

**Stage 1, deterministic in Python.** A candidate set is filtered from the
wardrobe: `status = active`, `warmth` matching the temperature window,
`formality` matching **`day_context.chosen_formality`** (not
`derived_formality` — the user has the last word), not worn in the last N days,
a water-resistant outer layer when it rains.

When the user changes the level, filtering and composition run again. The
screen has to handle that without a reload: a tap on "Business" gives different
outfits within a few seconds.

**Stage 2, Gemini.** Only the candidates as structured JSON plus a context
summary go to the model, with the task to build three complete outfits with a
short rationale each.

Why: sending the whole wardrobe costs more tokens and gives worse results,
because the model would also have to keep the basic rules ("no linen shirt at
2 °C") itself. Hard rules belong in code, matters of taste go to the model.

**Feedback loop:** store `accepted` / `rejected` / `worn` per suggestion, with
an optional comment. The latest decisions go into the next prompt as few-shot
examples. No training, no fine-tuning, only context.

## 8. Phase 4 — morning routine

*Superseded: notifications go through the homeserver's ntfy instead of Web
Push, see ROADMAP.md M4.*

- In-process scheduler: fetch the context in the morning, create the
  suggestion, send the notification.
- **Raise the Authelia session length**, or the tap on the notification
  regularly lands on the login page instead of the suggestion.

## 9. Phase 5 — infrastructure

Follows the homeserver's new-service checklist. Deviations and pitfalls:

1. `container_versions.yml` — `idress_version`
2. `container_sources.yml` — Forgejo registry instead of upstream, simple tag
   regex. No `strip_prefix`/`add_prefix` needed if we do without `v`.
3. `services.yml` — `container_services`, catalogue entry:
   `auth_mode: forward`, `has_runtime_state: true`, suitable `layer`
4. Homepage: `homepage_discovered_services` **and** an icon in `service_icons`
5. `site.yml` — role with service, layer and `containers` tags
6. `tests/e2e.yml` — subdomain in `dns_web_subdomains`
7. `tasks/validate.yml` **required** (Traefik-exposed), included from
   `tests/e2e.yml`
8. `restic_backup_services` in `homeserver-config` — iDress is stateful
9. Set `idress_backup_paths`

**SQLite and restic:** copying a live SQLite file can give an inconsistent
snapshot. Solution: a small dump script before the restic run (`sqlite3
.backup` into a dump directory), and only the dump plus the photo directory in
`backup_paths`.

**Secrets** in the vault: Gemini API key and the ntfy publisher. Pass them via
`env_file:` in the container config, not `environment:` — systemd
`Environment=` splits JSON values.

---

## 10. Open points

Deliberately left open:

- A persistent style profile ("rather classic", "no patterns") is **not** asked
  up front. It makes more sense to propose it after a few weeks from the
  collected overrides and outfit feedback and have it confirmed. Nobody can
  specify their own style reliably from memory, but everybody recognises it.

## 11. Current state

iDress runs in production on the homeserver (ROADMAP.md, M5): one container
behind Traefik and Authelia ForwardAuth, built from `Containerfile`, with
`/data` as the only volume (SQLite, photos, VAPID key) and backed up there.
A tag `X.Y.Z` makes Forgejo Actions test and build the image and push it to
the Forgejo registry; the homeserver pins that tag. Locally the app starts
with `./run-dev.sh` on port 8099.

```
app/main.py       FastAPI app: routers, lifespan, serves the PWA
app/config.py     settings from the environment (server things only)
app/db.py         SQLite access; app/migrations/ numbered SQL migrations
app/persons.py    profiles and their personal settings
app/garments.py   wardrobe API: upload, list, edit, delete, photos
app/images.py     HEIC/EXIF/resize/thumbnail, dominant colours
app/jobs.py       background extraction jobs
app/extract.py    extraction: provider `fake` (no key) or `gemini`
app/models.py     Pydantic models, the source of the Gemini schema
app/context.py    day context: Open-Meteo, mocked calendar, dress code
app/day.py        household weather and each person's dress code
app/suggest.py    stage 1 candidate filter and the heuristic composer
app/compose.py    stage 2: Gemini composes outfits
app/outfits.py    suggestions, feedback and wear tracking
app/style.py      style profile suggested from feedback
app/morning.py    daily suggestion per person at their own time
app/notify.py     notifiers: log, ntfy, webpush (app/webpush.py)
app/demo.py       demo mode with its own data set
static/           PWA without a build step, i18n de/en
scripts/          sample fetcher, extraction eval, demo export
tests/            pytest suite, no network
deploy/           env example for the homeserver
.forgejo/         CI (ruff, pytest) and the release workflow
```

What changed per release is in CHANGELOG.md; what comes next is in ROADMAP.md.

## 12. What this plan does not contain

Home-screen widget and Siri integration. Both are native-only. The Shortcuts
app can call the API and covers part of the Siri case. If the widget is really
missed later: a native app can use the same backend, but then with
`auth_mode: none` plus its own bearer token from the vault, because Authelia
ForwardAuth redirects app API calls to the login page.
