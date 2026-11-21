/* iDress — translations.
   Everything language-dependent lives here. The database stores keys only
   (category, pattern, season_tags, colour names, reasons), so switching the
   language touches no data.

   Free text from Gemini (subcategory, colour names from real calls) comes in
   the language that was active while scanning; `t()` falls back to the raw
   value for unknown keys. */

const STRINGS = {
  de: {
    "tab.today": "Heute",
    "tab.wardrobe": "Garderobe",
    "tab.scan": "Scannen",

    "today.dresscode": "Dresscode",
    "today.suggestions": "Vorschläge",
    "today.context_error": "Kontext nicht ladbar: {error}",
    "today.weather_meta": "{label} · {rain}% Regen · Wind {wind} km/h",
    "today.weather_source": "{season} · Quelle: {source}",

    "dresscode.suggested": "Vorgeschlagen anhand: {reason}",
    "dresscode.overridden": "Von dir geändert — vorgeschlagen war <strong>{level}</strong> ({reason}).",
    "dresscode.reset": "Zurücksetzen",

    "formality.1": "Lounge",
    "formality.2": "Casual",
    "formality.3": "Smart Casual",
    "formality.4": "Business",
    "formality.5": "Festlich",

    "formality.short.1": "Lounge",
    "formality.short.2": "Casual",
    "formality.short.3": "Smart",
    "formality.short.4": "Business",
    "formality.short.5": "Festlich",

    "reason.weekend": "Wochenende, keine beruflichen Termine",
    "reason.no_events": "keine Termine im Kalender",
    "reason.work_calendar": "Kalender „{calendar}“, Termin um {time}",
    "reason.external": "Termin mit externen Teilnehmern um {time}",
    "reason.keyword": "Stichwort im Termin um {time}",

    "outfit.heuristic_rationale": "Automatisch nach Wetter und Dresscode zusammengestellt.",
    "outfit.empty_wardrobe": "Noch keine Kleidung erfasst — scanne zuerst ein paar Teile.",
    "outfit.refresh": "Neu",
    "outfit.worn_rationale": "Heute getragen.",
    "decision.worn": "Trage ich",
    "decision.accepted": "Gefällt",
    "decision.rejected": "Nein",
    "decision.why": "Warum nicht? (optional, hilft beim nächsten Mal)",
    "toast.worn": "Eingetragen",
    "toast.noted": "Gemerkt",
    "outfit.source.gemini": "Zusammengestellt von Gemini.",
    "outfit.source.mixed": "Teils von Gemini, teils automatisch.",
    "outfit.source.heuristic": "Automatisch zusammengestellt.",
    "outfit.no_match": "Keine passende Kombination aus {count} Kandidaten. Für diese Stufe fehlen Teile.",
    "outfit.candidates": "{count} von {total} Teilen passen zu Wetter und Stufe.",

    "wardrobe.search": "Suchen",
    "wardrobe.empty_title": "Garderobe ist leer",
    "wardrobe.empty_text": "Fotografiere ein paar Kleidungsstücke, dann erscheinen sie hier.",
    "wardrobe.empty_cta": "Scannen öffnen",

    "filter.all": "Alle",
    "filter.unreviewed": "Zu prüfen",
    "filter.top": "Oberteile",
    "filter.bottom": "Hosen",
    "filter.outer": "Jacken",
    "filter.shoes": "Schuhe",
    "filter.onepiece": "Kleider",
    "filter.accessory": "Accessoires",
    "filter.laundry": "Wäsche",

    "tile.pending": "wird ausgewertet…",
    "tile.failed": "Auswertung fehlgeschlagen",

    "scan.title": "Foto aufnehmen",
    "scan.hint": "Mehrere Teile hintereinander — die Auswertung läuft im Hintergrund nach.",
    "scan.webcam": "Webcam verwenden",
    "scan.cancel": "Abbrechen",
    "scan.recent": "Zuletzt erfasst",
    "scan.camera_error": "Kamera nicht verfügbar: {name}",

    "queue.uploading": "wird übertragen…",
    "queue.extracting": "wird ausgewertet…",
    "queue.done": "fertig",
    "queue.error": "Fehler",
    "queue.capture": "Aufnahme",

    "detail.kind": "Art",
    "detail.category": "Kategorie",
    "detail.name": "Bezeichnung",
    "detail.pattern": "Muster",
    "detail.material": "Material",
    "detail.colors": "Farben",
    "detail.classification": "Einordnung",
    "detail.warmth": "Wärme",
    "detail.warmth_hint": "1 Hitze – 5 Frost",
    "detail.formality": "Formalität",
    "detail.formality_hint": "1 Lounge – 5 Festlich",
    "detail.water_resistant": "Wasserabweisend",
    "detail.layerable": "Kombinierbar als Schicht",
    "detail.seasons": "Jahreszeiten",
    "detail.seasons_all": "alle",
    "detail.state": "Zustand",
    "detail.laundry": "In der Wäsche",
    "detail.worn": "Getragen",
    "detail.worn_times": "{count}×",
    "detail.note": "Notiz",
    "detail.note_placeholder": "optional",
    "detail.review": "Prüfung",
    "detail.confirm": "Attribute bestätigen",
    "detail.confirm_hint": "Korrigiere zuerst, was nicht passt — die Korrekturen verbessern später die automatische Erkennung.",
    "detail.technical": "Technisch",
    "detail.reprocess": "Neu auswerten",
    "detail.provider": "Provider: {provider} · erfasst {date}",
    "detail.pending": "Attribute werden noch ausgewertet…",
    "detail.failed": "Die Auswertung ist fehlgeschlagen.",
    "detail.unknown": "Unbekannt",
    "detail.add_color": "Farbe",
    "detail.add_material": "Material",
    "detail.one_color": "Mindestens eine Farbe bleibt",
    "detail.status": "Status",
    "status.active": "Im Schrank",
    "status.laundry": "In der Wäsche",
    "status.retired": "Ausgemustert",
    "detail.owner": "Gehört",
    "detail.never_worn": "Noch nie getragen",
    "detail.undo_worn": "Rückgängig",
    "detail.manual": "von Hand angelegt",
    "detail.delete_confirm": "Dieses Teil wirklich löschen?",
    "photo.rotate": "Drehen",
    "photo.crop": "Zuschneiden",
    "photo.replace": "Neues Foto",
    "photo.add": "Foto hinzufügen",
    "photo.crop_hint": "Ziehe einen Rahmen über das Foto.",
    "photo.crop_apply": "Zuschneiden",
    "toast.moved": "Zu {name} verschoben",
    "toast.undone": "Rückgängig gemacht",
    "toast.photo_replaced": "Foto ersetzt",
    "scan.manual": "Ohne Foto anlegen",
    "manual.name": "Neues Teil",
    "outfit.add_piece": "Teil hinzufügen",
    "outfit.details": "Details",
    "outfit.swap": "Austauschen",
    "outfit.remove": "Aus dem Outfit nehmen",
    "outfit.no_alternatives": "Keine passende Alternative für heute.",
    "outfit.edited_rationale": "Von dir angepasst.",
    "profile.settings": "Einstellungen für {name}",
    "profile.name": "Name",
    "profile.color": "Farbe",
    "profile.temp": "Temperaturempfinden",
    "profile.temp.-3": "mir ist schnell warm (−3°)",
    "profile.temp.-2": "eher warm (−2°)",
    "profile.temp.-1": "leicht warm (−1°)",
    "profile.temp.0": "normal",
    "profile.temp.1": "leicht fröstelnd (+1°)",
    "profile.temp.2": "friere leicht (+2°)",
    "profile.temp.3": "friere schnell (+3°)",
    "profile.morning": "Morgen-Vorschlag um",
    "profile.rest_days": "Ruhetage nach Tragen",
    "profile.morning_hint": "Leer lassen für keine Benachrichtigung. Ruhetage gelten für Oberteile, Hosen und Kleider.",
    "profile.save": "Speichern",
    "profile.saved": "Gespeichert",

    "sheet.done": "Fertig",
    "sheet.details": "Details",

    "review.banner": "{count} Teile zu prüfen",
    "review.start": "Prüfen",
    "review.confirm_next": "Passt, weiter",
    "review.skip": "Überspringen",
    "review.done": "Alles geprüft",

    "settings.title": "Einstellungen",
    "settings.language": "Sprache",
    "settings.push": "Morgen-Benachrichtigung",
    "settings.style": "Design",
    "style.atelier": "Atelier",
    "style.studio": "Studio",
    "greeting.morning": "Guten Morgen, {name}",
    "greeting.day": "Hallo, {name}",
    "greeting.evening": "Guten Abend, {name}",
    "today.rain": "{rain}% Regen",
    "today.wind": "Wind {wind} km/h",
    "today.offline": "offline",
    "outfit.headline": "{level} für heute",
    "outfit.worn_badge": "Heute getragen",
    "persons.who": "Wer bist du?",
    "persons.switch": "Profil wechseln",
    "persons.add": "Neue Person",
    "persons.add_button": "Hinzufügen",
    "push.other": "Dieses Gerät benachrichtigt {name}",
    "push.take_over": "Für mich",
    "push.on": "Aktivieren",
    "push.off": "Aus",
    "push.test": "Test",
    "push.at": "täglich um {time}",
    "push.no_time": "Uhrzeit am Server nicht gesetzt (IDRESS_MORNING_AT)",
    "push.ios_home": "Auf dem iPhone: zuerst zum Home-Bildschirm hinzufügen",
    "push.unsupported": "Dieser Browser kann keine Benachrichtigungen",
    "push.denied": "Benachrichtigungen sind in den Einstellungen blockiert",
    "push.enabled": "Benachrichtigungen aktiviert",
    "push.test_sent": "Test an {count} Gerät(e) gesendet",
    "push.error": "Benachrichtigung: {error}",

    "toast.deleted": "Gelöscht",
    "toast.confirmed": "Bestätigt",
    "toast.reprocessing": "Wird neu ausgewertet",

    "foot.status": "Extractor: {extractor} · {count} Teile",

    "category.top": "Oberteil",
    "category.bottom": "Hose",
    "category.outer": "Jacke",
    "category.shoes": "Schuhe",
    "category.accessory": "Accessoire",
    "category.onepiece": "Kleid/Einteiler",
    "category.legwear": "Strumpfhose",

    "pattern.solid": "Einfarbig",
    "pattern.striped": "Gestreift",
    "pattern.checked": "Kariert",
    "pattern.printed": "Bedruckt",

    "season.spring": "Frühling",
    "season.summer": "Sommer",
    "season.autumn": "Herbst",
    "season.winter": "Winter",

    "warmth.1": "Hitze",
    "warmth.2": "Mild",
    "warmth.3": "Kühl",
    "warmth.4": "Kalt",
    "warmth.5": "Frost",

    "weather.clear": "Klar",
    "weather.mostly_clear": "Überwiegend klar",
    "weather.partly_cloudy": "Teils bewölkt",
    "weather.overcast": "Bedeckt",
    "weather.fog": "Nebel",
    "weather.drizzle": "Sprühregen",
    "weather.rain": "Regen",
    "weather.snow": "Schneefall",
    "weather.showers": "Schauer",
    "weather.thunder": "Gewitter",
    "weather.mixed": "Wechselhaft",

    "color.white": "Weiß", "color.light_gray": "Hellgrau", "color.gray": "Grau",
    "color.black": "Schwarz", "color.red": "Rot", "color.orange": "Orange",
    "color.yellow": "Gelb", "color.green": "Grün", "color.teal": "Türkis",
    "color.blue": "Blau", "color.navy": "Marine", "color.violet": "Violett",
    "color.pink": "Pink", "color.brown": "Braun", "color.multi": "Bunt",

    "sub.tshirt": "T-Shirt", "sub.oxford_shirt": "Oxfordhemd", "sub.polo": "Poloshirt",
    "sub.sweater": "Pullover", "sub.cardigan": "Strickjacke", "sub.hoodie": "Hoodie",
    "sub.chinos": "Chino", "sub.jeans": "Jeans", "sub.suit_trousers": "Anzughose",
    "sub.shorts": "Shorts", "sub.corduroys": "Cordhose",
    "sub.blazer": "Sakko", "sub.puffer_jacket": "Steppjacke",
    "sub.rain_jacket": "Regenjacke", "sub.coat": "Mantel", "sub.fleece": "Fleecejacke",
    "sub.sneakers": "Sneaker", "sub.chelsea_boots": "Chelsea Boots",
    "sub.loafers": "Loafer", "sub.running_shoes": "Laufschuhe", "sub.derby": "Derby",
    "sub.scarf": "Schal", "sub.belt": "Gürtel", "sub.beanie": "Mütze",
    "sub.pocket_square": "Einstecktuch",
    "sub.suit": "Anzug", "sub.jumpsuit": "Overall",
  },

  en: {
    "tab.today": "Today",
    "tab.wardrobe": "Wardrobe",
    "tab.scan": "Scan",

    "today.dresscode": "Dress code",
    "today.suggestions": "Suggestions",
    "today.context_error": "Could not load context: {error}",
    "today.weather_meta": "{label} · {rain}% rain · wind {wind} km/h",
    "today.weather_source": "{season} · source: {source}",

    "dresscode.suggested": "Suggested based on: {reason}",
    "dresscode.overridden": "Changed by you — the suggestion was <strong>{level}</strong> ({reason}).",
    "dresscode.reset": "Reset",

    "formality.1": "Lounge",
    "formality.2": "Casual",
    "formality.3": "Smart Casual",
    "formality.4": "Business",
    "formality.5": "Formal",

    "formality.short.1": "Lounge",
    "formality.short.2": "Casual",
    "formality.short.3": "Smart",
    "formality.short.4": "Business",
    "formality.short.5": "Formal",

    "reason.weekend": "weekend, no work events",
    "reason.no_events": "no events in the calendar",
    "reason.work_calendar": "calendar “{calendar}”, event at {time}",
    "reason.external": "event with external attendees at {time}",
    "reason.keyword": "keyword in the event at {time}",

    "outfit.heuristic_rationale": "Put together automatically from weather and dress code.",
    "outfit.empty_wardrobe": "No clothes yet — scan a few items first.",
    "outfit.refresh": "New",
    "outfit.worn_rationale": "Worn today.",
    "decision.worn": "Wearing it",
    "decision.accepted": "Like",
    "decision.rejected": "No",
    "decision.why": "Why not? (optional, helps next time)",
    "toast.worn": "Logged",
    "toast.noted": "Noted",
    "outfit.source.gemini": "Put together by Gemini.",
    "outfit.source.mixed": "Partly by Gemini, partly automatic.",
    "outfit.source.heuristic": "Put together automatically.",
    "outfit.no_match": "No workable combination among {count} candidates. Items are missing for this level.",
    "outfit.candidates": "{count} of {total} items match the weather and level.",

    "wardrobe.search": "Search",
    "wardrobe.empty_title": "Wardrobe is empty",
    "wardrobe.empty_text": "Photograph a few garments and they will show up here.",
    "wardrobe.empty_cta": "Open scanner",

    "filter.all": "All",
    "filter.unreviewed": "To review",
    "filter.top": "Tops",
    "filter.bottom": "Trousers",
    "filter.outer": "Jackets",
    "filter.shoes": "Shoes",
    "filter.onepiece": "Dresses",
    "filter.accessory": "Accessories",
    "filter.laundry": "Laundry",

    "tile.pending": "analysing…",
    "tile.failed": "analysis failed",

    "scan.title": "Take a photo",
    "scan.hint": "Several items in a row — the analysis catches up in the background.",
    "scan.webcam": "Use webcam",
    "scan.cancel": "Cancel",
    "scan.recent": "Recently added",
    "scan.camera_error": "Camera unavailable: {name}",

    "queue.uploading": "uploading…",
    "queue.extracting": "analysing…",
    "queue.done": "done",
    "queue.error": "Error",
    "queue.capture": "Capture",

    "detail.kind": "Kind",
    "detail.category": "Category",
    "detail.name": "Name",
    "detail.pattern": "Pattern",
    "detail.material": "Material",
    "detail.colors": "Colours",
    "detail.classification": "Classification",
    "detail.warmth": "Warmth",
    "detail.warmth_hint": "1 heat – 5 frost",
    "detail.formality": "Formality",
    "detail.formality_hint": "1 lounge – 5 formal",
    "detail.water_resistant": "Water resistant",
    "detail.layerable": "Works as a layer",
    "detail.seasons": "Seasons",
    "detail.seasons_all": "all",
    "detail.state": "State",
    "detail.laundry": "In the laundry",
    "detail.worn": "Worn",
    "detail.worn_times": "{count}×",
    "detail.note": "Note",
    "detail.note_placeholder": "optional",
    "detail.review": "Review",
    "detail.confirm": "Confirm attributes",
    "detail.confirm_hint": "Correct whatever is off first — those corrections improve the automatic recognition later.",
    "detail.technical": "Technical",
    "detail.reprocess": "Analyse again",
    "detail.provider": "Provider: {provider} · added {date}",
    "detail.pending": "Attributes are still being analysed…",
    "detail.failed": "The analysis failed.",
    "detail.unknown": "Unknown",
    "detail.add_color": "Colour",
    "detail.add_material": "Material",
    "detail.one_color": "At least one colour stays",
    "detail.status": "Status",
    "status.active": "In the wardrobe",
    "status.laundry": "In the laundry",
    "status.retired": "Retired",
    "detail.owner": "Belongs to",
    "detail.never_worn": "Never worn yet",
    "detail.undo_worn": "Undo",
    "detail.manual": "added by hand",
    "detail.delete_confirm": "Really delete this item?",
    "photo.rotate": "Rotate",
    "photo.crop": "Crop",
    "photo.replace": "New photo",
    "photo.add": "Add photo",
    "photo.crop_hint": "Drag a frame over the photo.",
    "photo.crop_apply": "Crop",
    "toast.moved": "Moved to {name}",
    "toast.undone": "Undone",
    "toast.photo_replaced": "Photo replaced",
    "scan.manual": "Add without photo",
    "manual.name": "New item",
    "outfit.add_piece": "Add a piece",
    "outfit.details": "Details",
    "outfit.swap": "Swap",
    "outfit.remove": "Take out of the outfit",
    "outfit.no_alternatives": "No matching alternative for today.",
    "outfit.edited_rationale": "Adjusted by you.",
    "profile.settings": "Settings for {name}",
    "profile.name": "Name",
    "profile.color": "Colour",
    "profile.temp": "Feel for temperature",
    "profile.temp.-3": "I warm up fast (−3°)",
    "profile.temp.-2": "rather warm (−2°)",
    "profile.temp.-1": "a bit warm (−1°)",
    "profile.temp.0": "normal",
    "profile.temp.1": "a bit chilly (+1°)",
    "profile.temp.2": "I get cold easily (+2°)",
    "profile.temp.3": "I get cold fast (+3°)",
    "profile.morning": "Morning suggestion at",
    "profile.rest_days": "Rest days after wearing",
    "profile.morning_hint": "Leave empty for no notification. Rest days apply to tops, bottoms and dresses.",
    "profile.save": "Save",
    "profile.saved": "Saved",

    "sheet.done": "Done",
    "sheet.details": "Details",

    "review.banner": "{count} items to review",
    "review.start": "Review",
    "review.confirm_next": "Looks right",
    "review.skip": "Skip",
    "review.done": "All reviewed",

    "settings.title": "Settings",
    "settings.language": "Language",
    "settings.push": "Morning notification",
    "settings.style": "Style",
    "style.atelier": "Atelier",
    "style.studio": "Studio",
    "greeting.morning": "Good morning, {name}",
    "greeting.day": "Hello, {name}",
    "greeting.evening": "Good evening, {name}",
    "today.rain": "{rain}% rain",
    "today.wind": "wind {wind} km/h",
    "today.offline": "offline",
    "outfit.headline": "{level} for today",
    "outfit.worn_badge": "Worn today",
    "persons.who": "Who are you?",
    "persons.switch": "Switch profile",
    "persons.add": "New person",
    "persons.add_button": "Add",
    "push.other": "This device notifies {name}",
    "push.take_over": "For me",
    "push.on": "Enable",
    "push.off": "Off",
    "push.test": "Test",
    "push.at": "daily at {time}",
    "push.no_time": "time not set on the server (IDRESS_MORNING_AT)",
    "push.ios_home": "On iPhone: add to the home screen first",
    "push.unsupported": "This browser cannot show notifications",
    "push.denied": "Notifications are blocked in the settings",
    "push.enabled": "Notifications enabled",
    "push.test_sent": "Test sent to {count} device(s)",
    "push.error": "Notification: {error}",

    "toast.deleted": "Deleted",
    "toast.confirmed": "Confirmed",
    "toast.reprocessing": "Analysing again",

    "foot.status": "Extractor: {extractor} · {count} items",

    "category.top": "Top",
    "category.bottom": "Trousers",
    "category.outer": "Jacket",
    "category.shoes": "Shoes",
    "category.accessory": "Accessory",
    "category.onepiece": "Dress/one-piece",
    "category.legwear": "Legwear",

    "pattern.solid": "Solid",
    "pattern.striped": "Striped",
    "pattern.checked": "Checked",
    "pattern.printed": "Printed",

    "season.spring": "Spring",
    "season.summer": "Summer",
    "season.autumn": "Autumn",
    "season.winter": "Winter",

    "warmth.1": "Heat",
    "warmth.2": "Mild",
    "warmth.3": "Cool",
    "warmth.4": "Cold",
    "warmth.5": "Frost",

    "weather.clear": "Clear",
    "weather.mostly_clear": "Mostly clear",
    "weather.partly_cloudy": "Partly cloudy",
    "weather.overcast": "Overcast",
    "weather.fog": "Fog",
    "weather.drizzle": "Drizzle",
    "weather.rain": "Rain",
    "weather.snow": "Snow",
    "weather.showers": "Showers",
    "weather.thunder": "Thunderstorm",
    "weather.mixed": "Changeable",

    "color.white": "White", "color.light_gray": "Light grey", "color.gray": "Grey",
    "color.black": "Black", "color.red": "Red", "color.orange": "Orange",
    "color.yellow": "Yellow", "color.green": "Green", "color.teal": "Teal",
    "color.blue": "Blue", "color.navy": "Navy", "color.violet": "Violet",
    "color.pink": "Pink", "color.brown": "Brown", "color.multi": "Multicoloured",

    "sub.tshirt": "T-shirt", "sub.oxford_shirt": "Oxford shirt", "sub.polo": "Polo shirt",
    "sub.sweater": "Sweater", "sub.cardigan": "Cardigan", "sub.hoodie": "Hoodie",
    "sub.chinos": "Chinos", "sub.jeans": "Jeans", "sub.suit_trousers": "Suit trousers",
    "sub.shorts": "Shorts", "sub.corduroys": "Corduroys",
    "sub.blazer": "Blazer", "sub.puffer_jacket": "Puffer jacket",
    "sub.rain_jacket": "Rain jacket", "sub.coat": "Coat", "sub.fleece": "Fleece",
    "sub.sneakers": "Sneakers", "sub.chelsea_boots": "Chelsea boots",
    "sub.loafers": "Loafers", "sub.running_shoes": "Running shoes", "sub.derby": "Derby shoes",
    "sub.scarf": "Scarf", "sub.belt": "Belt", "sub.beanie": "Beanie",
    "sub.pocket_square": "Pocket square",
    "sub.suit": "Suit", "sub.jumpsuit": "Jumpsuit",
  },
};

