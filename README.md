# iDress

Outfit suggestions from the weather, the day's dress code and your own
photographed wardrobe. A PWA for the iPhone, a FastAPI backend, Gemini for
reading the photos and composing outfits.

- **[DESIGN.md](DESIGN.md)** — the decisions and the reasons behind them.
- **[CHANGELOG.md](CHANGELOG.md)** — what changed per release.
- What comes next: the issues and milestones of `hkoeck/iDress` in Forgejo.

## Run it

Needs [uv](https://docs.astral.sh/uv/).

```bash
uv sync
./run-dev.sh            # http://localhost:8099
```

Without further configuration, attribute extraction runs in `fake` mode:
plausible values without an API key, with colours taken from the real pixels.
For the real path, put the key into `.env.local` (gitignored, sourced by
`run-dev.sh`):

```bash
GEMINI_API_KEY=...
IDRESS_EXTRACTOR=gemini
IDRESS_COMPOSER=gemini
```

Personal settings (temperature offset, morning time, rest days, language) belong
to each profile and are edited in the app.

| Variable | Default | Meaning |
|---|---|---|
| `IDRESS_DATA_DIR` | `./data` | SQLite file and photos |
| `IDRESS_PERSONS` | – | profiles created at startup, e.g. `Herwig,Kerstin` |
| `IDRESS_EXTRACTOR` | `fake` | `fake` or `gemini` |
| `GEMINI_API_KEY` | – | AI Studio key |
| `GEMINI_MODEL` | `gemini-flash-lite-latest` | model for extraction |
| `IDRESS_COMPOSER` | `fake` | `gemini` for outfit composition; `fake` (rule-based) for tests, development and preview |
| `GEMINI_COMPOSE_MODEL` | `GEMINI_MODEL` | model for composition |
| `IDRESS_LAT` / `IDRESS_LON` | Vienna | weather location |
| `IDRESS_NOTIFIER` | `log` | `webpush`, `ntfy` or `log` |
| `IDRESS_VAPID_SUBJECT` | `IDRESS_PUBLIC_URL` | contact claim for Web Push (`mailto:` or https URL) |
| `NTFY_URL` / `NTFY_TOPIC` / `NTFY_USER` / `NTFY_PASSWORD` | – | only for `IDRESS_NOTIFIER=ntfy` |
| `IDRESS_PUBLIC_URL` | – | base URL the notification opens |

## Container

```bash
podman build --format docker -t idress:dev .
cp deploy/idress.env.example idress.env   # fill in the key and URLs
podman run -d --name idress -p 8099:8099 -v idress-data:/data \
  --env-file idress.env idress:dev
```

One container serves API and PWA on port 8099; all state (SQLite, photos,
VAPID key) lives in the `/data` volume. It runs as an unprivileged user, sets
`TZ=Europe/Vienna` and has a health check on `/api/health`. Behind a reverse
proxy it trusts the forwarded headers. Web Push and installing the PWA on an
iPhone need HTTPS. Demo mode (profile menu, or the button in an empty
wardrobe) opens a separate, ready-made demo world in `/data/demo`; the real
data is never touched, and the demo can be reset.

## Releases

CI and releases run on Forgejo Actions (runner: infra#471):

- every push to `main` or `renovate/**`: `ruff` and `pytest` (`.forgejo/workflows/ci.yml`)
- a tag `X.Y.Z`: tests, image build, push to
  `forgejo.home.int.hkoeck.com/hkoeck/idress:X.Y.Z` (`.forgejo/workflows/release.yml`)
- a push to `preview`: tests, image build, push to `…/idress:preview` (see below)

To release: set `version` in `pyproject.toml` (and `uv lock`), add a `CHANGELOG.md` entry
and the in-app notes `whatsnew.X.Y.Z` in `static/i18n.js` (German and English; a test
checks them), commit,
then `git tag -a X.Y.Z -m "…" && git push origin X.Y.Z`. The workflow refuses a tag
that does not match the version in `pyproject.toml`. An existing tag can be
rebuilt by starting the release workflow by hand with that tag.

### Dependency updates

Every Monday, or when started by hand, Renovate (`.forgejo/workflows/renovate.yml`, rules in
`renovate.json`) opens or refreshes up to two pull requests: one with the packages named in
`pyproject.toml`, the Python image and uv, including changelogs, and one that refreshes
`uv.lock` for the packages those pull in. Renovate cannot combine the two. The tests run on
each branch and show on the pull request. Nothing is merged automatically, and a merged
update ships with the next normal release.

- Only releases that are at least 7 days old are taken (`minimumReleaseAge`, and
  `exclude-newer` in `pyproject.toml` for everything `uv lock` resolves).
- A new package in `pyproject.toml` needs a lower bound (`>=`), or Renovate skips it.
- The versions in `uses:` lines and of the Renovate image itself are changed by hand.

Two Actions secrets of this repo: `RENOVATE_TOKEN`, the token `server-renovate-idress` of the
Forgejo user `renovate`, who is a collaborator with write access here (scopes `write:repository`, `write:issue`, `read:user`,
`read:organization`), and `RENOVATE_GITHUB_COM_TOKEN`, a copy of the server's GitHub token
`server-renovate`, which has no permissions, for the changelogs. Where to renew them:
homeserver-infra, `docs/secrets-reference.md`.

### Preview

Web Push and the installed iPhone PWA need HTTPS, so they cannot be tested with
`run-dev.sh`. A push to the branch `preview` runs the tests, builds the image and
pushes it as `forgejo.home.int.hkoeck.com/hkoeck/idress:preview`
(`.forgejo/workflows/preview.yml`); a failing test publishes nothing. The
homeserver's preview instance (infra#482) picks up a new `:preview` within
about two minutes at `https://idress-preview.home.int.hkoeck.com`, with its own
data and `fake` for extraction and composition (never the production Gemini key).
Its profile menu offers "Produktionsdaten neu laden", which replaces the preview
data with a fresh copy of production (only with `IDRESS_SEED_REQUEST=1`, which
production never sets).

```bash
git push origin HEAD:preview            # current commit
git push --force origin <commit>:preview  # any commit, e.g. back to main
```

`preview` is a deploy branch without history of its own; releases still come
only from `X.Y.Z` tags.

## Test

```bash
uv run pytest
uv run ruff check
```

Quality of the suggestions over time, from the append-only log (read-only, also
against production; `--list` prints the looks concerned, `--by version` compares
releases):

```bash
uv run python scripts/eval_suggestions.py --db data/idress.db --person Kerstin
podman exec -i idress python - --since 2026-12-01 < scripts/eval_suggestions.py
```

Sample photos for manual testing (openly licensed, from Wikimedia Commons and
Openverse), and a demo wardrobe for Herwig and Kerstin built from them through
the normal upload and extraction (start the server on an empty data dir first):

```bash
uv run python -I scripts/fetch_samples.py    # → samples/ (98 photos)
uv run python -I scripts/seed_demo.py        # 49 garments per person
```

## Try it in the browser

1. Open `http://localhost:8099`
2. **Scan** → drop images in, pick them in the file dialog or use the webcam.
   Multiple selection works; the analysis catches up in the background.
3. **Wardrobe** → tapping a tile opens the correction sheet
4. **Today** → weather, dress-code control, suggestions

Narrowing the window below 900px switches to the phone layout with a tab bar,
wider to the sidebar. Language under *Settings* on the Today screen; dark mode
follows the system theme. Deep links: `#today`, `#wardrobe`, `#scan`.

## Layout

```
app/main.py        app, lifespan, routers, PWA shell (service worker version = hash of files)
app/config.py      settings from the environment
app/db.py          SQLite access and numbered migrations (app/migrations/)
app/models.py      Pydantic models: garment attributes, patches, style profile
app/persons.py     profiles; every request names the person (X-Person)
app/garments.py    wardrobe API: upload, edit, photos, history
app/jobs.py        background extraction worker
app/extract.py     attribute extraction: provider fake | gemini
app/images.py      HEIC/EXIF/resize/thumbnail, rotate/crop, colour keys
app/day.py         household weather and each person's dress code
app/context.py     Open-Meteo and the dress-code rules
app/suggest.py     stage 1 (candidate rules) and the rule-based composer behind `fake`
app/compose.py     stage 2: Gemini composes, checked against the rules
app/outfits.py     suggestions, stored day sets, feedback, outfit edits
app/gaps.py        what the wardrobe lacks for the season
app/check.py       second look: duplicates and doubtful warmth, started by hand
app/style.py       style profile proposal from feedback
app/morning.py     daily set prepared ahead, then the notification per person
app/notify.py      notifiers: log, ntfy; app/webpush.py: Web Push
static/js/         PWA as native ES modules (no build step):
                   app (entry), core (state, api, helpers), nav, today,
                   wardrobe, check, sheet, scan, settings
static/i18n.js     German and English texts
static/app.css     two styles (Atelier, Studio) as design tokens
scripts/           sample photos, expected attributes, extraction and suggestion eval
tests/             pytest suite
data/              SQLite file, photos, VAPID key (gitignored)
```

Delete `data/` to reset; it is recreated on the next start.
