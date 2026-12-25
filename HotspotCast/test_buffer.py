"""Tests buffering, clock drift, sync and device grouping without any hardware."""
import array, asyncio, errno, math, time
from concurrent.futures import ProcessPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pyatv
from pyatv.const import PairingRequirement
from pyatv.protocols.raop.protocols import StreamContext
from pyatv.protocols.raop.stream_client import StreamClient
from pyatv.support.rtsp import RtspSession

import hotspotcast
from hotspotcast import FRAME_SIZE, RATE, LiveAudio, SpeakerAudio, Timeline, group_devices, stretch


async def pausing():
    """Alerts do not end the pause. Lasting sound does, from its start, and the delay recovers."""
    audio, now = LiveAudio(), [0.0]
    audio.clock = lambda: now[0]

    def feed(value, seconds):
        for _ in range(round(seconds * 100)):
            now[0] += 0.01
            audio.feed(array.array("h", [value] * 882).tobytes())

    waiting = asyncio.create_task(audio.wait_for_sound())
    await asyncio.sleep(0)
    feed(0, 60)
    assert not audio.buffer
    feed(5000, 0.6)  # alert
    feed(0, 5)
    await asyncio.sleep(0)
    assert not waiting.done() and not audio.buffer
    feed(7000, 1.1)
    await waiting
    feed(7000, 1.5)  # while connecting
    audio.clear()  # Timeline.reset() on connecting
    samples = array.array("h", await audio.readframes(352))
    samples.byteswap()
    assert samples[0] == 7000 and 2500 < len(audio.buffer) / FRAME_SIZE / RATE * 1000 < 2620

    async def play(value, seconds):
        for _ in range(round(seconds * 100)):
            feed(value, 0.01)
            while len(audio.buffer) // FRAME_SIZE > audio.target:
                await audio.readframes(352)

    await play(7000, 20)
    assert audio.target > 2 * RATE  # nothing audible is skipped
    await play(0, 5)
    assert audio.target == audio.normal and len(audio.buffer) // FRAME_SIZE < audio.normal + 1000
    assert audio.gaps == 0 and audio.dropped == 0
    print("Pausing ok")


async def reconnecting():
    """The main loop with a simulated connection: silence, sound, error, sleep, end."""
    audio, events, connections = LiveAudio(), [], []
    timeline, wake, fail, finish = Timeline(audio), asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def fake_stream(timeline, args, volume, speakers):
        connections.append(list(speakers))
        speakers[:] = ["speaker"]
        await fail.wait()
        fail.clear()
        raise ConnectionError("lost")

    async def sound(seconds, value=9000):
        for _ in range(round(seconds * 50)):
            audio.feed(array.array("h", [value] * 1764).tobytes())
            await asyncio.sleep(0.02)

    originals = hotspotcast.stream, hotspotcast.report
    hotspotcast.stream, hotspotcast.report = fake_stream, lambda event, text, **_: events.append(event)
    try:
        end = asyncio.create_task(finish.wait())
        loop = asyncio.create_task(hotspotcast.keep_streaming(
            timeline, SimpleNamespace(pause_after=1.5), None, [], end, wake))
        await sound(0.5)
        await sound(3, 0)
        assert events == ["paused"] and len(connections) == 1, events
        await sound(1.5)
        assert events == ["paused", "connecting"] and connections[1] == ["speaker"], events
        fail.set()  # connection lost while playing: search again after 3 s
        await sound(3.5)
        assert events[2:] == ["interrupted"] and connections[2] == [], (events, connections)
        wake.set()  # the Mac was asleep
        await sound(3.5)
        assert events[3:] == ["interrupted"] and connections[3] == [] and not wake.is_set()
        finish.set()
        await asyncio.wait_for(loop, 1)
    finally:
        hotspotcast.stream, hotspotcast.report = originals
    print("Reconnecting ok")


