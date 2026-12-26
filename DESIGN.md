# iDress — Design

Why iDress is built the way it is. How to run and configure it is in
[README.md](README.md), what changed per release in [CHANGELOG.md](CHANGELOG.md),
and what comes next in the Forgejo issues and milestones of `hkoeck/iDress`.
When a decision changes, rewrite it here.

An installable web app (PWA) that suggests what to wear today from each
person's photographed wardrobe, the weather and the day's dress code. Gemini
reads the photos and composes the outfits.

## Decisions

| Topic | Decision | Why, and what was rejected |
|---|---|---|
| Build or adopt | **Build iDress, borrow ideas** | wardrowbe is too heavy for the homeserver (Next.js, Postgres, Redis, workers). Libre Closet is light but has no AI tagging, suggestions or dress code. wardrobe-hq and WardrobeManager are small manual catalogues. |
| Borrowing code | wardrowbe (MIT): prompts and code may be reused with attribution. Libre Closet (AGPL): ideas only | License compatibility. |
| Client | **PWA** on the home screen | Native iOS needs a Mac or xtool/rcodesign, a 10 GB Xcode SDK and weekly re-signing with a free Apple ID. The only real loss is a home-screen widget; a native app could use the same backend later, with its own bearer token, because ForwardAuth redirects API calls from apps to the login page. |
| Stack | **Python 3.15 + FastAPI**, PWA as native ES modules without a build step, `uv` | Image handling (Pillow, pillow-heif) is first-class in Python. Two users, so runtime performance is irrelevant. |
| Processes | **One container**: FastAPI serves the API and the PWA | Same origin, no CORS, one router, one image. |
| Database | **SQLite (WAL)** through stdlib `sqlite3`, numbered SQL migrations via `PRAGMA user_version` | Two users, about a hundred garments each. Postgres would be a second container doing nothing; SQLAlchemy and Alembic were dropped for the same reason. |
| Background jobs | **Job table in SQLite + in-process worker** | No Celery, no Redis. Jobs are Gemini calls of a few seconds. |
| AI | **Gemini via AI Studio**, plain REST with `httpx`, no SDK; `gemini-flash-lite-latest` for extraction and composition, overridable per task | Plain REST keeps the image small. A bigger model only when a measurement shows a concrete failure: the lite model met every target on the sample set (`docs/eval/`). |
| Auth | **Authelia ForwardAuth** in front of everything | A PWA is a browser context, so session cookies work. No token of its own and no bypass on `/api/*`. |
| Profiles | **Persons without accounts**: whoever holds the phone picks the profile, each device remembers it, every request names the person (`X-Person`) | Two people share one installation. Every garment has exactly one owner, nothing is shared. Personal settings (temperature offset, morning time, rest days, language, style) live in the profile; env holds server settings only. |
| Weather | **Open-Meteo**, feels-like temperature of 7:00 to 21:00 | Free, no key. Frost and rain of the night once put rain boots into a sunny Sunday. |
| Calendar | **Deferred**; the dress-code control covers it by hand | When it comes: CalDAV against iCloud, server-side, because browsers have no calendar API and EventKit only sees the device while the app is open. Fallback: an ICS subscription. |
| Notifications | **Web Push from the PWA** (VAPID, `pywebpush`); `ntfy` and `log` stay as alternatives | The push comes from iDress with its own icon and opens the app. Needs iOS ≥ 16.4, HTTPS and the app on the home screen. |
| Background removal | **Not now** | `rembg` needs `onnxruntime`, which has no Python 3.15 wheels; Gemini image models need billing (no free-tier quota on the key). Cut-outs come back when one of these changes; until then uniform tiles and manual cropping. |
| Embeddings | **None** | Gemini reasons over extracted attributes. Visual similarity and duplicate detection are not problems yet; no speculative column. |
| Languages | **Nothing language-dependent in the database** | Categories, patterns, seasons and colours are keys; reasons are a key plus parameters. The frontend translates (`static/i18n.js`, German and English). Exception: `subcategory` and colour names from Gemini are free text in the language active while scanning. |

## Scanning

Nobody waits for Gemini after each photo. The upload stores the file, answers
`202` and queues an extraction job. Images get their EXIF orientation applied,
the rest of the EXIF (GPS) stripped, and are resized to 1600 px plus a thumbnail.

`gemini_raw` keeps the original extraction, so the whole wardrobe can be
re-evaluated when the prompt improves, and corrections stay comparable to what
the model said. Every new garment goes through the review queue (`confirmed_at`),
because the suggestion rules rest on `warmth` and `formality`, the two fields a
model misjudges most.

A photo whose stored file is byte for byte the same as another one of the person is
not added, unless they insist: a batch chosen twice had put three pieces into the wardrobe
twice. Similar photos are not compared, because black T-shirts look alike.

