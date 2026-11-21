# Changelog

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
