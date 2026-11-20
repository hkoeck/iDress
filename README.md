# iDress

Outfit suggestions from the weather, the day's dress code and your own
photographed wardrobe. A PWA for the iPhone, a FastAPI backend, Gemini for
reading the photos and composing outfits.

- **[ROADMAP.md](ROADMAP.md)** — the working plan: decisions, open questions,
  numbered steps with acceptance checks.
- **[IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)** — the design and the
  reasons behind it.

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

| Variable | Default | Meaning |
|---|---|---|
| `IDRESS_DATA_DIR` | `./data` | SQLite file and photos |
| `IDRESS_EXTRACTOR` | `fake` | `fake` or `gemini` |
| `GEMINI_API_KEY` | – | AI Studio key |
| `GEMINI_MODEL` | `gemini-flash-lite-latest` | model for extraction |
| `IDRESS_COMPOSER` | `heuristic` | `heuristic` or `gemini` for outfit composition |
| `GEMINI_COMPOSE_MODEL` | `GEMINI_MODEL` | model for composition |
| `IDRESS_LAT` / `IDRESS_LON` | Vienna | weather location |
| `IDRESS_MORNING_AT` | – | local time `HH:MM` of the morning suggestion; unset = off |
| `IDRESS_NOTIFIER` | `log` | `webpush`, `ntfy` or `log` |
| `IDRESS_VAPID_SUBJECT` | `IDRESS_PUBLIC_URL` | contact claim for Web Push (`mailto:` or https URL) |
| `NTFY_URL` / `NTFY_TOPIC` / `NTFY_USER` / `NTFY_PASSWORD` | – | only for `IDRESS_NOTIFIER=ntfy` |
| `IDRESS_PUBLIC_URL` | – | base URL the notification opens |
| `IDRESS_REST_DAYS` | `2` | days a worn top, bottom or one-piece is left out |
| `IDRESS_TEMP_OFFSET` | `0` | > 0 if you get cold easily: the day counts as that many °C colder |

## Test

```bash
uv run pytest
uv run ruff check
```

Sample photos for manual testing (openly licensed, from Wikimedia Commons):

```bash
uv run python -I scripts/fetch_samples.py    # → samples/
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
app/config.py    settings from the environment
app/main.py      FastAPI: wardrobe API, day context, suggestions, job worker
app/db.py        SQLite schema and access
app/images.py    HEIC/EXIF/resize/thumbnail, dominant colours
app/extract.py   attribute extraction: provider fake | gemini
app/context.py   Open-Meteo, mocked calendar, dress-code rules
static/          PWA: index.html, app.css, app.js, i18n.js, sw.js
scripts/         helper scripts
tests/           pytest suite
data/            SQLite file and photos (gitignored)
```

Delete `data/` to reset; it is recreated on the next start.