async def searching():
    """After a restart: nothing, then only one speaker, then both. Later it gives up."""
    events = []
    names = "find_speakers", "report", "APP_MODE", "SEARCH_FOR", "SEARCH_PAUSE"
    originals = [getattr(hotspotcast, name) for name in names]

    async def run(results, app=True):
        events.clear()
        results = iter(results)

        async def fake_find(args):
            await asyncio.sleep(0.02)
            result = next(results)
            if isinstance(result, Exception):
                raise result
            return result

        for name, value in zip(names, (fake_find, lambda event, text, **more: events.append((event, more.get("code"))),
                                       app, 0.6, 0.01)):
            setattr(hotspotcast, name, value)
        try:
            return await hotspotcast.wait_for_speakers(SimpleNamespace(name="Pair"))
        except hotspotcast.HotspotCastError as e:
            return e.code

    single = hotspotcast.HotspotCastError("pair_incomplete", "one")
    try:
        assert await run([["a", "b"]]) == ["a", "b"] and not events
        assert await run([single, ["a", "b"]]) == ["a", "b"] and events == [("searching", None)]
        assert await run([[]] * 6 + [OSError("no network")] + [single] * 3 + [["a", "b"]]) == ["a", "b"]
        assert events[0] == ("searching", None) and events[-1] == ("waiting", "pair_incomplete")
        assert ("waiting", "not_found") in events
        assert await run([[]] * 100) == "not_found"
        assert await run([single] * 100) == "pair_incomplete"
        assert await run([hotspotcast.HotspotCastError("no_target", "choose")]) == "no_target"
        assert await run([[]] * 100, app=False) == "not_found" and len(events) == 2  # Terminal: 3 attempts
    finally:
        for name, value in zip(names, originals):
            setattr(hotspotcast, name, value)
    print("Searching ok")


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


async def network_loss():
    """The network disappears while streaming: reconnect soon and report the actual cause.

    Uses pyatv's real stream client. Only the speaker is simulated: it never replies to TEARDOWN."""
    loop, transports, closed = asyncio.get_running_loop(), [], []
    receiver, _ = await loop.create_datagram_endpoint(asyncio.DatagramProtocol, local_addr=("127.0.0.1", 0))

    async def nothing(*args, **kwargs):
        pass

    async def exchange(method, **kwargs):
        if method == "TEARDOWN":
            await asyncio.sleep(10)
            raise TimeoutError("no response to TEARDOWN")

    async def send_audio_packet(transport, header, audio):
        transports.append(transport)
        transport.sendto(header + audio)
        return context.rtpseq, b""

    rtsp = RtspSession(SimpleNamespace(remote_ip="127.0.0.1", local_ip="127.0.0.1"))
    rtsp.exchange = exchange
    context = StreamContext()
    context.server_port = receiver.get_extra_info("sockname")[1]
    client = StreamClient(rtsp, context, SimpleNamespace(
        start_feedback=nothing, send_audio_packet=send_audio_packet, teardown=lambda: closed.append("protocol")), None)
    client.control_client = SimpleNamespace(start=lambda address: None, close=lambda: closed.append("control"))
    client.timing_server = SimpleNamespace(close=lambda: closed.append("timing"))

    async def connect(*args, **kwargs):
        return Mock(stream=Mock(stream_file=lambda source, metadata: client.send_audio(source, metadata)), close=lambda: set())

    original, pyatv.connect = pyatv.connect, connect
    original_report, hotspotcast.report = hotspotcast.report, lambda *args, **details: None
    original_storage, hotspotcast.MemoryStorage = hotspotcast.MemoryStorage, lambda: SimpleNamespace(
        get_settings=lambda device: asyncio.sleep(0, SimpleNamespace(
            protocols=SimpleNamespace(airplay=SimpleNamespace()))))
    try:
        timeline = Timeline(LiveAudio())
        timeline.speakers = 1
        task = asyncio.create_task(hotspotcast.stream_to(
            SimpleNamespace(name="S", address="127.0.0.1"), SpeakerAudio(timeline, None), hotspotcast.Volume(None)))
        await asyncio.sleep(0.3)
        assert transports and not task.done()
        cause = OSError(errno.EADDRNOTAVAIL, "Can't assign requested address")
        lost = time.monotonic()
        transports[0].get_protocol().error_received(cause)
        error = (await asyncio.gather(task, return_exceptions=True))[0]
        seconds = time.monotonic() - lost
        assert isinstance(error, ConnectionError) and error.__cause__ is cause, repr(error)
        assert "Can't assign requested address" in str(error), error
        assert seconds < 2, seconds
        assert transports[0].is_closing() and {"protocol", "control", "timing"} <= set(closed), closed
    finally:
        pyatv.connect, hotspotcast.report = original, original_report
        hotspotcast.MemoryStorage = original_storage
        receiver.close()
    print(f"Network loss ok ({seconds:.1f} s)")


def run_drift(ppm):
    asyncio.run(drift(ppm, 1200 if ppm == 0 else 3600))


if __name__ == "__main__":
    asyncio.run(basics())
    asyncio.run(sync())
    asyncio.run(pausing())
    asyncio.run(reconnecting())
    asyncio.run(searching())
    asyncio.run(network_loss())
    grouping()
    asyncio.run(selection())
    with ProcessPoolExecutor(3) as pool:
        list(pool.map(run_drift, (-300, 0, 300)))
