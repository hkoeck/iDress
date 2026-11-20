# iDress — Implementierungsplan

**Stand:** 2026-10-17
**Zielgruppe dieses Dokuments:** das `homeserver`-Projekt (Claude Code Workspace
`~/projects/homeserver`), das die Implementierung übernimmt.
**Status:** Plan steht, Umsetzung noch nicht begonnen. Repo `iDress` ist leer.

---

## 1. Produkt in einem Satz

Eine installierbare Web-App (PWA) fürs iPhone, die aus der fotografierten
Garderobe, dem iCloud-Kalender und dem Wetter einen Kleidungsvorschlag für den
Tag macht. Gemini übernimmt das Auslesen der Fotos und das Zusammenstellen der
Outfits.

## 2. Architekturentscheidungen (getroffen, mit Begründung)

| Entscheidung | Gewählt | Warum, und was verworfen wurde |
|---|---|---|
| Client | **PWA**, zum Homescreen hinzugefügt | Native iOS entfällt: ohne Mac bräuchte es xtool/rcodesign, 10 GB Xcode-SDK und bei freier Apple-ID wöchentliches Neusignieren per USB. Einziger echter Verlust ist ein Homescreen-Widget. Native kann später dasselbe Backend nutzen. |
| Kalender | **CalDAV gegen `caldav.icloud.com`, server-seitig** | Browser haben keine Kalender-API. EventKit würde die Termine nur auf dem Gerät und nur bei offener App sichtbar machen — ein Push um 06:45 wäre damit unmöglich. CalDAV entkoppelt den Kalender vollständig von der Client-Plattform. |
| Datenbank | **SQLite (WAL)** | Ein Nutzer, ~100 Teile, ein Schreibvorgang pro Tag. Postgres wäre ein zweiter Container, ein Volume, ein Healthcheck und ein Pool, die nie etwas leisten. SQLAlchemy darüber — ein Wechsel wäre später ein Connection-String. |
| Prozesse | **Ein Container**: FastAPI serviert API *und* statische PWA-Assets | Gleiche Origin, kein CORS, ein Traefik-Router, ein Image. |
| Auth | **Authelia ForwardAuth** (`auth_mode: forward`) | Eine PWA ist ein Browser-Kontext, Session-Cookies greifen normal. Deshalb kein eigenes Bearer-Token und kein Bypass auf `/api/*` — das wäre nur bei einer nativen App nötig gewesen. |
| Wetter | **Open-Meteo** | Kostenlos, kein API-Key, keine Registrierung. |
| Outfit-Logik | **Zweistufig: deterministischer Filter in Python, dann Gemini komponiert** | Siehe §7. Die gesamte Garderobe an das Modell zu schicken wäre teurer und schlechter. |
| Dresscode | **abgeleitet, aber sichtbar und mit einem Tap überschreibbar** | Die Ableitung aus dem Kalender ist eine Vermutung. Sie unsichtbar zu lassen heißt: bei falscher Vermutung kommt ein falscher Vorschlag und der Grund ist nicht erkennbar. Als vorbelegter Regler wird aus dem Fehlerfall eine Zwei-Sekunden-Korrektur — und die Korrektur ist gleichzeitig das Lernsignal (§7). |
| Embeddings / Vektorsuche | **nicht in v1** | Gemini argumentiert über die extrahierten Attribute. Embeddings bräuchte man für visuelle Ähnlichkeit und Duplikaterkennung — kein v1-Problem. Keine spekulative Spalte im Schema. |
| Hintergrund-Jobs | **Job-Tabelle in SQLite + Worker-Task im Prozess** | Kein Celery, kein Redis. Ein Nutzer, Jobs sind Gemini-Aufrufe von wenigen Sekunden. |

## 3. Repo-Aufteilung

| Was | Wohin |
|---|---|
| App-Code (FastAPI + PWA) | **neues Repo `idress`** in Forgejo, Arbeitskopie `~/projects/iDress` |
| Container-Image | Forgejo Actions baut und pusht in die Forgejo-Registry, SemVer-Tags |
| Ansible-Rolle `idress` | `homeserver-infra/roles/idress/` |
| Image-Pin, Service-Registrierung | `homeserver-infra/group_vars/all/` |
| Secrets (Gemini-Key, iCloud-App-Passwort, VAPID-Keys) | `homeserver-config` Vault |

