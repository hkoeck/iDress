# iDress

Outfit suggestions from the weather, the day's dress code and your own
photographed wardrobe. A PWA for the iPhone, a FastAPI backend, Gemini for
reading the photos and composing outfits.

> [!WARNING]
> **iDress has no login.** Whoever reaches the app sees and changes all profiles
> and photos. Never put it on the internet or a shared network without a login in
> front, for example a reverse proxy with Authelia, or a VPN.

- **[Setup guide](docs/setup.md)**: from the Gemini key to the app on your iPhone.
- **[DESIGN.md](DESIGN.md)**: the decisions and the reasons behind them.
- **[CHANGELOG.md](CHANGELOG.md)**: what changed per release.
- **[docs/operations.md](docs/operations.md)**: how the author builds, releases
  and runs it. Not needed for your own instance.

## Run it

Step by step, with HTTPS and a login: [docs/setup.md](docs/setup.md). In short,
with podman (or docker, with the same options):

```bash
curl -fL -o idress.env https://raw.githubusercontent.com/hkoeck/iDress/main/deploy/idress.env.example
# edit idress.env: IDRESS_PERSONS, the location and the URL
podman run -d --name idress -p 127.0.0.1:8099:8099 -v idress-data:/data \
  --env-file idress.env --pull=always ghcr.io/hkoeck/idress:latest
```

Then open `http://localhost:8099`. The app asks for a Gemini API key from
[Google AI Studio](https://aistudio.google.com/apikey); the demo works without
one. Gemini gets the photos of your clothes and an outline of the day (see
"Privacy" in [DESIGN.md](DESIGN.md)). `latest` is the newest release; to choose
when to update, use a version from the [changelog](CHANGELOG.md) instead.

One container serves API and PWA on port 8099; all state (SQLite, photos,
VAPID key, Gemini key) lives in the `/data` volume. It runs as an unprivileged user, sets
`TZ=Europe/Vienna` (change it with `-e TZ=…`) and has a health check on
`/api/health`. The command above listens on this machine only; for other devices,
put a reverse proxy with a login in front (the app trusts its forwarded headers).
Web Push and installing the PWA on an iPhone need HTTPS. Demo mode opens a
separate, ready-made demo world in `/data/demo`; the real data is never touched,
and the demo can be reset.

## Settings

Personal settings (temperature offset, morning time, rest days, language) belong
to each profile and are edited in the app.

| Variable | Default | Meaning |
|---|---|---|
| `IDRESS_DATA_DIR` | `./data` | SQLite file and photos |
| `IDRESS_PERSONS` | – | profiles created at startup, e.g. `Paul,Anna` |
| `IDRESS_EXTRACTOR` | `fake` | `fake` or `gemini` |
| `GEMINI_API_KEY` | – | AI Studio key; wins over a key entered in the app |
| `GEMINI_MODEL` | `gemini-flash-lite-latest` | model for extraction |
| `IDRESS_COMPOSER` | `fake` | `gemini` for outfit composition; `fake` (rule-based) for tests, development and preview |
| `GEMINI_COMPOSE_MODEL` | `GEMINI_MODEL` | model for composition |
| `IDRESS_LAT` / `IDRESS_LON` | Vienna | weather location |
| `IDRESS_NOTIFIER` | `log` | `webpush`, `ntfy` or `log` |
| `IDRESS_VAPID_SUBJECT` | `IDRESS_PUBLIC_URL` | contact claim for Web Push (`mailto:` or https URL) |
| `NTFY_URL` / `NTFY_TOPIC` / `NTFY_USER` / `NTFY_PASSWORD` | – | only for `IDRESS_NOTIFIER=ntfy` |
| `IDRESS_PUBLIC_URL` | – | base URL the notification opens |

## Development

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

To build the image from the source:

```bash
podman build --format docker -t idress:dev .
```

### Test

```bash
uv run pytest
uv run ruff check
```

Quality of the suggestions over time, from the append-only log (read-only, also
against production; `--list` prints the looks concerned, `--by version` compares
releases):

```bash
uv run python scripts/eval_suggestions.py --db data/idress.db --person Anna
podman exec -i idress python - --since 2026-12-01 < scripts/eval_suggestions.py
```

Sample photos for manual testing (openly licensed, from Wikimedia Commons and
Openverse), and a demo wardrobe for Paul and Anna built from them through
the normal upload and extraction (start the server on an empty data dir first):

```bash
uv run python -I scripts/fetch_samples.py    # → samples/ (98 photos)
uv run python -I scripts/seed_demo.py        # 49 garments per person
```

### Try it in the browser

1. Open `http://localhost:8099`
2. **Scan** → drop images in, pick them in the file dialog or use the webcam.
   Multiple selection works; the analysis catches up in the background.
3. **Wardrobe** → tapping a tile opens the correction sheet
4. **Today** → weather, dress-code control, suggestions

Narrowing the window below 900px switches to the phone layout with a tab bar,
wider to the sidebar. Language under *Settings* on the Today screen; dark mode
follows the system theme. Deep links: `#today`, `#wardrobe`, `#scan`.

### Layout

```
app/main.py        app, lifespan, routers, PWA shell (service worker version = hash of files)
app/config.py      settings from the environment
app/db.py          SQLite access and numbered migrations (app/migrations/)
app/models.py      Pydantic models: garment attributes, patches, style profile
app/persons.py     profiles; every request names the person (X-Person)
app/garments.py    wardrobe API: upload, edit, photos, history
app/jobs.py        background extraction worker
app/gemini_key.py  the Gemini key: from the environment or entered in the app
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
                   wardrobe, check, sheet, scan, settings, setup
static/i18n.js     German and English texts
static/app.css     two styles (Atelier, Studio) as design tokens
scripts/           sample photos, expected attributes, extraction and suggestion eval
tests/             pytest suite
data/              SQLite file, photos, VAPID key (gitignored)
```

Delete `data/` to reset; it is recreated on the next start.

## Licence

iDress is licensed under the [GNU Affero General Public License v3.0](LICENSE):
free to use, but whoever offers a changed version as a service must publish its
source code.

Not covered by it are:

- the demo photos in `demo/photos/`. Each keeps its own licence (CC0, public
  domain, CC BY or CC BY-SA); author, licence and source are in
  [`demo/SOURCES.json`](demo/SOURCES.json).
- the fonts in `static/fonts/`, under the
  [SIL Open Font License 1.1](static/fonts/README.md).
