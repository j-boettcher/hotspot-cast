"""Tests buffering, clock drift, sync and device grouping without any hardware."""
import array, asyncio, math
from concurrent.futures import ProcessPoolExecutor
from types import SimpleNamespace

from pyatv.const import PairingRequirement

import hotspotcast
from hotspotcast import FRAME_SIZE, RATE, LiveAudio, SpeakerAudio, Timeline, group_devices, stretch


async def drift(ppm, seconds=3600):
    audio = LiveAudio()
    block = bytes(array.array("h", [1000] * 1024))
    inflow = 0.0
    for _ in range(seconds * RATE // 352):
        inflow += 352 * (1 + ppm / 1e6)
        while inflow >= 512:
            audio.feed(block)
            inflow -= 512
        assert len(await audio.readframes(352)) == 352 * FRAME_SIZE
    ms = len(audio.buffer) / FRAME_SIZE / RATE * 1000
    print(f"{ppm:+5d} ppm, {seconds // 60} min: buffer {ms:.0f} ms, gaps {audio.gaps}, "
          f"dropped {audio.dropped}, corrections {audio.corrections}")
    assert audio.gaps == 0 and audio.dropped == 0 and 150 < ms < 350


async def basics():
    audio = LiveAudio()
    assert await audio.readframes(352) == bytes(1408)  # silence before the start
    audio.feed(array.array("h", [1, 2] * audio.target).tobytes())
    assert (await audio.readframes(352))[:4] == b"\0\1\0\2"  # channels, big endian
    audio.feed(bytes(RATE * 4 * FRAME_SIZE))
    assert len(audio.buffer) // FRAME_SIZE <= audio.target  # overflow is limited
    audio.buffer.clear()
    assert len(await audio.readframes(352)) == 1408 and audio.gaps == 1  # dropout
    src = array.array("h", [v for i in range(353) for v in (round(9000 * math.sin(i / 16)), -5)])
    out = array.array("h", stretch(src.tobytes(), 352))
    assert len(out) == 704 and set(out[1::2]) == {-5} and out[0] == src[0] and out[702] == src[704]
    print("Basics ok")


async def sync():
    """Two connections with offset starts must deliver the same audio at the same time."""
    audio = LiveAudio()
    timeline = Timeline(audio)
    n, heard = 0, {0: {}, 1: {}}
    a, b = SpeakerAudio(timeline, 0), SpeakerAudio(timeline, 1)
    a.context, b.context = SimpleNamespace(head_ts=10**11 + 777), SimpleNamespace(head_ts=10**11)
    for turn in range(2000):
        audio.feed(array.array("h", [v for i in range(n, n + 352) for v in (i % 30000, -(i % 30000))]).tobytes())
        n += 352
        for source in (a, b) if turn % 3 else (b, a):
            samples = array.array("h", await source.readframes(352))
            samples.byteswap()
            assert samples[0::2] == samples[1::2]  # one channel on both sides
            ts = source.context.head_ts
            heard[source.channel].update(zip(range(ts, ts + 352), samples[0::2]))
            source.context.head_ts += 352
    common = heard[0].keys() & heard[1].keys()
    assert len(common) > 690000 and all(heard[0][t] == -heard[1][t] for t in common)
    assert max(heard[0].values()) == 29999 and audio.gaps == 0
    print("Two speakers in sync ok")


def device(name, identifier, pairing=PairingRequirement.NotNeeded, password=False, **properties):
    service = SimpleNamespace(pairing=pairing, requires_password=password, properties=properties)
    return SimpleNamespace(name=name, identifier=identifier, get_service=lambda _: service)


def grouping():
    """Merge pairs, leave out devices that need pairing or a password."""
    outputs = group_devices([
        device("Living Room", "52", gpn="Living Room", tsid="X"),
        device("Living Room (2)", "8E", gpn="Living Room", tsid="X"),
        device("Kitchen", "1"), device("Kitchen", "2"),
        device("iMac", "3", PairingRequirement.Unsupported), device("Bath", "4", password=True)])
    assert {k: [d.identifier for d in v] for k, v in outputs.items()} == {
        "Kitchen": ["1"], "Kitchen (2)": ["2"], "Living Room": ["8E", "52"]}
    assert group_devices([]) == {}
    print("Grouping ok")


async def selection():
    """Choosing the output, swapping sides, incomplete pairs and empty scans."""
    pair = [device("L", "9", tsm="2"), device("R", "1", tsm="2")]
    single = [device("K", "5")]
    results = []

    async def fake_scan():
        return results.pop(0) if len(results) > 1 else results[0]

    async def find(name, *scans, swap=False):
        results[:] = scans
        return [(d.name, c) for d, c in await hotspotcast.find_speakers(SimpleNamespace(name=name, swap=swap))]

    async def code(name, *scans):
        try:
            await find(name, *scans)
        except hotspotcast.HotspotCastError as e:
            return e.code

    original, hotspotcast.scan = hotspotcast.scan, fake_scan
    try:
        assert await find("P", {"P": pair}) == [("L", 0), ("R", 1)]
        assert await find("P", {"P": pair}, swap=True) == [("L", 1), ("R", 0)]
        assert await find(None, {"K": single}) == [("K", None)]
        assert await find("X", {"K": single}) == []
        assert await code("P", {"P": pair[:1]}) == "pair_incomplete"
        assert await code(None, {"K": single, "P": pair}) == "no_target"
        results[:] = [{}, {}, {"K": single}]
        assert await hotspotcast.list_outputs() == {"K": single}
    finally:
        hotspotcast.scan = original
    print("Selection ok")


def run_drift(ppm):
    asyncio.run(drift(ppm, 1200 if ppm == 0 else 3600))


if __name__ == "__main__":
    asyncio.run(basics())
    asyncio.run(sync())
    grouping()
    asyncio.run(selection())
    with ProcessPoolExecutor(3) as pool:
        list(pool.map(run_drift, (-300, 0, 300)))
