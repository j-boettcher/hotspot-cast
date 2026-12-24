"""MacTon: überträgt den Ton des Mac live an ein HomePod-(Stereo-)Paar.

Umgeht das AirPlay von macOS, das über die Internetfreigabe (bridge100) an der
Zeitsynchronisation scheitert. Beenden mit Ctrl-C.
"""
import argparse, array, asyncio, json, logging, os, subprocess, sys, tempfile
from pathlib import Path

import pyatv
from pyatv.const import PairingRequirement, Protocol
from pyatv.interface import MediaMetadata
from pyatv.protocols import raop
from pyatv.protocols.raop.audio_source import AudioSource
from pyatv.protocols.raop.stream_client import StreamClient
from pyatv.settings import MrpTunnel
from pyatv.storage.memory_storage import MemoryStorage

ORDNER = Path(__file__).resolve().parent
PROTOKOLL = ORDNER  # in der App: ~/Library/Logs/MacTon
RATE, RAHMEN = 44100, 4  # Hz, Bytes je Stereo-Abtastwert
log = logging.getLogger("macton")


APP = False  # von der Menüleisten-App gestartet: Meldungen als JSON-Zeilen


def melde(text: str, art: str = "info") -> None:
    """Meldung ausgeben und dabei die Pegelzeile überschreiben."""
    if APP:
        print(json.dumps({"art": art, "text": text}), flush=True)
        return
    print(("\r\033[K" if sys.stdout.isatty() else "") + text, flush=True)


def dehne(daten: bytes, ziel: int) -> bytes:
    """Tonblock per linearer Interpolation auf `ziel` Abtastwerte bringen."""
    ein = array.array("h", daten)
    n = len(ein) // 2
    aus = array.array("h", bytes(ziel * RAHMEN))
    schritt = (n - 1) / (ziel - 1)
    for i in range(ziel):
        pos = i * schritt
        k = min(int(pos), n - 2)
        a = pos - k
        for c in (0, 1):
            aus[2 * i + c] = round(ein[2 * k + c] * (1 - a) + ein[2 * k + 2 + c] * a)
    return aus.tobytes()


class LiveTon:
    """Puffert den laufenden Ton und gleicht die Uhren von Aufnahme und Sender aus.

    Liefert immer Daten (notfalls Stille), denn ein leerer Block beendet pyatvs Stream.
    """

    def __init__(self, puffer_ms: int = 250):
        self.puffer = bytearray()
        self.soll = RATE * puffer_ms // 1000
        self.mittel = float(self.soll)
        self.laeuft = False
        self.luecken = self.korrekturen = self.verworfen = 0
        self.pegel = [0, 0]  # links, rechts
        self.sendet = False
        self.empfangen = 0

    def fuettere(self, daten: bytes) -> None:
        self.puffer += daten
        self.empfangen += len(daten) // RAHMEN
        voll = len(self.puffer) // RAHMEN
        if voll > self.soll * 4:  # weit zurückgefallen: Verzögerung nicht anwachsen lassen
            weg = voll - self.soll
            del self.puffer[: weg * RAHMEN]
            self.verworfen += weg
            self.mittel = float(self.soll)

    def leeren(self) -> None:
        self.puffer.clear()
        self.laeuft = False

    async def readframes(self, nframes: int) -> bytes:
        voll = len(self.puffer) // RAHMEN
        if not self.laeuft:
            if voll < self.soll:
                return bytes(nframes * RAHMEN)
            # Beim Verbinden angesammelten Ton verwerfen, statt ihn langsam aufzuholen
            del self.puffer[: (voll - self.soll) * RAHMEN]
            voll = self.soll
            self.laeuft, self.mittel = True, float(voll)
        self.mittel += (voll - self.mittel) * 0.005
        # Höchstens 1 Abtastwert je Block (0,3 %): gleicht Uhrendrift unhörbar aus
        nimm = nframes
        if self.mittel > self.soll * 1.2:
            nimm += 1
        elif self.mittel < self.soll * 0.8:
            nimm -= 1
        if voll < nimm:
            self.luecken += 1
            self.laeuft = False
            return bytes(nframes * RAHMEN)
        block = bytes(self.puffer[: nimm * RAHMEN])
        del self.puffer[: nimm * RAHMEN]
        if nimm != nframes:
            self.korrekturen += 1
            block = dehne(block, nframes)
        werte = array.array("h", block)
        for k in (0, 1):
            self.pegel[k] = max(self.pegel[k], max(werte[k::2]), -min(werte[k::2]))
        werte.byteswap()  # AirPlay erwartet big endian
        return werte.tobytes()