`idress` wäre das **erste selbstgebaute Image** in der Infrastruktur — alle 22
bestehenden Rollen ziehen Upstream-Images. `container_sources.yml` braucht
deshalb einen Eintrag auf die Forgejo-Registry statt auf Docker Hub; Tag-Regex
entsprechend simpel (`^\d+\.\d+\.\d+$`).

---

## 4. Phase 0 — Spikes vor dem ersten echten Code

Drei Tests, jeder mit klarem Pass/Fail. Jeder kann den Plan umwerfen, alle drei
kosten zusammen unter einer Stunde. **Nicht überspringen.**

### S1 — iCloud CalDAV
Skript, das mit Apple-ID + app-spezifischem Passwort die Kalender auflistet und
die heutigen Termine ausgibt (`python-caldav`, Discovery über
`/.well-known/caldav`, dann PROPFIND aufs Principal).

- **Pass:** Kalenderliste und Termine kommen an.
- **Fail:** Fallback auf iCloud-Freigabelink als ICS-Abo (read-only, mit
  Verzögerung, Link ist ein Geheimnis und gehört in den Vault).
- **Achtung:** Apple-ID braucht 2FA. Managed Apple IDs können app-spezifische
  Passwörter nicht. Ein `GET` im Browser gibt HTTP 400 zurück — das ist
  erwartet und kein Fehler.
- Die CalDAV-Details stammen aus Vendor-Dokus, nicht von Apple. Deshalb dieser
  Spike zuerst.

### S2 — Gemini Foto → strukturierte Attribute
Ein Kleidungsstück fotografieren, durch ein Vision-Modell mit
`response_schema` schicken, Attribute laut §5 zurückbekommen.

- **Pass:** Kategorie, Farben und Material sind brauchbar.
- **Teil-Fail (erwartbar):** `warmth` und `formality` sitzen schlecht. Das ist
  kein Blocker, sondern der Grund für den Korrektur-Screen in Phase 1.
- **Model-IDs nicht aus diesem Dokument übernehmen** — ein aktuelles
  Flash-Modell für die Vision-Extraktion, ein Pro-Modell für die Komposition.
  Exakte IDs beim Implementieren aus der aktuellen Google-Doku holen.

### S3 — PWA auf dem echten iPhone
Minimal-PWA mit Manifest und Service Worker, hinter Traefik, zum Homescreen
hinzugefügt: ein Foto aufnehmen und an einen Stub-Endpoint hochladen.

- **Pass:** Installation, Kamera und Upload funktionieren im Standalone-Modus.
- Prüfen, **in welchem Format Safari das Bild liefert** (HEIC oder JPEG) — das
  entscheidet, ob `pillow-heif` zwingend gebraucht wird.
- Hier gleich mitprüfen, ob Authelia den Upload-POST unbeschadet durchlässt.

---

## 5. Phase 1 — Backend-Skelett und Garderobe erfassen

Das ist der Kern dieses Auftrags: **scannen zuerst.** Kein Kalender, kein
Wetter, keine Vorschläge in dieser Phase.

### Datenmodell

```
garment
  id              integer pk
  created_at, updated_at
  photo_path      text        -- Original, EXIF-bereinigt, lange Kante 1600px
  thumb_path      text        -- 400px
  category        text        -- top | bottom | outer | shoes | accessory | onepiece
  subcategory     text        -- "Oxfordhemd", "Chino"
  colors          json        -- [{name, hex, role: primary|secondary}]
  pattern         text        -- solid | striped | checked | printed
  materials       json        -- ["Baumwolle", "Elastan"]
  warmth          integer     -- 1..5
  formality       integer     -- 1..5  (1 Sport/Lounge … 5 Festlich)
  water_resistant boolean
  layerable       boolean
  season_tags     json
  status          text        -- active | laundry | retired
  last_worn_at    date
  wear_count      integer
  user_notes      text
  gemini_raw      json        -- Rohausgabe, für Debugging und Reprocessing
  confirmed_at    timestamp   -- NULL = noch nicht vom Nutzer geprüft

job
  id, kind, payload json, status, attempts, last_error, created_at, updated_at
```

`gemini_raw` behalten: wenn der Extraktions-Prompt später besser wird, lässt
sich die ganze Garderobe ohne neues Fotografieren neu auswerten.

### Upload- und Scan-Pipeline

Wichtig für die UX: du stehst vor dem Schrank und fotografierst 30 Teile
hintereinander. **Niemand wartet pro Foto auf Gemini.**

1. `POST /api/garments` nimmt das Bild per multipart, legt sofort die Datei ab
   und erzeugt einen `garment`-Datensatz, antwortet `202` mit der ID
