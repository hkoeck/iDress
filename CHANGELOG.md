# Changelog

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
- Two visual styles, Atelier and Studio, light and dark; German and English

Known limits: no calendar connection yet; Web Push and installing the PWA
need HTTPS; no background removal for photos.