class Zeitachse:
    """Ordnet jedem Zeitpunkt genau einen Tonabschnitt zu.

    Jeder HomePod hat eine eigene Verbindung, die etwas früher oder später beginnt. Weil alle
    denselben Zeitpunkt mit demselben Ton füllen, spielen die Boxen trotzdem synchron.
    """

    VERLAUF = 5 * RATE

    def __init__(self, ton: LiveTon):
        self.ton = ton
        self.neu()

    def neu(self) -> None:
        self.ton.leeren()
        self.anfang = None
        self.daten = bytearray()
        self.boxen = self.aktiv = 0

    def box_spielt(self) -> None:
        self.aktiv += 1
        if self.aktiv == self.boxen:
            self.ton.sendet = True
            melde("Alle Boxen verbunden", "spielt")

    async def lies(self, ab: int, anzahl: int) -> bytes:
        if self.anfang is None:
            self.anfang = ab
        while (ende := self.anfang + len(self.daten) // RAHMEN) < ab + anzahl:
            if ab - ende > self.VERLAUF:  # z. B. nach dem Ruhezustand: Sprung statt Aufholen
                self.anfang, self.daten = ab, bytearray()
            self.daten += await self.ton.readframes(352)
        zuviel = len(self.daten) // RAHMEN - self.VERLAUF
        if zuviel > 0:
            del self.daten[: zuviel * RAHMEN]
            self.anfang += zuviel
        fehlt = min(max(self.anfang - ab, 0), anzahl)  # vor Beginn der Achse: Stille
        von = (ab + fehlt - self.anfang) * RAHMEN
        return bytes(fehlt * RAHMEN) + bytes(self.daten[von : von + (anzahl - fehlt) * RAHMEN])


class BoxTon(AudioSource):
    """Ton für einen HomePod: nur links (0), nur rechts (1) oder Stereo (None)."""

    def __init__(self, achse: Zeitachse, kanal: int | None):
        self.achse, self.kanal = achse, kanal
        self.context = None  # setzt _send_audio

    async def readframes(self, nframes: int) -> bytes:
        block = await self.achse.lies(self.context.head_ts, nframes)
        if self.kanal is None:
            return block
        werte = array.array("h", block)
        werte[1 - self.kanal :: 2] = werte[self.kanal :: 2]
        return werte.tobytes()

    async def get_metadata(self) -> MediaMetadata:
        return MediaMetadata(title="Mac-Ton")

    sample_rate = property(lambda self: RATE)
    channels = property(lambda self: 2)
    sample_size = property(lambda self: 2)
    duration = property(lambda self: 0)


_open_source = raop.open_source


async def _oeffne(quelle, *args):
    """pyatv kennt nur Dateien und Streams, eine fertige Tonquelle durchreichen."""
    return quelle if isinstance(quelle, AudioSource) else await _open_source(quelle, *args)


raop.open_source = _oeffne
_send_audio_original = StreamClient.send_audio


async def _send_audio(self, source, *args, **kwargs):
    """Der Tonquelle die Zeitstempel ihrer Verbindung bekannt machen."""
    source.context = self.context
    if isinstance(source, BoxTon):
        source.achse.box_spielt()
    return await _send_audio_original(self, source, *args, **kwargs)


StreamClient.send_audio = _send_audio


def gruppiere(geraete) -> dict[str, list]:
    """Nutzbare Ausgaben nach Namen. Ein Stereopaar ist ein Eintrag mit zwei Geräten."""
    ziele = {}
    for g in geraete:
        airplay, dienst = g.get_service(Protocol.AirPlay), g.get_service(Protocol.RAOP)
        # Geräte mit Kopplung oder Passwort (Macs, manche Apple TV) werden nicht unterstützt
        if not airplay or not dienst or dienst.pairing != PairingRequirement.NotNeeded \
                or dienst.requires_password or airplay.requires_password:
            continue
        p = airplay.properties
        if p.get("tsid") and p.get("gpn"):
            ziele.setdefault((p["gpn"], p["tsid"]), []).append(g)
        else:
            ziele.setdefault((g.name, g.identifier), []).append(g)
    ergebnis = {}
    for (name, _), boxen in sorted(ziele.items(), key=lambda z: z[0]):
        eindeutig, n = name, 2
        while eindeutig in ergebnis:
            eindeutig, n = f"{name} ({n})", n + 1
        # Welche Box links steht, verrät das Netz nicht: feste Reihenfolge, per --tauschen umkehrbar
        ergebnis[eindeutig] = sorted(boxen, key=lambda g: g.identifier or "", reverse=True)
    return ergebnis


async def suche() -> dict[str, list]:
    return gruppiere(await pyatv.scan(asyncio.get_running_loop(), timeout=4))


async def liste() -> dict[str, list]:
    """Wie suche(), wiederholt aber einen leeren Suchlauf: Im WLAN gehen Antworten verloren."""
    for _ in range(3):
        if ziele := await suche():
            return ziele
    return {}


async def finde(args) -> list:
    """Liefert [(Gerät, Kanal)]: zwei Einträge beim Stereopaar, sonst einen mit Kanal None."""
    boxen = (await suche()).get(args.name, [])
    if len(boxen) == 2:
        # Das Paar aktiviert seinen Partner nicht zuverlässig selbst: beide einzeln beliefern
        return list(zip(boxen, (1, 0) if args.tauschen else (0, 1)))
    if boxen and (boxen[0].get_service(Protocol.AirPlay).properties.get("tsm") == "2"):
        raise RuntimeError(f"Vom Stereopaar „{args.name}“ ist nur eine Box erreichbar")
    return [(g, None) for g in boxen[:1]]


class Lautstaerke:
    """Gemeinsame Lautstärke aller verbundenen Boxen, im laufenden Betrieb änderbar."""

    def __init__(self, wert: float | None):
        self.wert = wert
        self.verbunden = set()
        self.neu = asyncio.Event()

    def setze(self, wert: float) -> None:
        self.wert = min(100.0, max(0.0, wert))
        self.neu.set()

    async def verteile(self) -> None:
        while True:  # schnelle Reglerbewegungen: immer nur den neuesten Wert senden
            await self.neu.wait()
            self.neu.clear()
            for f in await asyncio.gather(*(a.audio.set_volume(self.wert) for a in self.verbunden),
                                          return_exceptions=True):
                if isinstance(f, Exception):
                    log.warning("Lautstärke nicht gesetzt: %r", f)
            await asyncio.sleep(0.1)


async def befehle(laut: Lautstaerke, haupt: asyncio.Task) -> None:
    """Befehle der App von stdin. Schließt die App die Leitung, beendet sich der Sender."""
    leser = asyncio.StreamReader()
    await asyncio.get_running_loop().connect_read_pipe(
        lambda: asyncio.StreamReaderProtocol(leser), sys.stdin)
    while zeile := await leser.readline():
        wort = zeile.decode().split()
        try:
            if len(wort) == 2 and wort[0] == "lautstaerke":
                laut.setze(float(wort[1]))
        except ValueError:
            log.warning("Unbekannter Befehl: %r", zeile)
    haupt.cancel()


async def sende_an(geraet, quelle: BoxTon, laut: Lautstaerke) -> None:
    speicher = MemoryStorage()
    einst = await speicher.get_settings(geraet)
    einst.protocols.airplay.mrp_tunnel = MrpTunnel.Disable
    atv = await pyatv.connect(geraet, asyncio.get_running_loop(),
                              protocol=Protocol.RAOP, storage=speicher)
    try:
        if laut.wert is not None:
            await atv.audio.set_volume(laut.wert)
        laut.verbunden.add(atv)
        seite = {0: "links", 1: "rechts", None: "Stereo"}[quelle.kanal]
        melde(f"Übertrage an „{geraet.name}“ ({geraet.address}, {seite})")
        await atv.stream.stream_file(quelle, metadata=await quelle.get_metadata())
        raise RuntimeError(f"Verbindung von {geraet.address} beendet")
    finally:
        laut.verbunden.discard(atv)
        await asyncio.gather(*atv.close(), return_exceptions=True)


async def uebertrage(achse: Zeitachse, args, laut: Lautstaerke, boxen=None) -> None:
    boxen = boxen or await finde(args)
    if not boxen:
        raise RuntimeError(f"„{args.name}“ nicht im Netz gefunden")
    achse.neu()
    achse.boxen = len(boxen)
    try:
        async with asyncio.TaskGroup() as gruppe:  # fällt eine Box aus, endet auch die andere
            for geraet, kanal in boxen:
                gruppe.create_task(sende_an(geraet, BoxTon(achse, kanal), laut))
    except ExceptionGroup as g:
        raise g.exceptions[0]


async def anzeige(ton: LiveTon) -> None:
    sek, stumm, gewarnt = 0, 0, False
    while True:
        await asyncio.sleep(1)
        sek += 1
        (links, rechts), ton.pegel = ton.pegel, [0, 0]
        stumm = 0 if links or rechts else stumm + 1
        if stumm == 20 and not gewarnt:
            gewarnt = True
            melde("Hinweis: Seit 20 s kommt nur Stille an. Läuft Ton? Sonst Berechtigung prüfen:\n"
                  "Systemeinstellungen > Datenschutz & Sicherheit > Bildschirm- & Systemaudioaufnahme", "stille")
        if sys.stdout.isatty() and ton.sendet:
            l, r = ("#" * min(15, round(15 * (p / 32768) ** 0.5)) for p in (links, rechts))
            print(f"\r\033[KLinks [{l:<15}]  Rechts [{r:<15}]  Lücken {ton.luecken}", end="", flush=True)
        if sek % 10 == 0:
            log.info("t=%ds puffer=%dms mittel=%dms luecken=%d korrekturen=%d verworfen=%d pegel=%d/%d empfangen=%d",
                     sek, len(ton.puffer) // RAHMEN * 1000 // RATE, ton.mittel * 1000 / RATE,
                     ton.luecken, ton.korrekturen, ton.verworfen, links, rechts, ton.empfangen)


async def main(args) -> None:
    ton = LiveTon(args.puffer)
    achse = Zeitachse(ton)
    verbunden, beendet = asyncio.Event(), asyncio.Event()
    laut = Lautstaerke(args.lautstaerke)
    boxen = None

    async def empfange(leser, schreiber):
        verbunden.set()
        try:
            rest = b""
            while daten := await leser.read(65536):
                daten = rest + daten
                n = len(daten) // RAHMEN * RAHMEN
                rest = daten[n:]
                ton.fuettere(daten[:n])
        finally:
            beendet.set()
            schreiber.close()

    with tempfile.TemporaryDirectory(prefix="macton-") as tmp:
        pfad = os.path.join(tmp, "s")
        server = await asyncio.start_unix_server(empfange, pfad)
        applog = PROTOKOLL / "aufnahme.log"
        if not APP:
            applog.write_text("")
        befehl = ["open", "-n", "-g", "--stderr", str(applog), str(ORDNER / "MacTon.app"),
                  "--args", pfad] + (["--lokal"] if args.lokal else [])
        aufgaben = [asyncio.create_task(laut.verteile())]
        if APP:
            aufgaben.append(asyncio.create_task(befehle(laut, asyncio.current_task())))
        try:
            if args.probe is None:
                # Erst den HomePod suchen, damit der Mac nicht umsonst stumm wird
                # In der App länger suchen: macOS fragt evtl. erst nach dem Netzwerkzugriff
                versuche = 15 if APP else 2
                for n in range(versuche):
                    try:
                        if boxen := await finde(args):
                            break
                    except RuntimeError:  # eine Box kann einen Suchlauf auch nur verpasst haben
                        if n >= 2 or n == versuche - 1:
                            raise
                    melde("Suche HomePods", "suche")
                else:
                    raise RuntimeError(f"„{args.name}“ nicht gefunden. Lokales Netzwerk für MacTon erlaubt?"
                                       if APP else f"„{args.name}“ nicht im Netz gefunden")
                if not APP:
                    print("Beenden mit Ctrl-C.", flush=True)
            if APP:
                melde(pfad, "socket")  # die App nimmt selbst auf
            else:
                subprocess.run(befehl, check=True)
            try:
                await asyncio.wait_for(verbunden.wait(), 15)
            except asyncio.TimeoutError:
                sys.exit("Aufnahme startet nicht: " + applog.read_text())
            ende = asyncio.create_task(beendet.wait())
            aufgaben.append(ende)
            if args.probe is not None:
                hoechst = 0
                for _ in range(round(args.probe * 10)):
                    await asyncio.sleep(0.1)
                    w = array.array("h", bytes(ton.puffer))
                    hoechst = max(hoechst, max(w, default=0), -min(w, default=0))
                    ton.puffer.clear()
                print(f"Aufnahme: {ton.empfangen} Abtastwerte in {args.probe:g} s, Höchstpegel {hoechst}")
                return
            aufgaben.append(asyncio.create_task(anzeige(ton)))
            while True:
                senden = asyncio.create_task(uebertrage(achse, args, laut, boxen))
                boxen = None  # nach einem Abbruch neu suchen
                aufgaben.append(senden)
                await asyncio.wait({senden, ende}, return_when=asyncio.FIRST_COMPLETED)
                if ende.done():
                    sys.exit("\nAufnahme wurde beendet: " + applog.read_text())
                log.warning("Übertragung unterbrochen", exc_info=senden.exception())
                ton.sendet = False
                melde(f"Unterbrochen: {senden.exception()}. Neuer Versuch in 3 s ...", "unterbrochen")
                aufgaben.remove(senden)
                await asyncio.sleep(3)
        finally:
            for a in aufgaben:
                a.cancel()
            await asyncio.gather(*aufgaben, return_exceptions=True)
            server.close()  # schließt die Verbindung, MacTon.app beendet sich dann selbst


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--name", default="Wohnzimmer", help="Name der Ausgabe, siehe --liste")
    p.add_argument("--liste", action="store_true", help="gefundene Ausgaben anzeigen")
    p.add_argument("--tauschen", action="store_true", help="links und rechts vertauschen")
    p.add_argument("--lautstaerke", type=float, help="0-100, sonst unverändert")
    p.add_argument("--lokal", action="store_true", help="Ton auch auf dem Mac ausgeben")
    p.add_argument("--puffer", type=int, default=250, help="Puffer in ms")
    p.add_argument("--probe", type=float, metavar="SEK", help="nur die Aufnahme testen, nichts senden")
    p.add_argument("--app", action="store_true", help=argparse.SUPPRESS)
    a = p.parse_args()
    APP = a.app
    if a.liste:
        for name, boxen in asyncio.run(liste()).items():
            print(json.dumps({"name": name, "paar": len(boxen) == 2}) if APP else
                  name + (" (Stereopaar)" if len(boxen) == 2 else ""))
        sys.exit()
    if APP:
        PROTOKOLL = Path.home() / "Library/Logs/MacTon"
        PROTOKOLL.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=PROTOKOLL / "macton.log", filemode="w", level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    try:
        asyncio.run(main(a))
    except (KeyboardInterrupt, asyncio.CancelledError):
        melde("Beendet.", "ende")
    except Exception as f:
        log.exception("Abbruch")
        melde(f"Fehler: {f}", "fehler")
        sys.exit(1)
