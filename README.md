# iDress

Kleidungsvorschläge aus Kalender, Wetter und der eigenen, abfotografierten
Garderobe. PWA fürs iPhone, FastAPI-Backend, Gemini für die Bildauswertung.

- **[IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)** — der verbindliche Plan.
  Architekturentscheidungen mit Begründung, Phasen, offene Punkte.
- Dieses Verzeichnis enthält zusätzlich einen **lauffähigen Draft** von Phase 1
  (Garderobe erfassen) und §6.1 (Dresscode-Regler). Siehe Plan §11.

## Draft starten

```bash
./run-dev.sh            # http://localhost:8099
```

Ohne weitere Konfiguration läuft die Attributextraktion im Modus `fake`:
plausible Werte ohne API-Key, die Farben echt aus den Bildpixeln. Für den
echten Pfad:

```bash
export IDRESS_EXTRACTOR=gemini
export GEMINI_API_KEY=...
export GEMINI_MODEL=...   # Model-ID gegen die aktuelle Google-Doku prüfen
./run-dev.sh
```

Weitere Umgebungsvariablen: `IDRESS_LAT` / `IDRESS_LON` für den Wetterstandort
(Vorgabe ist ein Platzhalter).

## Im Browser ausprobieren

1. `http://localhost:8099` öffnen
2. **Scannen** → Bilder hineinziehen, über den Dateidialog wählen oder die
   Webcam verwenden. Mehrfachauswahl ist möglich; die Auswertung läuft im
   Hintergrund nach.
3. **Garderobe** → Kachel antippen öffnet das Korrektur-Sheet
4. **Heute** → Wetter, Dresscode-Regler, Vorschläge

Das Fenster schmal ziehen (unter 900px) schaltet auf das Phone-Layout mit
Tab-Bar um, breiter auf die Sidebar. Sprache über *Einstellungen* auf dem
Heute-Screen, Dark Mode folgt dem Systemthema.

Deep-Links: `#today`, `#wardrobe`, `#scan`.

## Aufbau

```
app/main.py      FastAPI: Garderoben-API, Tageskontext, Job-Worker
app/db.py        SQLite-Schema und Zugriff
app/images.py    HEIC/EXIF/Resize/Thumbnail, dominante Farben
app/extract.py   Attributextraktion: Provider fake | gemini
app/context.py   Open-Meteo, gemockter Kalender, Dresscode-Regeln
static/          PWA: index.html, app.css, app.js, i18n.js, sw.js
data/            SQLite-Datei und Fotos (gitignored)
```

Daten liegen unter `data/`. Zum Zurücksetzen genügt es, das Verzeichnis zu
löschen — es wird beim nächsten Start neu angelegt.
