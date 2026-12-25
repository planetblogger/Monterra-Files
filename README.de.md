# Monterra Files

> **English:** [README.md](README.md)

Der Dateimanager der **Monterra**-Familie für Linux Mint / Cinnamon: schwebende Seitenleiste, fünf Ansichten und die Funktionen, die du von Nemo kennst. Farben, Fensterknöpfe und Symbole kommen aus dem aktiven Theme, hell wie dunkel und in jeder Akzentfarbe.

![Monterra Files](previews/monterra-files.jpg)

| Fünf Ansichten | Galerie und Schnellvorschau |
|---|---|
| ![Fünf Ansichten](previews/five-views.jpg) | ![Galerie und Schnellvorschau](previews/gallery-preview.jpg) |
| **Zwei Bereiche** | **Transparenz mit Unschärfe** |
| ![Zwei Bereiche](previews/two-panes.jpg) | ![Transparenz mit Unschärfe](previews/transparency.jpg) |

## Installation

```bash
bash install.sh
```

Kein Passwort nötig, alles liegt in deinem Benutzerordner. Im Fenster wählst du, ob Monterra Files der Standard-Dateimanager wird. Nemo bleibt installiert und zeichnet weiter den Schreibtisch.

- Im Terminal: `bash install.sh --text --yes --default=yes|no --lang=de|en|es`
- Entfernen: im selben Fenster oder `bash install.sh --remove`. Danach ist Nemo wieder Standard.

Benötigt `python3-gi python3-gi-cairo gir1.2-gtk-3.0`. Entpacken und Komprimieren übernimmt `file-roller`.

## Funktionen

- **Ansichten:** Symbole, Liste mit aufklappbaren Ordnern, Kompakt, Spalten, Galerie. Gruppieren, sortieren, Größe per Strg+Mausrad; jeder Ordner merkt sich seine Ansicht.
- **Transparenz** für Seitenleiste, Dateibereich und Menüs, getrennt einstellbar; was dahinter liegt, erscheint unscharf (Einstellungen → Ansicht). Unter Wayland übernimmt das die mitinstallierte Cinnamon-Erweiterung „Monterra Files Blur“.
- **Zwei Bereiche (F3), Tabs, Ordnerbaum, Pfadleiste, Infobereich.**
- **Schnellvorschau mit der Leertaste:** Bilder, Text, PDF, Musik und Videos.
- **Dateien:** Kopieren und Verschieben mit Fortschritt, Pause und Warteschlange, Zusammenführen von Ordnern, Rückgängig und Wiederholen, Papierkorb mit Wiederherstellen, viele Dateien auf einmal umbenennen.
- **Suche** nach Name, Inhalt, Art und Datum, auch mit regulären Ausdrücken.
- **Nemo-Aktionen, Nemo-Skripte und Vorlagen** erscheinen im Kontextmenü, Lesezeichen und markierte Dateien sind gemeinsam.
- **Laufwerke und Server:** einhängen, auswerfen, formatieren; SFTP, Samba, FTP, WebDAV, NFS.
- **Tags, Ordnerfarben, Embleme, eigene Symbole, Zugriffsrechte, Prüfsummen, als Administrator öffnen.**

## Grenzen

- Nemo-Erweiterungen (Programmbibliotheken und nemo-python) lassen sich nicht laden. Entpacken, Ordnerfarben und Prüfsummen sind eingebaut; für andere gibt es „Gehe zu → In Nemo öffnen“.
- Den Schreibtisch mit seinen Symbolen verwaltet weiterhin Nemo.
- Ersetzte Dateien stellt „Rückgängig“ nicht wieder her.

## Tests

`python3 tests/test_ops.py` (Datei-Operationen), `dbus-run-session -- python3 tests/test_ui.py` und `… tests/test_functions.py` (Oberfläche, alle Funktionen).

## Lizenz

GPL-3.0-or-later. Symbole der Oberfläche: [Phosphor](https://phosphoricons.com) (MIT). Entwickelt mit Unterstützung von KI.
