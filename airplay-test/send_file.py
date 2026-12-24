"""Sends an audio file to one HomePod with pyatv (bypasses macOS's AirPlay).

Usage: .venv/bin/python send_file.py <IP> <file> [volume 0-100] [auto|1|2]
"""
import asyncio, logging, sys, time

import pyatv
from pyatv.const import Protocol
from pyatv.settings import AirPlayVersion, MrpTunnel
from pyatv.storage.memory_storage import MemoryStorage


async def main(ip, file, volume, version):
    loop = asyncio.get_running_loop()
    devices = await pyatv.scan(loop, hosts=[ip], timeout=5)
    if not devices:
        sys.exit(f"No device found at {ip}")
    print("Device:", devices[0].name, flush=True)
    # No remote control channel: not needed for audio, and it fails with HomePods
    storage = MemoryStorage()
    settings = await storage.get_settings(devices[0])
    settings.protocols.airplay.mrp_tunnel = MrpTunnel.Disable
    settings.protocols.raop.protocol_version = AirPlayVersion(version)
    atv = await pyatv.connect(devices[0], loop, protocol=Protocol.RAOP, storage=storage)
    start = time.monotonic()
    try:
        await atv.audio.set_volume(volume)
        print("Sending ...", flush=True)
        await atv.stream.stream_file(file)
        print(f"Sent completely after {time.monotonic() - start:.1f} s", flush=True)
    except Exception as e:
        print(f"Aborted after {time.monotonic() - start:.1f} s: {type(e).__name__}: {e}", flush=True)
        raise SystemExit(1)
    finally:
        await asyncio.gather(*atv.close())


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    logging.basicConfig(filename="send_file.log", filemode="w", level=logging.DEBUG,
                        format="%(asctime)s %(name)s %(message)s")
    asyncio.run(main(sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 20.0,
                     sys.argv[4] if len(sys.argv) > 4 else "auto"))
