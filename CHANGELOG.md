# Changelog

## 0.1.26 — 2026-12-31

- The public image has a tag `latest`, always the newest release. README and setup guide use it, so their commands no longer name a version
- Removed the leftovers of a calendar connection that was never built, and texts nobody saw. The suggested dress code is the same as before

**Upgrade:** no migration and no configuration changes. `/api/context` no longer has `events` and `derived_reason_args`; the database column `day_context.derived_reason_args` stays and is no longer written. If you run the public image with a fixed version, you can switch to `ghcr.io/hkoeck/idress:latest` with `--pull=always`.

## 0.1.25 — 2026-12-31

- The Gemini key can be entered in the app: it asks for it on first opening, tests it and stores it. Change or remove it in the settings
- Without a key the app says so, and photos wait until there is one. Before, they waited forever without a message
- The demo works without a key, and shows that it is being prepared
- New setup guide, from the first start to the iPhone: `docs/setup.md`

**Upgrade:** no migration and no configuration changes. `GEMINI_API_KEY` still works and wins over a key entered in the app. `/api/health` has a new field `gemini_key`.

## 0.1.24 — 2026-12-31

- iDress is free software now, under the AGPL-3.0. The source is at <https://github.com/hkoeck/iDress>, a ready image at `ghcr.io/hkoeck/idress`
- The README explains how to run your own instance, and warns that the app has no login
- Python packages updated
- Log: a message with a line break stays on one line, so a warning no longer shows up as an error

**Upgrade:** no migration and no configuration changes.

## 0.1.23 — 2026-12-26

- The sentence under the title of a look ("The brown blazer complements the black chinos") is gone, on the Today screen and in the morning notification: it mostly said nothing new and was sometimes wrong. The title and the practical hints on tights, frost and umbrella stay

**Upgrade:** no migration and no configuration changes. `rationale` and `rationale_key` are gone from the suggestions API; the database column `suggestion.rationale` stays and is no longer written.

## 0.1.22 — 2026-12-26

- "I have some" for the tights opens a window: one or several colours, how thick they are, and a photo if you like. Tights you retired are offered again instead of being added twice
- New on the wardrobe page: "Add without photo" for tights, scarf, hat and gloves, with a drawing in their colour, and for any other piece. The button on the scan page opens the same window, and nothing is added until you confirm
- "Retire" in the menu of a piece in a look: the piece is gone from the looks at once, and new ones are put together. It can be brought back in the wardrobe
- Tights go with formal looks too. A skirt suit counts as bare legs and gets no blazer over its own jacket
- Better looks: waterproof shoes first in snow, no boots from 20 °C on unless it rains, a sweater or another warm layer under the coat below 3 °C, and no leather, denim, corduroy or quilted jacket under a second jacket unless it is below 3 °C
- What holds for the whole day is said once above the looks, not with each one. In frost it names the scarf, hat and gloves you have entered
- "Back" closes the open window and stays on the page
- A changed colour gets a matching name. After a change to a piece on the Today screen the looks are up to date without "New"
- "Outfit with this piece" shows the new look at once, also when a look was already worn today
- Messages of the server are shown in the language of the app, the profile window fits the phone, and in the Material and iOS designs the chosen answer to a look is easy to see again

**Upgrade:** no migration and no configuration changes. New API routes: `GET` and `POST /api/basics`. The looks stored for today stay until "New" is tapped.

## 0.1.21 — 2026-12-25

- No more skirts and dresses with bare legs in the cold: below 10 °C, or when the day starts below 8 °C, they come up only when there are tights. Formal evenings are the exception; there a hint says to wear tights
- "What is missing in my wardrobe?" has a new answer for the tights, "I have some". It adds them without a photo, and skirts and dresses come up in winter again, with the tights in the look
- The cold morning counts: on a day from 7 to 21 °C a blazer or a thin jacket is no longer the only jacket when there is a warmer one
- Each look says what to do about the weather: pack shoes to change into, take an umbrella, add a scarf, hat and gloves, or take the jacket off in between. The morning notification shows this too
- The sentence below it is about the style: which piece does what in the look, instead of "keeps you warm" and "perfect"
- `scripts/eval_suggestions.py` counts such stock phrases

**Upgrade:** no migration and no configuration changes. A look stored for today that has a skirt or a dress without tights in the cold is composed again when the app is opened.

## 0.1.20 — 2026-12-25

- "Check my wardrobe" on the wardrobe page, started by hand: Gemini compares similar pieces side by side and shows where the warmth seems wrong, with a reason. Change it or leave it with one tap; what you leave is not asked again, and values you set yourself are not questioned. Pieces added twice with the same photo show up too
- A photo you already have is not added a second time. The scan page says so, with "Add it anyway" for a piece you own twice