**Check my wardrobe** is a second look the wearer starts by hand. The extraction judges
each photo alone, and nobody corrects a warmth: of 81 confirmed pieces not one was changed,
though a thin rain jacket at 3 kept the wool coat away on cold wet days. Here Gemini sees up
to 16 similar pieces in one question and judges their warmth against each other; it is told
the stored value, because judging blind moved whole kinds (all pumps) by one step. On the
demo wardrobe with 14 values falsified per run it found 22 of 28 and made 11 to 14 further
proposals for 83 pieces, about half of them sensible. So it only proposes, with a visible reason, and
the wearer decides. Values the wearer set are not questioned, and what they keep is not
asked again (`garment.kept`). Formality was tried and left out: a matter of taste.

## Dress code

The dress code is derived, but visible and changeable with one tap. A wrong
guess becomes a two-second correction instead of a wrong outfit with no
visible reason. Both values are stored, `derived_formality` and
`chosen_formality`, so systematic corrections show up and can become rules.

Levels are the same scale as `formality`: 1 lounge, 2 casual, 3 smart casual,
4 business, 5 formal. Sport is a separate axis, not a level, because a scale
with sport in the middle cannot be ordered.

## Suggestions

**Stage 1, rules in Python.** Hard rules belong in code:
- formality within one level of the chosen one; a coat may be two levels more
  formal, because it goes over everything (the only wool coat was missing on
  casual days)
- below 10 °C no piece tagged only for warmer seasons, except jackets and coats,
  where warmth and rain decide. A winter tag fits any cold day. On milder days the
  season is a preference: other seasons' pieces come last and Gemini sees them
  marked `off_season`
- below 10 °C and below business, a light dress needs a mid layer
- below 10 °C, or when the coldest waking hour is below 8 °C, no skirts, dresses or shorts
  without tights. Formal occasions are exempt: an evening dress goes under the coat, with
  a hint to wear tights. Tights entered as smart casual or dressier go with every level
  above lounge
- the coldest hour counts for the jacket too: on a day that is mild on average but starts
  below 10 °C, a blazer or a thin jacket is only a mid layer if there is a warmer jacket
- warmth windows per role (top, bottom, shoes, outer, accessory), shifted by
  the person's temperature offset
- outfits are layered: the base top is worn indoors, so below 24 °C it may
  also be light (warmth 1–3) whatever the weather; below 17 °C an optional
  mid layer goes over it (a layerable top warmer than the base, or a layerable
  jacket of category outer up to warmth 3: blazer, gilet, fleece), and below
  10 °C at least one look has one. A garment's role follows from the outfit
  (`assign_roles`): the warmer of two tops is the mid layer, a jacket under a
  coat is too. A jacket too light for the outer layer may only be the mid layer
- above lounge, an outer layer below 17 °C or in rain, water-resistant in rain. A rain jacket may be one warmth step lighter than the day calls for (any light one from 24 °C), and below 10 °C it needs warmth 3 and goes only over a mid layer or a base top of warmth 3 or more; a rain jacket is never the mid layer. Rain pushes out non-water-resistant outer layers only when a water-resistant one is warm enough on its own, so the wool coat stays when the only rain jacket is lighter than the day
- a blazer has category outer but is worn indoors: below 10 °C it is only a mid
  layer, up to 17 °C it can be the jacket, and on days without an outer layer it
  stays optional from smart casual up (from 24 °C only from business up)
- shoes follow the day: rubber boots only from 3 mm of rain; then, and in snow, waterproof
  shoes come first; no suede, mesh or cloth in rain or snow. From 1 cm of fresh
  snow it is a snow day, not a wet one, so the wool coat stays. From 20 °C no boots,
  unless it rains
- below 3 °C no thin top straight under the coat: a mid layer, or a top of warmth 3 or
  more (from business up a dress is worn as it is)
- one jacket is enough: under a second jacket (not a coat) goes a sweater, a fleece or a
  gilet; a blazer in the cold, in rain and from business up; a leather, denim, corduroy or
  quilted jacket only below 3 °C. A blazer never goes over a suit, which has its own jacket
- tops, bottoms and one-pieces rest for the person's rest days after being worn
- a role the rules leave empty gets the two closest pieces back as stopgaps,
  ranked last and named in the UI; in snow and frost, shoes of another season are none
  next to winter boots

