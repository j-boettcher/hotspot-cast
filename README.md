# MacTon

Überträgt den Ton des Mac live an einen HomePod, ein HomePod-Stereopaar oder andere
AirPlay-Lautsprecher (getestet nur mit einem Stereopaar aus HomePod 2).

Das AirPlay von macOS scheitert, wenn die HomePods an der Internetfreigabe des Mac
hängen: Die Zeitsynchronisation (PTP) unterstützt die Schnittstelle `bridge100` nicht
(`kAPSNetworkClockError_TimelineIDMismatch`). MacTon umgeht das mit einem eigenen Sender.

## Aufbau (Ordner `airplay-test`)

| Datei | Aufgabe |
|---|---|
| `aufnahme/Menueleiste.swift` | Symbol in der Menüleiste mit Ein/Aus und Lautstärke, startet `macton.py` |
| `aufnahme/Aufnahme.swift` | greift den Systemton ab und schickt ihn an einen lokalen Socket |
| `macton.py` | puffert den Ton und sendet ihn per pyatv an beide Boxen, je einen Kanal, synchron |
| `aufnahme/icon.swift` | zeichnet das App-Icon `MacTon.icns` |
| `MacTon.app` | die fertige App, erzeugt von `aufnahme/bauen.sh` |
| `MacTon.command` | Start im Terminal, mit Pegelanzeige (Diagnose) |
| `test_puffer.py` | Tests für Puffer, Uhrendrift und Gleichlauf, ohne Hardware |
| `senden.py`, `testton.wav` | einzelne Datei an eine Box senden (Diagnose) |

## Einrichten

Benötigt macOS 14.4 oder neuer, Python 3.12 und die Xcode Command Line Tools.

    cd airplay-test
    python3.12 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    ./aufnahme/bauen.sh

Beim ersten Einschalten fragt macOS nach der Systemaudio-Aufnahme und eventuell nach
dem Zugriff aufs lokale Netzwerk, nach jedem Neubau der App unter Umständen erneut.
Wird der Projektordner verschoben, die App neu bauen.

## Benutzen

`MacTon.app` öffnen, auf das Lautsprecher-Symbol in der Menüleiste klicken und
einschalten. Dabei als Ausgabe am Mac die **iMac-Lautsprecher** lassen,
nicht den HomePod wählen. Protokoll: `macton.log`.

Wohin der Ton geht, steht im Menü unter „Ausgabe“. Bei einem Stereopaar lassen sich dort
auch links und rechts tauschen. Geräte, die eine Kopplung oder ein Passwort verlangen,
erscheinen nicht.