2. Bildverarbeitung: HEIC→JPEG falls nötig, **EXIF-Orientierung anwenden**
   (iPhone-Fotos kommen gedreht), EXIF-Rest strippen (GPS!), Resize, Thumbnail
3. Job `extract_attributes` in die Tabelle, Worker holt ihn, ruft Gemini,
   schreibt Attribute und `gemini_raw`
4. Die PWA zeigt die Kachel sofort mit lokalem Thumbnail und einem
   „wird ausgewertet"-Zustand, pollt den Status

Prompt-Hinweis für die Extraktion: dem Modell explizit sagen, dass Hintergrund,
Bügel und Beleuchtung zu ignorieren sind. Hintergrund-Entfernung per `rembg`
wäre eine Option, wenn die Ergebnisse schlecht sind — in v1 nicht einbauen.

### Korrektur-Screen

Nicht optional. Gemini wird `warmth` und `formality` regelmäßig danebenlegen,
und auf diesen beiden Feldern steht die ganze spätere Empfehlungslogik. Nach
dem Scan-Lauf eine Review-Queue aller Teile mit `confirmed_at IS NULL`:
Attribute als editierbare Chips, ein Tap bestätigt, Wischen korrigiert. Die
Korrekturen sind später das Material, mit dem der Prompt verbessert wird.

### API (Phase 1)

```
GET    /                         PWA-Shell
GET    /manifest.webmanifest
GET    /sw.js
GET    /api/health               für tasks/validate.yml
POST   /api/garments             multipart → 202 {id}
GET    /api/garments             Filter: category, status, unconfirmed, q
GET    /api/garments/{id}
PATCH  /api/garments/{id}        Nutzerkorrekturen, setzt confirmed_at
DELETE /api/garments/{id}
GET    /api/garments/{id}/photo?size=thumb|full
POST   /api/garments/{id}/reprocess
```

### PWA-Grundgerüst

Manifest (`display: standalone`, Icons 192/512, Theme-Color), Service Worker
für die App-Shell, Upload-Queue in IndexedDB damit ein Scan-Lauf einen
Verbindungsabbruch übersteht. Kein Framework-Zwang — Vanilla oder etwas Kleines
reicht; die App hat drei Screens (Scannen, Garderobe, Review).

### Tests

`pytest` mit `httpx`-Testclient. Gemini hinter ein Protokoll legen und im Test
durch einen Fake mit aufgezeichneten Antworten ersetzen — keine echten
API-Aufrufe in der Suite.

---

## 6. Phase 2 — Kontext: Wetter und Kalender

- **Open-Meteo**: Tagesverlauf für den fixen Standort, Ergebnis cachen
  (stündlich reicht). Relevant: Min/Max-Temperatur, Niederschlag,
  Wahrscheinlichkeit, Wind.
- **CalDAV-Sync**: Poll alle 15 Minuten, Termine der nächsten 48 h ablegen.
- **Dresscode-Ableitung**: Regeln, lokal — Kalendername (`Arbeit` vs `Privat`),
  Stichwortliste, externe Teilnehmer, Ganztags-Termine. Kein Gemini-Aufruf für
  die Klassifikation: bei unklaren Titeln wird die wahrscheinlichste Stufe
  vorbelegt und der Nutzer korrigiert sie, falls sie nicht passt (§6.1). Ein
  Mensch, der ohnehin gerade auf den Screen schaut, ist schneller und genauer
  als ein Modellaufruf — und es verlässt kein Termininhalt das Haus.
- **Jahreszeit** geht als `season` in den Kontext. Sie ist ein *weicher*
  Hinweis für Stufe 2, kein Filter: das Wetter trägt den größten Teil über die
  Temperatur, aber nicht alles — Leinen bei 22 °C im Oktober ist nicht dasselbe
  wie bei 22 °C im Juni, und 18 °C im März fühlen sich wärmer an als im
  September. Harte Ausschlüsse nur für die wenigen echten Fälle (keine Sandalen
  bei Niederschlag); sonst würde ein Kalenderdatum ein Teil sperren, das beim
  tatsächlichen Wetter passt.
- **Privacy, bewusste Entscheidung:** an Gemini gehen **abstrahierte Labels**,
  nicht die Termintitel. Also „formeller Termin, 09:00–11:00" statt des
  Klartexts. Durch den Verzicht auf die Gemini-Klassifikation (oben) sieht das
  Modell von den Kalenderdaten faktisch nur noch die gewählte Dresscode-Stufe.