**Upgrade:** migration 020 adds a column to `garment` and runs on start. No configuration changes. The check sends the small photos of the pieces to Gemini, as the scan does, with about one question per 16 pieces.

## 0.1.19 — 2026-12-25

- New on the wardrobe page: "What is missing in my wardrobe?" names the gaps for the season, each with its reason: warm tights when skirts and dresses stay in the wardrobe without them, a second coat when only one is warm enough for frost, trousers, shoes or a jacket that no piece covers, and something water-resistant for the rain. At most three hints, closed until tapped; "I don't need it" hides one, and it can be shown again
- Pieces in the laundry count as there. The hints follow the profile's dress-code levels and temperature setting, and no data goes to Gemini for them

**Upgrade:** migration 019 adds a column to `person` and runs on start. No configuration changes.

## 0.1.18 — 2026-12-24

- The weather is that of the day, 7:00 to 21:00, in the suggestions, on the Today screen and in the morning notification. Before, the frost and the rain of the night counted too, and a sunny day after a wet night got rain boots and a rain jacket
- A blazer is no winter jacket any more: below 10 °C a coat or jacket goes over it. On warm, dry days it is allowed again, for example at a summer wedding or a client meeting; before, it was left out there from about 17 °C
- Shoes follow the ground: rubber boots only on days with real rain (3 mm or more), no suede, mesh or cloth shoes in rain or snow
- Snow is no longer treated as rain, so the wool coat stays in, and the notification says snow
- When Gemini leaves out the coat, the trousers or the shoes, the app adds a fitting piece. Before, it dropped the whole look

**Upgrade:** no migration and no configuration changes. Looks already stored for today stay until "New" is tapped.

## 0.1.17 — 2026-12-23

