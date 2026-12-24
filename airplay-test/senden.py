"""Sendet eine Audiodatei per pyatv an einen HomePod (umgeht das AirPlay von macOS).

Aufruf: .venv/bin/python senden.py <IP> <Datei> [Lautstärke 0-100] [auto|1|2]
"""
import asyncio, logging, sys, time
import pyatv
from pyatv.const import Protocol
from pyatv.settings import AirPlayVersion, MrpTunnel
from pyatv.storage.memory_storage import MemoryStorage

async def main(ip, datei, laut, version):
    loop = asyncio.get_running_loop()
    geraete = await pyatv.scan(loop, hosts=[ip], timeout=5)
    if not geraete:
        sys.exit(f"Kein Gerät unter {ip} gefunden")
    print("Gerät:", geraete[0].name, flush=True)
    # Fernsteuerkanal aus: Für die Tonausgabe unnötig und bricht beim HomePod ab
    speicher = MemoryStorage()
    einst = await speicher.get_settings(geraete[0])
    einst.protocols.airplay.mrp_tunnel = MrpTunnel.Disable
    einst.protocols.raop.protocol_version = AirPlayVersion(version)
    atv = await pyatv.connect(geraete[0], loop, protocol=Protocol.RAOP, storage=speicher)
    t = time.monotonic()
    try:
        await atv.audio.set_volume(laut)
        print("Sende ...", flush=True)
        await atv.stream.stream_file(datei)
        print(f"Vollständig gesendet nach {time.monotonic()-t:.1f} s", flush=True)
    except Exception as e:
        print(f"Abbruch nach {time.monotonic()-t:.1f} s: {type(e).__name__}: {e}", flush=True)
        raise SystemExit(1)
    finally:
        await asyncio.gather(*atv.close())

if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    logging.basicConfig(filename="senden.log", filemode="w", level=logging.DEBUG,
                        format="%(asctime)s %(name)s %(message)s")
    asyncio.run(main(sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 20.0,
                     sys.argv[4] if len(sys.argv) > 4 else "auto"))
