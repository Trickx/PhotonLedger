# Changelog

Versionsnummern nach `MAJOR.MINOR.PATCH`; die aktuelle steht in [`VERSION`](VERSION).

## Unveröffentlicht

- Rigs: Foto (oder einheitliches Platzhalterbild), Montierung (Vorgabe: Treiber aus dem Header),
  Guiding-Kameras mit eigener Liste und Vorschlag aus `GUIDECAM`/PHD2, Smart-Teleskope mit einem Klick,
  Warnung für Sessions ohne Rig, Rig im Katalog und auf der Session-Seite.
- Session-Seite: Filter mit Lights und Flats, Karte „WBPP und Kalibrierung“ – welche Master WBPP verwendet
  hat (auch Kalibrierdaten außerhalb des Archivs); F/D/B und „Lights ohne Flats“ berücksichtigen das.
- Downloads: Session als ZIP (Auswahl, gestreamt), Finals als ZIP, einzelne Versionen; „Im Finder öffnen“
  über `ARCHIVE_URL`; mit Login nur nach Anmeldung (`DOWNLOAD_PUBLIC`).
- Versionen im Vollbild mit Zoom und Blättern; `Notizen.md` in Session- und Zielordnern.
- Einheitliche Karten auf der Session-Seite; Kachel „Kalibriert“ im Katalog entfernt.
- Rigs: Flattener/Reducer/Extender optional (ein Rig für beide Brennweiten, Paare zusammenfassen),
  Gruppierung nach Optik mit Summen, Duplizieren.
- Brennweite aus Plate-Solve mit der Pixelgröße der Kamera korrigiert (ASIAIR mit falscher Pixelgröße,
  z. B. Canon 7D Mark II: 792 → 756 mm) – für Lights und die Kalibrierbilder derselben Nacht.
- Das Fehlerband eines fehlgeschlagenen Indexlaufs verschwindet, solange ein neuerer Lauf aktiv ist.
- Videos (MP4, MOV, M4V, WebM) als Versionen: im Katalog und in der Vollbild-Ansicht abspielbar.
- JPG/PNG/TIFF in Lights-, Flats-, Darks- und Bias-Ordnern zählen als Einzelbilder (EXIF, z. B. DWARF-3-Burst);
  Warnung, wenn ein Ordner sie mit FITS/RAW mischt.
- Sessions-Seite mit Filtern: Suche, Jahr, Rig, Filter und Zustand (Logs mit Fehlern, ungestackt, ohne
  Flats/Darks, ohne Log …), Anzahl und Belichtung der Auswahl.
- Rig-Foto nur noch im Formular „Rig bearbeiten“; beim Duplizieren wird es übernommen. Rig-Bild auch unter
  Ausrüstung; Aktionen unten auf der Karte. Statistik in der Navigation unter Sessions.

- Beschriftungen: SVG-Overlays in Finals-Ordnern werden im Vollbild über das passende Final gelegt
  (gleicher Name oder gleiche Pixelgröße), Hinweis bei SVGs ohne passendes Final;
  `scripts/copy_overlays.sh` kopiert die Overlays der Galerie ins Archiv.
- Katalog: Filter nach Archiv (bei mehreren Archiven), Sortierreihenfolge umkehrbar, Titelbild per Stern;
  Filter und Sortierung bleiben beim Verlassen erhalten, „Zurücksetzen“ leert auch die Suche.
- Session-Seite: Filter mit Balken, Filter ohne Lights (nur Flats) ausgeblendet.
- Sternmessung: der Indexer vermisst jedes FITS-Light (Sterne, HFR, FWHM, Exzentrizität, Hintergrund);
  Verlauf über die Nacht auf der Session-Seite, zusammen mit den Subframe-Werten aus WBPP-Logs;
  FWHM-Spalte in den Sessions; Hinweis auf auffällige Lights (Wolken, Seeing/Fokus, Nachführung).
- Nachtverlauf auf der Session-Seite (Karte „Sternmessung und Nachtverlauf“): Sternmessung, WBPP, SAD,
  PHD2, Nachtprotokoll, Höhe, Temperatur und Fokus auf einer Zeitachse mit gemeinsamem Fadenkreuz;
  Verlauf über alle Sessions unter Statistik.
- Guiding-RMS pro Light aus PHD2 (auch als Grund für „auffällig“), Bewertung jedes Lights gegen Session bzw.
  Rig (Median + MAD, gut/normal/beobachten/verwerfen), Session-Einsichten, AstroBin-CSV pro Session und Ziel,
  Seite „Analyse“ mit Streudiagramm, Trendlinie und Gruppenvergleich.
- Session-Seite: Analyse als eigene Karte, Optik-Diagnose nur mit SAD-Daten; Statistik-Links als Karten;
  Analyse nach Session filterbar. Dateilisten der SAD-Ordner schreibt der Indexer vorab (Seite lädt schnell).
- Statische Dateien mit Versionszusatz: nach einem Update lädt der Browser neues CSS/JS.
- `scripts/copy_gallery_notes.sh`: Bildbeschreibungen der Website-Galerie als `Notizen.md` ins Archiv.

## 1.0.0 – 2026-11-26

Erste nummerierte Version.

- Ziele, Sessions und Datensätze aus Ordnerstruktur und FITS-/XISF-/RAW-Headern
  (`<Archiv>/<Ziel>/<Session>/…`), Katalog mit OpenNGC-Daten und Bildfeld.
- Mehrere Archive (`ARCHIVES`), Ziele werden archivübergreifend zusammengeführt.
- Auswertung von PHD2-, ASIAIR-/N.I.N.A.-Logs (Airgus), WBPP-Läufen und StarAberrationDiagnostics.
- Rigs mit Nutzungsstatistik; Session-Übersicht mit Log-, PHD2-, WBPP- und SAD-Status.
- Prüfungen der Ablage und Header, darunter:
  - doppelte Lights und Kalibrierdaten (je einmal gemeldet, Teilkopien zusammengefasst),
  - Dateien, deren Inhalt nicht zur Endung passt (z. B. FITS mit Endung `.raf`),
  - Lights, deren Header (`OBJECT`, `RA`/`DEC`) nicht zum Ziel des Ordners passt,
  - Meldungen lassen sich quittieren.
- `Finals` darf jedes Format enthalten; schlechte SAD-Werte sind Hinweise.
- Tägliche Sicherung der Datenbank (`BACKUP_KEEP`).
- Live-Aktualisierung der Seiten nach einem Indexlauf, Fehleranzeige bei fehlgeschlagenem Lauf.
- Docker-Image für amd64/arm64 auf ghcr.io; Versionen über Git-Tags `vX.Y.Z`.
