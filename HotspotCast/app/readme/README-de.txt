HotspotCast
===========

Überträgt den Ton deines Mac live an einen HomePod, ein HomePod-Stereopaar oder einen anderen AirPlay-Lautsprecher. Hilft vor allem, wenn das eingebaute AirPlay von macOS streikt, zum Beispiel weil die Lautsprecher an der Internetfreigabe des Mac hängen.

Voraussetzung: macOS 14.4 oder neuer. "AppleSilicon" ist für Macs mit M-Chip, "Intel" für ältere Macs (siehe Apple-Menü > Über diesen Mac).


INSTALLIEREN

1. HotspotCast in den Ordner "Programme" ziehen und öffnen.
2. macOS meldet, dass es die App nicht überprüfen kann, denn sie ist nicht von Apple beglaubigt. Öffne sie nur, wenn du der Quelle vertraust: Systemeinstellungen > Datenschutz & Sicherheit > ganz unten "Dennoch öffnen".
3. In der Menüleiste oben rechts erscheint ein Lautsprecher-Symbol.


BENUTZEN

1. Symbol anklicken und den Schalter einschalten. macOS fragt nach dem lokalen Netzwerk und der Aufnahme von Systemaudio, beides erlauben. Es wird nichts gespeichert.
2. Bei mehreren Lautsprechern unter "Ausgabe" das Ziel wählen.
3. Als Tonausgabe des Mac die eigenen Lautsprecher eingestellt lassen. Der Mac ist stumm, solange HotspotCast überträgt.


GUT ZU WISSEN

- Der Ton kommt etwa eine Sekunde verzögert: gut für Musik, ungeeignet für Videos.
- Aussetzer oder Knackser: Verzögerung > „Stabil“. Der Ton kommt dann knapp 2 Sekunden verzögert.
- Die Lautstärketasten des Mac regeln die Lautsprecher, solange HotspotCast überträgt. Danach bekommt der Mac seine eigene Lautstärke zurück.
- „Apps ausschließen“: Apps und Systemtöne mit Häkchen spielen auf dem Mac statt auf den Lautsprechern.
- Nach 5 Minuten Stille gibt HotspotCast die Lautsprecher frei. Läuft länger als eine Sekunde Ton, geht es weiter.
- Einmal am Tag fragt HotspotCast bei GitHub nach einer neueren Version und zeigt sie im Menü an. Installiert wird nichts von selbst. „Nach neuen Versionen suchen“ schaltet das ab.
- Links und rechts sind vertauscht: Ausgabe > "Links und rechts tauschen".
- Geräte, die eine Kopplung oder ein Passwort verlangen, erscheinen nicht.
- Getestet mit einem Stereopaar aus HomePod 2 und einem iMac mit M1. Die Intel-Version ist gebaut, aber noch nicht getestet.
- Protokoll bei Problemen: „Protokoll anzeigen“ im Menü (~/Library/Logs/HotspotCast/hotspotcast.log)
- Quellcode, neue Versionen und Fehlermeldungen: https://github.com/j-boettcher/hotspot-cast

HotspotCast ist freie Software unter der MIT-Lizenz (siehe LICENSE). Es enthält Python, pyatv und andere freie Bibliotheken. Deren Lizenzen liegen in der App unter Contents/Resources/python/lib/python3.12.