// Open-Meteo weather code -> translation key.
const WEATHER_KEYS = {
  0: "weather.clear", 1: "weather.mostly_clear", 2: "weather.partly_cloudy",
  3: "weather.overcast", 45: "weather.fog", 48: "weather.fog",
  51: "weather.drizzle", 53: "weather.drizzle", 55: "weather.drizzle",
  61: "weather.rain", 63: "weather.rain", 65: "weather.rain",
  71: "weather.snow", 73: "weather.snow", 75: "weather.snow",
  80: "weather.showers", 81: "weather.showers", 82: "weather.showers",
  95: "weather.thunder", 96: "weather.thunder", 99: "weather.thunder",
};

export const AVAILABLE_LANGS = ["de", "en"];

function detectLang() {
  const stored = localStorage.getItem("idress.lang");
  if (stored && AVAILABLE_LANGS.includes(stored)) return stored;
  const preferred = (navigator.languages || [navigator.language || "de"])
    .map((tag) => tag.slice(0, 2).toLowerCase())
    .find((code) => AVAILABLE_LANGS.includes(code));
  return preferred || "de";
}

export let lang = detectLang();

export function setLang(next) {
  if (!AVAILABLE_LANGS.includes(next)) return;
  lang = next;
  try { localStorage.setItem("idress.lang", next); } catch { /* private mode */ }
  document.documentElement.lang = next;
}

/** Translate a key. Unknown keys come back unchanged, so Gemini free text
 *  (subcategory) stays readable. */
export function t(key, args = {}) {
  if (key === null || key === undefined) return "";
  const template = STRINGS[lang][key] ?? STRINGS.de[key] ?? String(key);
  return template.replace(/\{(\w+)\}/g, (_, name) =>
    args[name] === undefined ? `{${name}}` : args[name]);
}

/** Translate `prefix.value` if such a key exists, otherwise show the raw value.
 *  Used for fields that are keys from the fake extractor but free text from
 *  Gemini (subcategory, colour names). */
export function tOr(prefix, value) {
  if (value === null || value === undefined || value === "") return "";
  const key = `${prefix}.${value}`;
  return key in STRINGS[lang] || key in STRINGS.de ? t(key) : String(value);
}

export function weatherLabel(code) {
  return t(WEATHER_KEYS[code] || "weather.mixed");
}

/** Apply all `data-i18n` attributes in the document. */
export function applyStaticStrings(root = document) {
  root.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = t(el.dataset.i18n);
  });
  root.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    el.placeholder = t(el.dataset.i18nPlaceholder);
  });
}