- A look made while the weather was not available is composed again once there is a forecast. Before, opening the app during an outage could leave a look that did not match the weather named in the morning notification. Looks edited or added during the outage are replaced too; worn ones stay (#31)

**Upgrade:** no migration and no configuration changes.

## 0.1.16 — 2026-12-23

- New photos keep their true colours: photos with a colour profile such as the iPhone's Display P3 are converted to sRGB before they are stored. Before, the profile was dropped and strong colours came out a little duller. Photos already stored stay as they are (#30)
- The morning notification no longer names made-up weather. Without a forecast the look waits for one until the morning time; if there is still none, the notification says that the weather is not available (#31)
- Uploading a photo no longer holds up other requests while the picture is processed
- An invalid date in a request gets a clear error (422) instead of a server error

**Upgrade:** no migration and no configuration changes.

## 0.1.15 — 2026-12-22

- After "No" on a look, optional chips say what is wrong: too cold, too warm, colours or patterns, occasion, style, or one particular piece. The free-text field stays
- The reasons go to Gemini with the latest decisions, and into the style profile proposal. A piece you object to comes up less often for 60 days; a piece you swap out of a look counts a little too
- After every third look marked too cold (or too warm) within 30 days, a short note points to the temperature setting in the profile
- `scripts/eval_suggestions.py` also counts reasons, disliked and swapped-out pieces, and how often "New" was tapped

**Upgrade:** migration 018 adds two columns to `suggestion` and runs on start. No configuration changes. Swaps count from this version on.

## 0.1.14 — 2026-12-22

- No more summer pieces in winter: below 10 °C, garments tagged only for warmer seasons are left out (jackets and coats excepted). On milder days they come last. Before, the season tags had no effect on Gemini's suggestions
- One set of looks per day and dress code, whatever language a device uses. Before, a German and an English device showed the same person different looks. Titles and reasons are now written in both languages
- The wool coat is suggested on casual days too: a coat may be two levels more formal than the day. On dry days a light rain jacket comes after the other jackets
- Below 10 °C a dress or skirt look is only asked for when the wardrobe has tights, and below business a light dress gets a warm layer
- Every composed or edited look is kept in a log, and `scripts/eval_suggestions.py` counts known weaknesses per week or version

**Upgrade:** migration 017 runs on start. It adds `suggestion_log`, takes over all stored sets and merges the sets per language. Going back to 0.1.13 needs a database backup from before the upgrade. No configuration changes. Looks already stored for today stay until "New" is tapped.

## 0.1.13 — 2026-12-20

- Layered looks show correctly on iPhone. A look with a mid layer needs more rows in its picture collage; Safari then made the collage wider instead of taller, so its pieces covered the next look and its text. The collage now grows taller with the number of rows
- Log lines start with their level (`INFO:`, `WARNING:`, …) like uvicorn's, so the server's log pipeline no longer files ordinary events such as a dropped outfit proposal as errors (#29)

**Upgrade:** no migration and no configuration changes.

## 0.1.12 — 2026-12-11

- No more windbreaker on cold, rainy days: below 10 °C a jacket that is lighter than the day calls for needs at least medium warmth and a warm layer under it, a sweater, cardigan or mid layer (#25)
- In rain, a warm coat that is not water-resistant stays in the suggestions when no rain jacket is warm enough on its own; before, rain pushed it out and only light rain jackets were left (#25)
- A look can layer a sweater and a light jacket under the rain jacket, for example t-shirt, sweater, corduroy jacket and rain jacket (#25)

**Upgrade:** no migration and no configuration changes. Looks already stored for today stay until "New" is tapped.

## 0.1.11 — 2026-12-11

- Cold days get layered looks: a light top that suits the indoor temperature, a cardigan, sweater, blazer, gilet or fleece over it, and the coat or jacket outside. Before, every look had exactly one top that followed the outdoor temperature, so light tops hardly appeared in winter. Below 10 °C at least one look has a mid layer (#25)
- Shirt, blazer and coat together are possible now; before, blazer and coat took the same place in an outfit (#25)
- A mid layer can be added to a look, swapped and removed like the other pieces (#25)

**Upgrade:** no migration and no configuration changes. Looks already stored for today stay until "New" is tapped. A mid layer needs the garment's "layerable" attribute: a cardigan or blazer that is not marked layerable is never suggested as one.

## 0.1.10 — 2026-12-11

- Suggestions come only from Gemini. When it was overloaded or unreachable, the app used to show plain rule-based outfits as the day's looks, and a short answer was topped up with them. Now Gemini's valid outfits are shown as they are, even fewer than three (#26)
- The morning look is prepared from an hour before the notification time and retried every five minutes while Gemini fails, so the notification carries an AI look. If Gemini fails all morning, no notification is sent (#26)
- When Gemini cannot be reached and there are no looks for the day yet, the today view says so and offers a retry. A failed "New" or "outfit with this piece" keeps the current looks and shows a message. The source line and the "motto not applied" note are gone (#26)

**Upgrade:** no migration. `IDRESS_COMPOSER` accepts `gemini` or `fake` (the former rule-based engine, for tests, development and the preview); `heuristic` is refused, and the default is now `fake`, so production must set `gemini`. Sets stored by the old fallback are composed again on first open.

## 0.1.9 — 2026-12-08

- After an update, the installed app loads the new version. Before, phones kept running the old app files from the browser cache, so frontend changes did not arrive and the 0.1.8 overview never appeared (#28)
- The settings show the app version, so it is visible on phones too, not only in the desktop sidebar (#27)
- A fresh device no longer shows the "what's new" overview on its first start when a profile is picked automatically (#24)

**Upgrade:** no migration and no configuration changes. Static files now send `Cache-Control: no-cache`. A device that still holds files from an earlier release runs the old frontend once more on the first start after the update and the new one from the next start. The image is built on `python:3.15.2-slim`.

## 0.1.8 — 2026-12-08

- Suggestions vary more. The AI is offered the pieces that suit the day and have not been suggested for the longest time. On cold days that means the warm pieces take turns (#22)
- The style profile is a preference, not a filter. Before, a "rather not" pattern that covered most of the wardrobe kept the same eight tops in the selection every day (#22)
- When Gemini is briefly overloaded (503) or rate-limited (429), the app asks once more before falling back to plain suggestions (#23)
- After an update, the app shows once per device what is new, in its language. A fresh install shows nothing (#24)

**Upgrade:** no migration and no configuration changes. The app shell changes, so installed apps update their cached files on the next start.

## 0.1.7 — 2026-11-28

- **Outfit with this piece:** open a garment and let the app build today's look around it
- One of the day's looks uses a dress or skirt when one suits the weather and dress code
- The AI is offered the pieces that have not been suggested for the longest time. Your style profile still applies, so a strict "rather not" list limits the variety
- Wardrobe: filters for legwear, colour and "not worn lately" (30 days), and a "never worn" badge
- Morning notification: a "Worn it" button records the outfit. Android and desktop only, iOS does not show notification buttons

**Upgrade:** no migration and no configuration changes. The app shell changes, so installed apps update their cached files on the next start.

## 0.1.6 — 2026-11-28

- Suggestions vary more: pieces proposed in the last three days are used less, and asking for new suggestions avoids what is on screen
- When only one coat, jacket or pair of shoes fits the weather, slightly lighter ones join, so the same piece is not in every outfit. On cold days this can mean a thinner jacket

**Upgrade:** no migration and no configuration changes. Suggestions already stored for a day stay until you ask for new ones.

## 0.1.5 — 2026-11-28

- New wardrobe categories **dress**, **skirt**, **coat** and **bag**, each with its own filter. "Dress/one-piece" is now "One-piece/suit"
- Outfits leaving the house include one bag if a suitable one exists. It no longer uses up an accessory slot
- Existing garments move to the new categories by their type name; anything not recognised can be changed in the app

**Upgrade:** database migrations 015 and 016 run on start and change garment categories. Back up the data first: an older version cannot handle the new categories, so a downgrade needs that backup. No configuration changes. The app shell changes, so installed apps update their cached files on the next start.

## 0.1.4 — 2026-11-21

- **Motto of the day:** set a free-text motto such as "all in blue" on the Today
  screen. The AI suggestions follow it as far as your wardrobe allows, within
  the weather and the dress code
- Today and Tomorrow switch: a motto set in the evening reaches the next
  morning's notification. Tomorrow's looks can be edited and rated, but not yet
  marked as worn
- Each person has their own motto. The text is sent to Gemini with the
  suggestion request
- If the looks were made without AI, the app says that the motto was not applied

**Upgrade:** database migration 014 runs on start. No configuration changes. The
app shell changes, so installed apps update their cached files on the next
start.

## 0.1.3 — 2026-11-21

- New style **Material**: Android look with tonal surfaces and six accent
  colours, blue by default
- New style **iOS**: floating glass tab bar, system font and iOS control sizes;
  respects Reduce Transparency and Increase Contrast
- Both new styles have a light and a dark variant that follow the system
- Outfit collages fill their whole area
- The style and language switches mark the active option exactly
- Tidier demo banner and scan buttons on narrow phones, larger remove button
  on chips

**Upgrade:** no migration and no configuration changes. The app shell changes,
so installed apps update their cached files on the next start.

## 0.1.2 — 2026-11-21

- Scan: "Choose photos" picks several existing photos from the phone's library.
  "Take a photo" still opens the camera (#12)

**Upgrade:** no migration and no configuration changes.

## 0.1.1 — 2026-11-21

- Morning push is tracked per device: retries reach only missing devices, a
  device added later still gets the day, one person's failure blocks nobody,
  and the grace window crosses midnight (#6, #7)
- A morning time saved after its slot takes effect next time (#9)
- Push has a timeout and high urgency, a new notification still alerts, and a
  tap always lands on Today (#10)
- An expired Authelia session leads to the login instead of failing API calls (#5)
- First VAPID key and push activation are race-free (#1)
- Push is disabled in demo mode (#8)
- `HEAD /` works, the push hint names the right field, and the container stops
  within podman's timeout (#3, #4, #2)

**Upgrade:** database migration 013 runs on start (per-device push tracking).
No configuration changes. In demo mode the push controls are gone.

## 0.1.0 — 2026-11-21

First release for the homeserver (infra#470). Same feature set as
0.1.0-beta.2; the betas below describe it. Tags follow `X.Y.Z` from here on.

- One container (python:3.15-slim, uid 1000, port 8099), all state in `/data`
- Wardrobe capture with Gemini, review queue, everything editable
- Day screen with weather (feels-like) and an overridable dress code per person
- Three looks a day composed by Gemini under hard rules, with stopgaps,
  feedback, wear tracking and rest days
- Profiles for several people, own style and favourites
- Morning notification per person via Web Push
- Demo mode as a separate, ready-made world
- Two visual styles, German and English


## 0.1.0-beta.2 — 2026-11-21

- Demo mode instead of loading example garments into a real profile: a
  switch in the profile menu (or the button in an empty wardrobe) opens a
  separate, ready-made demo world with its own database and photos — Max and
  Lena with 49 analysed garments each, a style profile and a few worn days.
  A banner shows the mode; "Reset" restores the demo, "Exit" returns to the
  real data, which stays untouched throughout
- Uploads in demo mode are analysed like real ones and stay in the demo

## 0.1.0-beta.1 — 2026-11-21

First beta, for running in a container behind a reverse proxy.

- Wardrobe capture: photo upload (HEIC, EXIF rotation), attribute extraction
  with Gemini in the background, review queue, every attribute editable,
  rotate, crop and replace photos, garments without a photo
- Day screen: weather (feels-like), dress code derived from each person's
  usual workday/weekend level and overridable with one tap
- Suggestions: hard rules for weather, dress code and rest days, stopgaps
  instead of empty roles, three looks composed by Gemini with headline and
  rationale, heuristic fallback; swap or add pieces; worn/like/no feedback
- Profiles for several people without accounts; own style (styles, colours,
  patterns, own rules, favourites), with a proposal from feedback
- Morning notification per person via Web Push (or ntfy)
- Demo wardrobes (men's and women's, 49 pieces each) for empty profiles
  (replaced by demo mode in beta.2)
- Two visual styles, Atelier and Studio, light and dark; German and English

Known limits: no calendar connection yet; Web Push and installing the PWA
need HTTPS; no background removal for photos.
