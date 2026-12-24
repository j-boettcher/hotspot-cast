"""MacTon: überträgt den Ton des Mac live an ein HomePod-(Stereo-)Paar.

Umgeht das AirPlay von macOS, das über die Internetfreigabe (bridge100) an der
Zeitsynchronisation scheitert. Beenden mit Ctrl-C.
"""
import argparse, array, asyncio, logging, os, subprocess, sys, tempfile
from pathlib import Path

import pyatv
from pyatv.const import Protocol
from pyatv.interface import MediaMetadata
from pyatv.protocols import raop
from pyatv.protocols.raop.audio_source import AudioSource
from pyatv.protocols.raop.stream_client import StreamClient
from pyatv.settings import MrpTunnel
from pyatv.storage.memory_storage import MemoryStorage

ORDNER = Path(__file__).resolve().parent
RATE, RAHMEN = 44100, 4  # Hz, Bytes je Stereo-Abtastwert
log = logging.getLogger("macton")


def melde(text: str) -> None:
    """Meldung ausgeben und dabei die Pegelzeile überschreiben."""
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
    return await _send_audio_original(self, source, *args, **kwargs)


StreamClient.send_audio = _send_audio


async def finde(args) -> list:
    """Liefert [(Gerät, Kanal)]: zwei Einträge beim Stereopaar, sonst einen mit Kanal None."""
    loop = asyncio.get_running_loop()
    geraete = await pyatv.scan(loop, timeout=4)
    boxen = []
    for g in geraete:
        dienst = g.get_service(Protocol.AirPlay)
        if dienst and g.get_service(Protocol.RAOP):
            boxen.append((g, dienst.properties))
    paar = [(g, p) for g, p in boxen if p.get("gpn") == args.name and p.get("tsid")]
    if len({p["tsid"] for _, p in paar}) == 1 and len(paar) == 2:
        # Das Paar aktiviert seinen Partner nicht zuverlässig selbst: beide einzeln beliefern
        paar.sort(key=lambda x: (str(x[0].address) == args.rechts, str(x[0].address)))
        kanaele = (1, 0) if args.tauschen else (0, 1)
        return [(g, k) for (g, _), k in zip(paar, kanaele)]
    if paar:
        raise RuntimeError(f"Vom Stereopaar „{args.name}“ ist nur eine Box erreichbar")
    return [(g, None) for g, _ in boxen if g.name == args.name][:1]


async def sende_an(geraet, quelle: BoxTon, lautstaerke) -> None:
    speicher = MemoryStorage()
    einst = await speicher.get_settings(geraet)
    einst.protocols.airplay.mrp_tunnel = MrpTunnel.Disable
    atv = await pyatv.connect(geraet, asyncio.get_running_loop(),
                              protocol=Protocol.RAOP, storage=speicher)
    try:
        if lautstaerke is not None:
            await atv.audio.set_volume(lautstaerke)
        seite = {0: "links", 1: "rechts", None: "Stereo"}[quelle.kanal]
        melde(f"Übertrage an „{geraet.name}“ ({geraet.address}, {seite})")
        quelle.achse.ton.sendet = True
        await atv.stream.stream_file(quelle, metadata=await quelle.get_metadata())
        raise RuntimeError(f"Verbindung von {geraet.address} beendet")
    finally:
        await asyncio.gather(*atv.close(), return_exceptions=True)


async def uebertrage(achse: Zeitachse, args) -> None:
    boxen = await finde(args)
    if not boxen:
        raise RuntimeError(f"„{args.name}“ nicht im Netz gefunden")
    achse.neu()
    try:
        async with asyncio.TaskGroup() as gruppe:  # fällt eine Box aus, endet auch die andere
            for geraet, kanal in boxen:
                gruppe.create_task(sende_an(geraet, BoxTon(achse, kanal), args.lautstaerke))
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
                  "Systemeinstellungen > Datenschutz & Sicherheit > Bildschirm- & Systemaudioaufnahme")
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
        applog = ORDNER / "aufnahme.log"
        applog.write_text("")
        befehl = ["open", "-n", "-g", "--stderr", str(applog), str(ORDNER / "aufnahme/MacTon.app"),
                  "--args", pfad] + (["--lokal"] if args.lokal else [])
        aufgaben = []
        try:
            if args.probe is None:
                # Erst den HomePod suchen, damit der Mac nicht umsonst stumm wird
                if not await finde(args):
                    sys.exit(f"„{args.name}“ nicht im Netz gefunden")
                print("Beenden mit Ctrl-C.", flush=True)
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
                senden = asyncio.create_task(uebertrage(achse, args))
                aufgaben.append(senden)
                await asyncio.wait({senden, ende}, return_when=asyncio.FIRST_COMPLETED)
                if ende.done():
                    sys.exit("\nAufnahme wurde beendet: " + applog.read_text())
                log.warning("Übertragung unterbrochen", exc_info=senden.exception())
                ton.sendet = False
                melde(f"Unterbrochen: {senden.exception()}. Neuer Versuch in 3 s ...")
                aufgaben.remove(senden)
                await asyncio.sleep(3)
        finally:
            for a in aufgaben:
                a.cancel()
            await asyncio.gather(*aufgaben, return_exceptions=True)
            server.close()  # schließt die Verbindung, MacTon.app beendet sich dann selbst


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--name", default="Wohnzimmer", help="Name des HomePod oder Paars")
    p.add_argument("--rechts", default="192.168.2.8", metavar="IP", help="Adresse der rechten Box")
    p.add_argument("--tauschen", action="store_true", help="links und rechts vertauschen")
    p.add_argument("--lautstaerke", type=float, help="0-100, sonst unverändert")
    p.add_argument("--lokal", action="store_true", help="Ton auch auf dem Mac ausgeben")
    p.add_argument("--puffer", type=int, default=250, help="Puffer in ms")
    p.add_argument("--probe", type=float, metavar="SEK", help="nur die Aufnahme testen, nichts senden")
    a = p.parse_args()
    logging.basicConfig(filename=ORDNER / "macton.log", filemode="w", level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    try:
        asyncio.run(main(a))
    except KeyboardInterrupt:
        print("\nBeendet.")