**Stage 2, Gemini composes** three outfits from the candidates only, with a
headline. The answer is validated against the rules; outfits
that fail are dropped and the valid ones are shown, even if fewer than three.
Trousers, shoes, an outer layer or the warm layer in frost that the model left out are
added by the rules first, because a look was often dropped for that one piece. A second
jacket too many is taken out, and with it the headline, which may be about it.
Only Gemini composes: an error or an answer without one valid outfit is no
result, never replaced by rule-based outfits, and never overwrites a stored
set. The rule-based composer exists only as `fake`, for tests, development
and the preview instance. Taste goes to the model:
styling principles, rotation, the person's style (soft preferences, never
filters), favourites, the last decisions as few-shot examples and the motto of
the day. Sending the whole wardrobe would cost more and give worse outfits.
The model sees at most eight pieces per category: of those that suit the day
(on cold days the warm bottoms; tops split four light and four warm below
10 °C, as base and mid layers), the pieces not suggested for longest. The style
only breaks ties there; ranked first, an avoided pattern once kept the same
eight tops on screen every day.

In the cold a dress or skirt look is only asked for when the wardrobe has tights, and the
rules add them if the model forgets.

**Practical hints** (`app/tips.py`) come from fixed rules, not from Gemini, whose sentences
promised that a cardigan keeps bare legs warm in the snow. Its sentence on why a look works
is gone since 0.1.23: about half of them said nothing ("the blazer complements the
trousers"), stricter prompts made them wooden or wrong, and a stronger model took longer
than 45 seconds. What holds for the whole day is said once above the
looks (frost, when the jacket can come off, the umbrella if every look needs it); a look
has only what is about itself (tights, shoes to change into). The frost hint names the
scarf, hat and gloves the wearer has entered. The push shows the first hint of the look,
else of the day.

The day's suggestions are stored per level and shown again until "New" is tapped;
worn outfits stay pinned. Gemini writes the headline in German and
English at once, so devices in different languages show the same looks. A stored set counts only if the
active composer made it, and a set made for placeholder weather only until there
is real weather (`suggestion_log` has the weather of each composition). The morning job composes the day's set from an hour
before the person's morning time and retries every five minutes while Gemini
fails; the push from the morning time on only sends a stored set. Without one
(Gemini down all morning) there is no push, only warnings in the log. Opening
the app without a stored set composes it; if Gemini fails, the view says so
and offers a retry, and a failed "New" keeps the current set.

**Feedback.** Three buttons per look, and after "No" optional reason chips; no
follow-up questions, because they get swiped away. An objection to a piece counts 2, a
piece swapped out of a look 1, for 60 days; from 2 on the piece comes after the
others in the selection, and Gemini sees the score. "New" may only mean "show me
more", so it is counted in the quality check but lowers no piece.

**What is missing in my wardrobe?** The wardrobe page names the gaps of the season, at most three
hints, each with its reason. The stage-1 rules run over a few typical Vienna days at
the profile's two levels, so a hint always matches what the looks can use; Gemini is not
asked. A hint is about something nothing fits, warm tights when two or more skirts or
dresses suit the cold, water-resistant pieces, and the only coat or pair of shoes for the
coldest days. Laundry counts as owned, and "missing" may mean "not photographed", so the
text says so. It stays off the Today screen, because it is no help on the morning
itself, and "I don't need it" hides a hint for good.

**Pieces without a photo** (`app/basics.py`). Nobody photographs tights, a scarf, a hat or
gloves, so they are added by kind and colour, one piece per colour, with a drawing in that
colour. "I have some" at the tights hint opens the same window. They are normal garments,
and all rules treat them like any other piece. Switches in the profile were considered and
dropped: with two pairs of tights and one of them broken, a switch would turn off both.
Instead a piece is retired where it is seen, in the look or in the wardrobe, and the
window offers retired pieces again before a new one is added.

**Back closes the open window** (`static/js/overlay.js`), as in any phone app: an open
window adds one entry to the browser history.

**Quality checks.** `suggestion_set` is only what is on screen: "New" replaces it.
`suggestion_log` is append-only and keeps every composed or edited look with the
garments' attributes at that time, the conditions, the pieces the model chose from
and its rejected proposals. `scripts/eval_suggestions.py` counts known weaknesses
per week or app version. It was added after season tags had been ignored for weeks
without anyone seeing it in the code.

## Privacy

Gemini gets abstracted context: temperatures, rain, dress-code level, season.
Calendar titles never leave the house. The motto is the only free text about
the day that is sent, and the UI says so.

## Production

One container on the homeserver behind Traefik and Authelia, with `/data` as
the only volume (SQLite, photos, VAPID key). A tag `X.Y.Z` makes Forgejo Actions
test, build and push the image to the Forgejo registry; the homeserver pins the
tag. The service itself (role `idress`, image pin, backups, secrets) lives in
the homeserver repos and is changed only through a ticket there
(`/issue-create homeserver`). Two constraints for that side: secrets go in via
`env_file`, because systemd `Environment=` splits JSON values; and a backup
must take a consistent SQLite dump, never a copy of the live file.