### 6.1 Dresscode als überschreibbarer Vorschlag

Der Tagesscreen zeigt oben Wetter und Dresscode-Stufe als vorbelegte
Segmented-Control über die sechs Stufen aus §6. Vorbelegt ist die abgeleitete
Stufe, ein Tap ändert sie, darunter eine Zeile, *warum* diese Stufe vorbelegt
ist („Kalender ‚Arbeit', Termin mit externen Teilnehmern").

Gespeichert werden **beide Werte**:

```
day_context
  date                pk
  weather_json        -- Snapshot zum Zeitpunkt der Erzeugung
  derived_formality   integer   -- was die Regeln gesagt haben
  derived_reason      text      -- für die Erklärzeile in der UI
  chosen_formality    integer   -- was der Nutzer tatsächlich wollte
  overridden_at       timestamp -- NULL = Vorschlag übernommen
```

Die Differenz zwischen `derived_` und `chosen_` ist der eigentliche Gewinn:
systematische Abweichungen sind direkt ablesbar und lassen die Regeln
nachschärfen, ohne dass jemand seinen Kleidungsstil vorab in Worte fassen muss.
Wenn freitags dreimal von Business-Casual auf Casual heruntergestellt wurde,
ist das eine Regel, nicht ein Bauchgefühl.

Zwei Dinge fallen damit zusätzlich ab: ein leerer Kalender ist kein Sonderfall
mehr (Default plus Regler genügt), und „heute will ich mich trotzdem besser
anziehen" wird ausdrückbar, ohne dass dafür ein Feature nötig ist.

Dresscode-Stufen, deckungsgleich mit `formality` 1..5:

`1 Lounge · 2 Casual · 3 Smart Casual · 4 Business · 5 Festlich`

**Korrektur gegenüber einer früheren Fassung dieses Plans:** dort stand „Sport"
als sechste Stufe zwischen Business und Festlich. Das ist falsch — Sport ist
keine Formalitätsstufe, sondern eine eigene Achse (Aktivität). Eine Skala mit
Sport in der Mitte lässt sich nicht ordnen, und der Filter in §7 („formality >=
Anforderung") würde unsinnige Ergebnisse liefern. Sportkleidung kommt später
über ein Aktivitäts-Flag am Tageskontext, nicht über die Formalität. Für v1
bleibt es bei den fünf Stufen oben.

### 6.2 Mehrsprachigkeit (Deutsch und Englisch zum Start)

Leitregel: **in der Datenbank steht nichts Sprachabhängiges.** `category`,
`pattern`, `season_tags` und die Farbnamen sind Schlüssel; die
Dresscode-Begründung wird als Schlüssel plus Parameter gespeichert
(`derived_reason` = `"reason.external"`, `derived_reason_args` =
`{"time": "11:00"}`), nicht als fertiger Satz. Wettercodes bleiben Codes. So
wechselt die Sprache, ohne Daten anzufassen, und bestehende Einträge wechseln
mit.

Übersetzt wird im Frontend (`static/i18n.js`), Spracherkennung über
`localStorage` → `navigator.languages` → Deutsch als Rückfall.

Eine Ausnahme bleibt: `subcategory` und die Farbnamen aus echten
Gemini-Aufrufen sind Freitext in der Sprache, die beim Scannen aktiv war.
Deshalb bekommt der Upload-Endpoint einen `lang`-Parameter, der in den
Extraktions-Prompt wandert, und die Anzeige fällt für unbekannte Schlüssel auf
den Rohwert zurück. Wer die Sprache wechselt, sieht alte Teile weiter in der
alten Sprache — „Neu auswerten" pro Teil behebt das. Eine sauberere Lösung wäre
ein fester Katalog kanonischer Kleidungstypen, auf den Gemini abbilden muss;
das ist für v1 bewusst nicht gebaut.

## 7. Phase 3 — Empfehlungslogik

Die zentrale Designentscheidung, zwei Stufen:

**Stufe 1, deterministisch in Python.** Aus der Garderobe wird eine
Kandidatenmenge gefiltert: `status = active`, `warmth` passend zum
Temperaturfenster, `formality` passend zu **`day_context.chosen_formality`**
(nicht zu `derived_formality` — der Nutzer hat das letzte Wort), nicht in den
letzten N Tagen getragen, bei Regen eine wasserabweisende Außenschicht
erzwingen.

Ändert der Nutzer die Stufe, wird neu gefiltert und neu komponiert. Der Screen
muss das aushalten, ohne neu zu laden — ein Tap auf „Business" liefert innerhalb
weniger Sekunden andere Outfits.

**Stufe 2, Gemini.** Nur die Kandidaten als strukturiertes JSON plus
Kontext-Zusammenfassung ans Modell, mit der Aufgabe, drei vollständige Outfits
mit je einer kurzen Begründung zu bauen.

Warum so: die ganze Garderobe zu schicken kostet mehr Tokens und liefert
schlechtere Ergebnisse, weil das Modell dann auch die Grundregeln („bei 2 °C
kein Leinenhemd") selbst einhalten müsste. Harte Regeln gehören in Code,
Geschmacksfragen ans Modell.

**Feedback-Loop:** `accepted` / `rejected` / `worn` pro Vorschlag speichern,
samt optionalem Kommentar. Die letzten Entscheidungen gehen als Few-Shot-
Beispiele in den nächsten Prompt. Kein Training, kein Finetuning — nur Kontext.

## 8. Phase 4 — Push und Morgenroutine

- Web Push mit VAPID. Voraussetzungen auf iOS: HTTPS, gültiges Manifest, **zum
  Homescreen hinzugefügt**, und die Berechtigung muss aus einem echten Tap
  heraus angefragt werden. Ein Button im Einstellungs-Screen, nicht automatisch.
- Scheduler im Prozess (APScheduler o. ä.): morgens Kontext holen, Vorschlag
  erzeugen, Push senden.
- **Authelia-Session hochdrehen**, sonst landet der Tap auf der Notification
  regelmäßig auf der Login-Seite statt im Vorschlag.

## 9. Phase 5 — Infrastruktur

Nach der `/svc-new idress`-Checkliste. Abweichungen und Fallstricke:

1. `container_versions.yml` — `idress_version`
2. `container_sources.yml` — Forgejo-Registry statt Upstream, einfacher
   Tag-Regex. Kein `strip_prefix`/`add_prefix` nötig, wenn wir auf `v`
   verzichten.
3. `services.yml` — `container_services`, Catalog-Eintrag:
   `auth_mode: forward`, `has_runtime_state: true`, `layer` passend
4. Homepage: `homepage_discovered_services` **und** Icon in `service_icons`
   (das Icon in der Dashboard-Config greift nicht als Fallback)
5. `site.yml` — Rolle mit Service-, Layer- und `containers`-Tags
6. `tests/e2e.yml` — Subdomain in `dns_web_subdomains`
7. `tasks/validate.yml` **erforderlich** (Traefik-exponiert), eingebunden aus
   `tests/e2e.yml`, nicht aus `tasks/main.yml`, nicht `[never, validate]`
8. `restic_backup_services` in `homeserver-config` — iDress ist stateful
9. `idress_backup_paths` setzen
10. Rollen-Contract-Header: **nein**. Das Wiring ist
    „podman_rootless + traefik + vault", also das Standardmuster.

**SQLite und restic:** eine live beschriebene SQLite-Datei zu kopieren kann
einen inkonsistenten Snapshot ergeben. Lösung: `exec_start_post` nicht, sondern
ein kleines Dump-Skript vor dem restic-Lauf (`sqlite3 .backup` in ein
Dump-Verzeichnis), und nur Dump plus Fotoverzeichnis in `backup_paths`. Bei
einem Schreibvorgang pro Tag ist das Risiko klein, der Aufwand aber auch.

**Secrets** in den Vault: Gemini-API-Key, Apple-ID + app-spezifisches Passwort,
VAPID-Keypair. Env-Übergabe über `env_file:` im Container-Config, nicht über
`environment:` — JSON-Werte werden von systemd `Environment=` zerlegt (siehe
`papra`-Rolle).

---

## 10. Offene Punkte

### Blockierend für Phase 0

- **App-spezifisches Passwort** für die Apple-ID anlegen (appleid.apple.com →
  Anmelden und Sicherheit). Gehört in den Vault, nicht in eine Session.
- **Gemini-API-Key** — vorhanden? Google AI Studio oder Vertex AI?
- **iPhone-Modell und iOS-Version** (Web Push braucht ≥ 16.4).

### Blockierend für Phase 1

- Baut **Forgejo Actions** das Image, oder wird lokal gebaut und manuell
  gepusht?
- Repo `idress` in Forgejo anlegen — Owner, Sichtbarkeit.

### Blockierend für Phase 2/3, nicht für den Start

- Wetterstandort (Ort genügt).
- Verkehrsmittel zur Arbeit — bestimmt die Gewichtung von Regen und Wind.
- Temperaturempfinden: frierst du leicht oder ist dir schnell warm? Ohne diesen
  Kalibrierungswert liegen die Empfehlungen systematisch daneben.
- Woran ist ein Termin formell erkennbar? Kalendernamen, Stichwörter, externe
  Teilnehmer? Eine anonymisierte Beispielwoche wäre hilfreich — durch den
  Override aus §6.1 aber **nicht mehr blockierend**: die Regeln dürfen anfangs
  grob sein, weil die Korrektur einen Tap kostet und sich selbst protokolliert.
- Persistentes Stilprofil („eher klassisch", „keine Muster", „nie Sakko ohne
  Anlass") — bewusst **nicht** vorab erfragt. Sinnvoller ist, es nach einigen
  Wochen aus den gesammelten Overrides und dem Outfit-Feedback vorzuschlagen
  und dann bestätigen zu lassen. Niemand kann seinen eigenen Stil zuverlässig
  aus dem Kopf spezifizieren, aber jeder erkennt ihn wieder.
- Garderobengröße ungefähr.
- Soll Wäschestatus mitgeführt werden (`status: laundry`) oder reicht reines
  Vorschlagen?
- Sind Fotos auf dem Server und bei Gemini in Ordnung? Termindaten nur
  abstrahiert — ist in §6 so angenommen.

### Nicht entschieden, bewusst offen gelassen

- Frontend-Stack der PWA (drei Screens, Freiheit beim Implementieren).
- Exakte Gemini-Model-IDs — zur Implementierungszeit aus der aktuellen Doku.

---

## 11. Bereits gebaut: lauffähiger Draft

Im Repo liegt ein lauffähiger Draft von Phase 1 plus §6.1 — ohne Container,
direkt über `./run-dev.sh` auf Port 8099. Er ist als Vorlage gedacht, nicht als
Produktivcode.

```
app/main.py       FastAPI: Garderoben-API, Tageskontext, Job-Worker
app/db.py         SQLite-Schema (stdlib sqlite3 statt SQLAlchemy — s.u.)
app/images.py     HEIC/EXIF/Resize/Thumbnail, dominante Farben
app/extract.py    Extraktion: Provider `fake` (ohne Key) oder `gemini`
app/context.py    Open-Meteo + gemockter Kalender + Dresscode-Regeln
static/           PWA: iOS-Designsprache, Sidebar ab 900px, i18n de/en
```

**Was funktioniert:** Foto-Upload mit sofortiger 202-Antwort und Auswertung im
Hintergrund, Garderoben-Grid mit Filtern und Suche, Korrektur-Sheet, Dresscode
als überschreibbarer Regler mit protokolliertem Override, Stufe-1-Filter,
echtes Wetter von Open-Meteo, Sprachumschaltung, Dark Mode, Hash-Routing.

**Was der Draft nicht ist:**
- `IDRESS_EXTRACTOR=fake` als Vorgabe — plausible Attribute ohne API-Key. Die
  Farben stammen echt aus den Bildpixeln, alles andere ist deterministisch
  gewürfelt. Mit `IDRESS_EXTRACTOR=gemini` und `GEMINI_API_KEY` läuft der echte
  Pfad; **die Model-ID in `extract.py` ist unverifiziert** und gehört gegen die
  aktuelle Google-Doku geprüft.
- Der Kalender ist gemockt (`context.MOCK_EVENTS`) — Spike S1 steht aus.
- Die Outfit-Komposition ist eine Heuristik, kein Gemini-Aufruf (Stufe 2 fehlt).
- `app/db.py` nutzt stdlib `sqlite3`, der Plan sieht SQLAlchemy + Alembic vor.
  Für drei Tabellen ohne Migrationsbedarf war das der kürzere Weg; beim
  Produktivbau umstellen.
- Keine Tests. Die Testpyramide aus §5 ist noch zu bauen.
- Kein Auth: der Draft läuft nackt auf localhost. Authelia kommt über Traefik.

## 12. Was dieser Plan nicht enthält

Homescreen-Widget und Siri-Integration. Beides geht nur native. Die
Shortcuts-App kann die API aufrufen und deckt einen Teil des Siri-Falls ab.
Falls das Widget später wirklich fehlt: eine native App kann dasselbe Backend
nutzen, dann aber mit `auth_mode: none` plus eigenem Bearer-Token aus dem
Vault, weil Authelia-ForwardAuth App-API-Aufrufe auf die Login-Seite umleitet
(Präzedenz: `backrest`, `lldap`).
