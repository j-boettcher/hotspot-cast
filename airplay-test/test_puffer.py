"""Simuliert Uhrendrift und Aussetzer ohne Hardware."""
import array, asyncio, math
from macton import LiveTon, Zeitachse, BoxTon, dehne, RATE, RAHMEN
from types import SimpleNamespace

async def drift(ppm, sek=3600):
    t = LiveTon(); block = bytes(array.array("h", [1000] * 1024)); zufluss = 0.0
    for i in range(sek * RATE // 352):
        zufluss += 352 * (1 + ppm / 1e6)
        while zufluss >= 512:
            t.fuettere(block); zufluss -= 512
        d = await t.readframes(352); assert len(d) == 352 * RAHMEN
    ms = len(t.puffer) / RAHMEN / RATE * 1000
    print(f"{ppm:+5d} ppm, 1 h: Puffer {ms:.0f} ms, Lücken {t.luecken}, verworfen {t.verworfen}, Korrekturen {t.korrekturen}")
    assert t.luecken == 0 and t.verworfen == 0 and 150 < ms < 350

async def rest():
    t = LiveTon(); assert await t.readframes(352) == bytes(1408)          # Stille vor dem Start
    t.fuettere(array.array("h", [1, 2] * t.soll).tobytes())
    assert (await t.readframes(352))[:4] == b"\0\1\0\2"                    # Kanäle, big endian
    t.fuettere(bytes(RATE * 4 * RAHMEN)); assert len(t.puffer) // RAHMEN <= t.soll  # Überlauf begrenzt
    t.puffer.clear(); assert len(await t.readframes(352)) == 1408 and t.luecken == 1  # Aussetzer
    s = array.array("h", [v for i in range(353) for v in (round(9000 * math.sin(i / 16)), -5)])
    d = array.array("h", dehne(s.tobytes(), 352)); assert len(d) == 704
    assert set(d[1::2]) == {-5} and d[0] == s[0] and d[702] == s[704]
    print("Grundfunktionen ok")

async def synchron():
    """Zwei Verbindungen mit versetztem Start müssen zum selben Zeitpunkt denselben Ton liefern."""
    ton = LiveTon(); achse = Zeitachse(ton); n = 0; bild = {0: {}, 1: {}}
    a, b = BoxTon(achse, 0), BoxTon(achse, 1)
    a.context, b.context = SimpleNamespace(head_ts=10**11 + 777), SimpleNamespace(head_ts=10**11)
    for runde in range(2000):
        ton.fuettere(array.array("h", [v for i in range(n, n + 352) for v in (i % 30000, -(i % 30000))]).tobytes()); n += 352
        for q in (a, b) if runde % 3 else (b, a):
            w = array.array("h", await q.readframes(352)); w.byteswap()
            assert w[0::2] == w[1::2]                                      # beide Lautsprecherkanäle gleich
            bild[q.kanal].update(zip(range(q.context.head_ts, q.context.head_ts + 352), w[0::2]))
            q.context.head_ts += 352
    gemeinsam = bild[0].keys() & bild[1].keys()
    assert len(gemeinsam) > 690000 and all(bild[0][t] == -bild[1][t] for t in gemeinsam)
    assert max(bild[0].values()) == 29999 and ton.luecken == 0
    print("Zwei Boxen synchron ok")

def gruppen():
    """Geräteliste: Paar zusammenfassen, Gekoppeltes und Passwortgeschütztes weglassen."""
    from pyatv.const import PairingRequirement as P
    from macton import gruppiere
    def g(name, id, pairing=P.NotNeeded, pw=False, **p):
        d = SimpleNamespace(pairing=pairing, requires_password=pw, properties=p)
        return SimpleNamespace(name=name, identifier=id, get_service=lambda _: d)
    r = gruppiere([g("Wohnzimmer", "52", gpn="Wohnzimmer", tsid="X"), g("Wohnzimmer (2)", "8E", gpn="Wohnzimmer", tsid="X"),
                   g("Küche", "1"), g("Küche", "2"), g("iMac", "3", P.Unsupported), g("Bad", "4", pw=True)])
    assert {k: [b.identifier for b in v] for k, v in r.items()} == {"Küche": ["1"], "Küche (2)": ["2"], "Wohnzimmer": ["8E", "52"]}
    assert gruppiere([]) == {}
    print("Geräteliste ok")

def fall(p): asyncio.run(drift(p, 1200 if p == 0 else 3600))

if __name__ == "__main__":
    from concurrent.futures import ProcessPoolExecutor
    asyncio.run(rest())
    asyncio.run(synchron())
    gruppen()
    with ProcessPoolExecutor(3) as pool:
        list(pool.map(fall, (-300, 0, 300)))
