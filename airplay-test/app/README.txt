HotspotCast                                         (Deutsche Anleitung weiter unten)
===========
Streams your Mac's audio live to a HomePod, a HomePod stereo pair or another AirPlay
speaker. Useful when macOS's own AirPlay fails, for example because the speakers are
connected through the Mac's Internet Sharing.

Requires macOS 14.4 or later. "AppleSilicon" is for Macs with an M chip, "Intel" for
older Macs (see Apple menu > About This Mac).

Install
1. Drag HotspotCast to the Applications folder and open it.
2. macOS says that it cannot verify the app, because it is not notarized by Apple.
   Only open it if you trust the person who gave it to you:
   System Settings > Privacy & Security > at the bottom "Open Anyway".
3. A speaker icon appears at the top right in the menu bar.

Use
1. Click the icon and turn on the switch. macOS asks for access to the local network
   and to system audio recording. Allow both. Nothing is stored.
2. If you have several speakers, choose one under "Output".
3. Keep the Mac's own speakers selected as its sound output.
   The Mac is muted while HotspotCast is streaming.

Good to know
- The audio is delayed by about 2 seconds: good for music, unsuitable for videos.
- Left and right are the wrong way round: Output > "Swap Left and Right".
- Devices that need pairing or a password are not listed.
- Tested with a stereo pair of HomePod 2 and an iMac with M1.
  The Intel version has been built but not tested yet.
- Log file in case of problems: ~/Library/Logs/HotspotCast/hotspotcast.log

Contains Python, pyatv and other free libraries. Their licenses are inside the app
under Contents/Resources/python/lib/python3.12.


DEUTSCH
=======
Überträgt den Ton deines Mac live an einen HomePod, ein HomePod-Stereopaar oder
andere AirPlay-Lautsprecher. Hilft vor allem, wenn das eingebaute AirPlay streikt,
zum Beispiel weil die Lautsprecher an der Internetfreigabe des Mac hängen.

Voraussetzung: macOS 14.4 oder neuer. "AppleSilicon" ist für Macs mit M-Chip,
"Intel" für ältere Macs (siehe Apple-Menü > Über diesen Mac).

Installieren
1. HotspotCast in den Ordner "Programme" ziehen und öffnen.
2. macOS meldet, dass es die App nicht überprüfen kann, denn sie ist nicht von Apple
   beglaubigt. Öffne sie nur, wenn du der Person vertraust, von der du sie hast:
   Systemeinstellungen > Datenschutz & Sicherheit > ganz unten "Dennoch öffnen".
3. In der Menüleiste oben rechts erscheint ein Lautsprecher-Symbol.

Benutzen
1. Symbol anklicken und den Schalter einschalten. macOS fragt nach dem lokalen
   Netzwerk und der Systemaudioaufnahme, beides erlauben. Es wird nichts gespeichert.
2. Bei mehreren Lautsprechern unter "Ausgabe" das Ziel wählen.
3. Als Tonausgabe des Mac die eigenen Lautsprecher eingestellt lassen.
   Der Mac ist stumm, solange HotspotCast überträgt.

Gut zu wissen
- Der Ton kommt etwa 2 Sekunden verzögert: gut für Musik, ungeeignet für Videos.
- Links und rechts sind vertauscht: Ausgabe > "Links und rechts tauschen".
- Geräte, die eine Kopplung oder ein Passwort verlangen, erscheinen nicht.
- Getestet mit einem Stereopaar aus HomePod 2 und einem iMac mit M1.
  Die Intel-Version ist gebaut, aber noch nicht getestet.
- Protokoll bei Problemen: ~/Library/Logs/HotspotCast/hotspotcast.log
