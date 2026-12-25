"""HotspotCast: streams the Mac's audio live to a HomePod, a stereo pair or another AirPlay speaker.

Works around macOS's own AirPlay, whose clock synchronisation fails when the speakers are
connected through Internet Sharing (bridge100). Press Ctrl-C to quit.
"""
import argparse, array, asyncio, json, logging, logging.handlers, os, subprocess, sys, tempfile, time
from pathlib import Path

import pyatv
from pyatv.const import PairingRequirement, Protocol
from pyatv.interface import MediaMetadata
from pyatv.protocols import raop
from pyatv.protocols.raop import timing
from pyatv.protocols.raop.audio_source import AudioSource
from pyatv.protocols.raop.protocols import StreamContext
from pyatv.protocols.raop.stream_client import AudioProtocol, ControlClient, StreamClient
from pyatv.settings import MrpTunnel
from pyatv.storage.memory_storage import MemoryStorage
from pyatv.support.rtsp import RtspSession

ROOT = Path(__file__).resolve().parent
LOG_DIR = ROOT  # ~/Library/Logs/HotspotCast when started by the app
RATE, FRAME_SIZE = 44100, 4  # Hz, bytes per stereo frame
PACKET_FRAMES = 352
LATENCY_MS = 750  # from sending to playing: time to resend packets lost on Wi-Fi
QUIET = 8  # samples up to this level count as silence (about -72 dB)
SEARCH_FOR = 600  # s until the app gives up searching for the speakers
SEARCH_PAUSE = 3  # s between two searches while waiting
GOODBYE = 1  # s for a speaker to confirm the end of the stream
PAUSE_AFTER = 300  # s of silence until the speakers are released
APP_MODE = False  # started by the menu bar app: report events as JSON lines
log = logging.getLogger("hotspotcast")


class HotspotCastError(Exception):
    """Error with a code that the app translates into the user's language."""

    def __init__(self, code: str, text: str):
        super().__init__(text)
        self.code = code


def report(event: str, text: str, **details) -> None:
    """Tell the app or the terminal what is going on."""
    if APP_MODE:
        print(json.dumps({"event": event, "text": text, **details}), flush=True)
    else:  # overwrite the level meter line
        print(("\r\033[K" if sys.stdout.isatty() else "") + text, flush=True)


def is_silent(data: bytes) -> bool:
    samples = array.array("h", data)
    return max(samples, default=0) <= QUIET and min(samples, default=0) >= -QUIET


def stretch(data: bytes, target: int) -> bytes:
    """Resample a block of audio to `target` frames by linear interpolation."""
    src = array.array("h", data)
    n = len(src) // 2
    out = array.array("h", bytes(target * FRAME_SIZE))
    step = (n - 1) / (target - 1)
    for i in range(target):
        pos = i * step
        k = min(int(pos), n - 2)
        a = pos - k
        for c in (0, 1):
            out[2 * i + c] = round(src[2 * k + c] * (1 - a) + src[2 * k + 2 + c] * a)
    return out.tobytes()


class LiveAudio:
    """Buffers live audio and compensates for drift between capture and sender clocks.

    Always returns data (silence if need be), because an empty block ends pyatv's stream.
    """

    def __init__(self, buffer_ms: int = 250):
        self.buffer = bytearray()
        self.normal = self.target = RATE * buffer_ms // 1000
        self.average = float(self.target)
        self.running = False
        self.gaps = self.corrections = self.dropped = 0
        self.level = [0, 0]  # left, right
        self.streaming = False
        self.received = 0
        self.clock = time.monotonic
        self.last_sound = self.clock()
        self.heard = False  # any sound so far
        self.waiting = False  # paused, waiting for sound
        self.onset = None  # when the current sound started, while waiting
        self.keep = False  # play from the start of the sound instead of skipping to the latest audio
        self.sound = asyncio.Event()

    def feed(self, data: bytes) -> None:
        self.received += len(data) // FRAME_SIZE
        now, silent = self.clock(), is_silent(data)
        if self.waiting:
            self._wait_for_lasting_sound(now, silent)
        if not silent:
            self.last_sound, self.heard = now, True
        if self.waiting and self.onset is None:
            return
        self.buffer += data
        filled = len(self.buffer) // FRAME_SIZE
        limit = 10 * RATE if self.keep or self.waiting else self.target * 4
        if filled > limit:  # far behind: do not let the delay grow
            excess = filled - self.target
            del self.buffer[: excess * FRAME_SIZE]
            self.dropped += excess
            self.average = float(self.target)

    def _wait_for_lasting_sound(self, now: float, silent: bool) -> None:
        """Continue after 1 s of sound, so that a short alert does not occupy the speakers."""
        if self.onset is not None and now - self.last_sound > 0.5:
            self.onset = None
            self.buffer.clear()
        if silent:
            return
        if self.onset is None:
            self.onset = now
        elif now - self.onset >= 1:
            self.waiting, self.keep = False, True
            self.sound.set()

    def silent_for(self) -> float:
        return self.clock() - self.last_sound

    async def wait_for_silence(self, seconds: float) -> None:
        # Without any sound so far, the permission may be missing: keep showing that
        while not seconds or not self.heard or self.silent_for() < seconds:
            await asyncio.sleep(1)

    async def wait_for_sound(self) -> None:
        self.sound.clear()
        self.clear()
        self.onset, self.waiting = None, True
        try:
            await self.sound.wait()
        finally:
            self.waiting = False

    def clear(self) -> None:
        self.running = False
        self.target = self.normal
        if not self.keep:
            self.buffer.clear()

    def _catch_up(self, nframes: int) -> None:
        """After continuing, the delay is longer. Shorten it by skipping silence."""
        size = nframes * FRAME_SIZE
        while self.target > self.normal and len(self.buffer) >= size + self.normal * FRAME_SIZE \
                and is_silent(self.buffer[:size]):
            del self.buffer[:size]
            self.target = max(self.normal, self.target - nframes)
            self.average = max(self.normal, self.average - nframes)

    async def readframes(self, nframes: int) -> bytes:
        filled = len(self.buffer) // FRAME_SIZE
        if not self.running:
            if filled < self.target:
                return bytes(nframes * FRAME_SIZE)
            if self.keep:
                self.keep, self.target = False, filled
            # Drop audio that piled up while connecting instead of slowly catching up
            del self.buffer[: (filled - self.target) * FRAME_SIZE]
            filled = self.target
            self.running, self.average = True, float(filled)
        if self.target > self.normal:
            self._catch_up(nframes)
            filled = len(self.buffer) // FRAME_SIZE
        self.average += (filled - self.average) * 0.005
        # At most one frame per block (0.3 %): makes up for clock drift inaudibly
        take = nframes
        if self.average > self.target * 1.2:
            take += 1
        elif self.average < self.target * 0.8:
            take -= 1
        if filled < take:
            self.gaps += 1
            self.running = False
            return bytes(nframes * FRAME_SIZE)
        block = bytes(self.buffer[: take * FRAME_SIZE])
        del self.buffer[: take * FRAME_SIZE]
        if take != nframes:
            self.corrections += 1
            block = stretch(block, nframes)
        samples = array.array("h", block)
        for c in (0, 1):
            self.level[c] = max(self.level[c], max(samples[c::2]), -min(samples[c::2]))
        samples.byteswap()  # AirPlay expects big endian
        return samples.tobytes()


class Timeline:
    """Assigns exactly one piece of audio to every point in time.

    Every speaker has its own connection that starts slightly earlier or later. Because all
    of them fill the same point in time with the same audio, they still play in sync.
    """

    HISTORY = 5 * RATE

    def __init__(self, audio: LiveAudio):
        self.audio = audio
        self.reset()

    def reset(self) -> None:
        self.audio.clear()
        self.start = None
        self.data = bytearray()
        self.speakers = self.active = 0

    def speaker_started(self) -> None:
        self.active += 1
        if self.active == self.speakers:
            self.audio.streaming = True
            report("playing", "All speakers connected")

    async def read(self, position: int, count: int) -> bytes:
        if self.start is None:
            self.start = position
        while (end := self.start + len(self.data) // FRAME_SIZE) < position + count:
            if position - end > self.HISTORY:  # e.g. after sleep: jump instead of catching up
                self.start, self.data = position, bytearray()
            self.data += await self.audio.readframes(PACKET_FRAMES)
        excess = len(self.data) // FRAME_SIZE - self.HISTORY
        if excess > 0:
            del self.data[: excess * FRAME_SIZE]
            self.start += excess
        missing = min(max(self.start - position, 0), count)  # before the start: silence
        offset = (position + missing - self.start) * FRAME_SIZE
        return bytes(missing * FRAME_SIZE) + bytes(
            self.data[offset : offset + (count - missing) * FRAME_SIZE])


class SpeakerAudio(AudioSource):
    """Audio for one speaker: left only (0), right only (1) or stereo (None)."""

    def __init__(self, timeline: Timeline, channel: int | None):
        self.timeline, self.channel = timeline, channel
        self.context = None  # set by _send_audio
        self.started = False
        self.error = None  # network error that ended the stream, set by _stream_data

    async def readframes(self, nframes: int) -> bytes:
        if not self.started:
            # Connecting took a while since the timestamps were set. Start at the current time,
            # or that while would be missing from the latency.
            self.started = True
            now = timing.ntp2ts(timing.ntp_now(), RATE)
            log.info("Channel %s: connecting took %d ms", self.channel,
                     (now - self.context.head_ts) * 1000 // RATE)
            self.context.head_ts = max(self.context.head_ts, now)
        block = await self.timeline.read(self.context.head_ts, nframes)
        if self.channel is None:
            return block
        samples = array.array("h", block)
        samples[1 - self.channel :: 2] = samples[self.channel :: 2]
        return samples.tobytes()

    async def get_metadata(self) -> MediaMetadata:
        return MediaMetadata(title="Mac Audio")

    sample_rate = property(lambda self: RATE)
    channels = property(lambda self: 2)
    sample_size = property(lambda self: 2)
    duration = property(lambda self: 0)


_original_open_source = raop.open_source
_original_send_audio = StreamClient.send_audio
_original_stream_data = StreamClient._stream_data
_original_error_received = AudioProtocol.error_received
_original_teardown = RtspSession.teardown
_original_reset = StreamContext.reset
_original_resend = ControlClient._retransmit_lost_packets


async def _open_source(source, *args):
    """pyatv only knows files and streams: pass a ready-made audio source through."""
    return source if isinstance(source, AudioSource) else await _original_open_source(source, *args)


async def _send_audio(self, source, *args, **kwargs):
    """Give the audio source access to the timestamps of its connection."""
    if isinstance(source, SpeakerAudio):
        source.context = self.context
        source.timeline.speaker_started()
    return await _original_send_audio(self, source, *args, **kwargs)


def _error_received(self, exc) -> None:
    self.error = exc
    _original_error_received(self, exc)


async def _stream_data(self, source, transport) -> None:
    """pyatv only logs a network error and then ends the stream as if the audio were over."""
    protocol = transport.get_protocol()  # no longer available once the transport is closed
    await _original_stream_data(self, source, transport)
    if isinstance(source, SpeakerAudio):
        source.error = getattr(protocol, "error", None)


async def _teardown(self, rtsp_session) -> None:
    """pyatv waits 10 s for the reply, which never comes when the network is gone, and its
    error would hide the one that ended the stream."""
    try:
        await asyncio.wait_for(_original_teardown(self, rtsp_session), GOODBYE)
    except Exception as e:
        log.info("Speaker did not confirm the end of the stream: %r", e)


def _reset(self) -> None:
    """pyatv always uses a latency of 1.5 s."""
    _original_reset(self)
    self.latency = LATENCY_MS * RATE // 1000


class Resent:
    """Statistics on packets that a speaker did not receive and requested again."""
    packets = 0
    oldest_ms = 0
    late = 0  # requested so late that the replacement probably misses its time


def _resend(self, request, addr) -> None:
    age = (self.context.rtpseq - request.lost_seqno) % 2**16 * PACKET_FRAMES * 1000 // RATE
    Resent.packets += request.lost_packets
    Resent.oldest_ms = max(Resent.oldest_ms, age)
    if age > LATENCY_MS - 50:
        Resent.late += request.lost_packets
    _original_resend(self, request, addr)


StreamContext.reset = _reset
ControlClient._retransmit_lost_packets = _resend
raop.open_source = _open_source
StreamClient.send_audio = _send_audio
StreamClient._stream_data = _stream_data
AudioProtocol.error_received = _error_received
RtspSession.teardown = _teardown


def group_devices(devices) -> dict[str, list]:
    """Usable outputs by name. A stereo pair is one entry with two devices."""
    groups = {}
    for device in devices:
        airplay, service = device.get_service(Protocol.AirPlay), device.get_service(Protocol.RAOP)
        # Devices that need pairing or a password (Macs, some Apple TVs) are not supported
        if not airplay or not service or service.pairing != PairingRequirement.NotNeeded \
                or service.requires_password or airplay.requires_password:
            continue
        p = airplay.properties
        if p.get("tsid") and p.get("gpn"):
            groups.setdefault((p["gpn"], p["tsid"]), []).append(device)
        else:
            groups.setdefault((device.name, device.identifier), []).append(device)
    outputs = {}
    for (name, _), speakers in sorted(groups.items(), key=lambda g: g[0]):
        unique, n = name, 2
        while unique in outputs:
            unique, n = f"{name} ({n})", n + 1
        # The network does not reveal which speaker is on the left: fixed order, see --swap
        outputs[unique] = sorted(speakers, key=lambda d: d.identifier or "", reverse=True)
    return outputs


async def scan() -> dict[str, list]:
    return group_devices(await pyatv.scan(asyncio.get_running_loop(), timeout=4))


async def list_outputs() -> dict[str, list]:
    """Like scan(), but repeats an empty scan: replies get lost on Wi-Fi."""
    for _ in range(3):
        if outputs := await scan():
            return outputs
    return {}


async def find_speakers(args) -> list:
    """Return [(device, channel)]: two entries for a stereo pair, else one with channel None."""
    outputs = await scan()
    if args.name is None and len(outputs) == 1:
        args.name = next(iter(outputs))
    if args.name is None and outputs:
        raise HotspotCastError("no_target", "Several outputs found, choose one with --name: "
                          + ", ".join(outputs))
    speakers = outputs.get(args.name, [])
    if len(speakers) == 2:
        # The pair does not reliably activate its partner itself: feed both individually
        return list(zip(speakers, (1, 0) if args.swap else (0, 1)))
    if speakers and speakers[0].get_service(Protocol.AirPlay).properties.get("tsm") == "2":
        raise HotspotCastError("pair_incomplete", f'Only one speaker of the stereo pair "{args.name}" is reachable')
    return [(device, None) for device in speakers[:1]]


class Volume:
    """Common volume of all connected speakers, adjustable while streaming."""

    def __init__(self, value: float | None):
        self.value = value
        self.connected = set()
        self.changed = asyncio.Event()

    def set(self, value: float) -> None:
        self.value = min(100.0, max(0.0, value))
        self.changed.set()

    async def distribute(self) -> None:
        while True:  # when the slider moves quickly, only send the latest value
            await self.changed.wait()
            self.changed.clear()
            for result in await asyncio.gather(
                    *(atv.audio.set_volume(self.value) for atv in self.connected),
                    return_exceptions=True):
                if isinstance(result, Exception):
                    log.warning("Volume not set: %r", result)
            await asyncio.sleep(0.1)


async def read_commands(volume: Volume, wake: asyncio.Event, main_task: asyncio.Task) -> None:
    """Commands from the app on stdin. The sender quits when the app closes the pipe."""
    reader = asyncio.StreamReader()
    await asyncio.get_running_loop().connect_read_pipe(
        lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)
    while line := await reader.readline():
        words = line.decode(errors="replace").split()
        try:
            if words[:1] == ["log"]:
                log.info("App: %s", " ".join(words[1:])[:500])
            elif len(words) == 2 and words[0] == "volume":
                volume.set(float(words[1]))
            elif words == ["wake"]:
                wake.set()
        except ValueError:
            log.warning("Unknown command: %r", line)
    main_task.cancel()


async def stream_to(device, source: SpeakerAudio, volume: Volume) -> None:
    storage = MemoryStorage()
    settings = await storage.get_settings(device)
    settings.protocols.airplay.mrp_tunnel = MrpTunnel.Disable
    atv = await pyatv.connect(device, asyncio.get_running_loop(),
                              protocol=Protocol.RAOP, storage=storage)
    try:
        if volume.value is not None:
            await atv.audio.set_volume(volume.value)
        volume.connected.add(atv)
        side = {0: "left", 1: "right", None: "stereo"}[source.channel]
        report("info", f'Streaming to "{device.name}" ({device.address}, {side})')
        await atv.stream.stream_file(source, metadata=await source.get_metadata())
        raise ConnectionError(f"Connection to {device.address} ended"
                              + (f": {source.error}" if source.error else "")) from source.error
    finally:
        volume.connected.discard(atv)
        await asyncio.gather(*atv.close(), return_exceptions=True)


async def stream(timeline: Timeline, args, volume: Volume, speakers: list) -> None:
    """Stream until the connection fails. Fills `speakers` if it is empty."""
    speakers[:] = speakers or await find_speakers(args)
    if not speakers:
        raise HotspotCastError("not_found", f'"{args.name}" not found on the network')
    timeline.reset()
    timeline.speakers = len(speakers)
    try:
        async with asyncio.TaskGroup() as group:  # if one speaker fails, stop the other as well
            for device, channel in speakers:
                group.create_task(stream_to(device, SpeakerAudio(timeline, channel), volume))
    except ExceptionGroup as e:
        raise e.exceptions[0]


async def keep_streaming(timeline: Timeline, args, volume: Volume, speakers: list, end: asyncio.Task,
                         wake: asyncio.Event) -> None:
    """Stream until `end` is done. Reconnects after errors and after the Mac was asleep (`wake`),
    and pauses while the Mac is silent."""
    audio = timeline.audio

    async def first_of(*tasks) -> None:
        try:
            await asyncio.wait({*tasks, end}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            error[:] = [t.exception() for t in tasks if t.done() and t.exception()]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    error = []
    while True:
        await first_of(asyncio.create_task(stream(timeline, args, volume, speakers)),
                       asyncio.create_task(audio.wait_for_silence(args.pause_after)),
                       asyncio.create_task(wake.wait()))
        audio.streaming = audio.keep = False
        if end.done():
            return
        if error or wake.is_set():
            reason = error[0] if error else "the Mac was asleep"
            log.warning("Streaming interrupted: %s", reason, exc_info=error[0] if error else None)
            wake.clear()
            speakers.clear()  # search again
            # While nothing is playing, do not take the speakers back from another device
            if not (args.pause_after and audio.heard and audio.silent_for() > 10):
                report("interrupted", f"Interrupted: {reason}. Retrying in 3 s ...")
                await asyncio.sleep(3)
                continue
        log.info("Paused after %d s of silence", audio.silent_for())
        report("paused", "Paused, continues when audio plays")
        await first_of(asyncio.create_task(audio.wait_for_sound()))
        if end.done():
            return
        if wake.is_set():
            wake.clear()
            speakers.clear()
        log.info("Sound again, connecting")
        report("connecting", "Connecting ...")


async def monitor(audio: LiveAudio) -> None:
    """Show the level meter, warn about silence and write statistics to the log."""
    seconds, silent, warned = 0, 0, False
    while True:
        await asyncio.sleep(1)
        seconds += 1
        (left, right), audio.level = audio.level, [0, 0]
        silent = 0 if left or right or not audio.streaming else silent + 1
        if warned and (left or right):
            warned = False
            report("playing", "Audio is back")
        if silent == 20:
            warned = True
            report("silence", "Note: only silence for 20 s. If audio is playing, check the permission:\n"
                   "System Settings > Privacy & Security > Screen & System Audio Recording")
        if sys.stdout.isatty() and audio.streaming:
            l, r = ("#" * min(15, round(15 * (p / 32768) ** 0.5)) for p in (left, right))
            print(f"\r\033[KLeft [{l:<15}]  Right [{r:<15}]  Gaps {audio.gaps}", end="", flush=True)
        if seconds % 10 == 0:
            log.info("t=%ds buffer=%dms average=%dms gaps=%d corrections=%d dropped=%d level=%d/%d received=%d "
                     "resent=%d oldest=%dms late=%d",
                     seconds, len(audio.buffer) // FRAME_SIZE * 1000 // RATE, audio.average * 1000 / RATE,
                     audio.gaps, audio.corrections, audio.dropped, left, right, audio.received,
                     Resent.packets, Resent.oldest_ms, Resent.late)


async def wait_for_speakers(args) -> list:
    """Find the speakers first, so that the Mac is not muted for nothing.

    The app keeps searching: after a restart, the Mac is often ready before the speakers."""
    started, attempts = time.monotonic(), 0
    while True:
        error = HotspotCastError("not_found", f'"{args.name}" not found on the network' if args.name
                                 else "No AirPlay speakers found")
        try:
            if speakers := await find_speakers(args):
                if attempts:
                    log.info("Speakers found after %d s", time.monotonic() - started)
                return speakers
        except HotspotCastError as e:
            if e.code != "pair_incomplete":
                raise
            error = e
        except OSError as e:  # no network yet
            log.warning("Search failed: %r", e)
        attempts += 1
        waited = time.monotonic() - started
        if waited > SEARCH_FOR if APP_MODE else attempts >= 3:
            raise error
        # One scan may simply have missed a speaker, and macOS may be asking for network access
        if attempts >= 3 and (error.code == "pair_incomplete" or waited > SEARCH_FOR / 10):
            report("waiting", f"Waiting: {error}", code=error.code)
            await asyncio.sleep(SEARCH_PAUSE)
        else:
            report("searching", "Searching for speakers ...")


async def main(args) -> None:
    audio = LiveAudio(args.buffer)
    timeline = Timeline(audio)
    volume = Volume(args.volume)
    connected, finished, wake = asyncio.Event(), asyncio.Event(), asyncio.Event()
    speakers = []

    async def receive(reader, writer):
        connected.set()
        try:
            rest = b""
            while data := await reader.read(65536):
                data = rest + data
                n = len(data) // FRAME_SIZE * FRAME_SIZE
                rest = data[n:]
                audio.feed(data[:n])
        finally:
            finished.set()
            writer.close()

    with tempfile.TemporaryDirectory(prefix="hotspotcast-") as tmp:
        path = os.path.join(tmp, "s")
        server = await asyncio.start_unix_server(receive, path)
        capture_log = LOG_DIR / "capture.log"
        tasks = [asyncio.create_task(volume.distribute())]
        if APP_MODE:
            tasks.append(asyncio.create_task(read_commands(volume, wake, asyncio.current_task())))
        try:
            if args.probe is None:
                speakers = await wait_for_speakers(args)
            if APP_MODE:
                report("socket", path)  # the app captures the audio itself
            else:
                print("Press Ctrl-C to quit.", flush=True)
                capture_log.write_text("")
                subprocess.run(["open", "-n", "-g", "--stderr", str(capture_log), str(ROOT / "HotspotCast.app"),
                                "--args", path] + (["--local"] if args.local else [])
                               + (["--exclude=" + args.exclude] if args.exclude else []), check=True)
            try:
                await asyncio.wait_for(connected.wait(), 15)
            except asyncio.TimeoutError:
                raise HotspotCastError("capture", "Audio capture does not start"
                                  + ("" if APP_MODE else ": " + capture_log.read_text()))
            end = asyncio.create_task(finished.wait())
            tasks.append(end)
            if args.probe is not None:
                peak, started = 0, time.monotonic()
                before = audio.received
                for _ in range(round(args.probe * 10)):
                    await asyncio.sleep(0.1)
                    samples = array.array("h", bytes(audio.buffer))
                    peak = max(peak, max(samples, default=0), -min(samples, default=0))
                    audio.buffer.clear()
                seconds, captured = time.monotonic() - started, (audio.received - before) / RATE
                print(f"Captured {captured:.2f} s of audio in {seconds:.2f} s, peak level {peak}")
                return
            tasks.append(asyncio.create_task(monitor(audio)))
            await keep_streaming(timeline, args, volume, speakers, end, wake)
            if APP_MODE:  # when switched off, the app closes the capture first and then stdin
                await asyncio.sleep(1)
            raise HotspotCastError("capture", "Audio capture ended"
                              + ("" if APP_MODE else ": " + capture_log.read_text()))
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            server.close()  # closes the connection, whereupon the capture process quits


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--name", help="name of the output, see --list (default: the only one found)")
    parser.add_argument("--list", action="store_true", help="show the outputs found")
    parser.add_argument("--swap", action="store_true", help="swap left and right")
    parser.add_argument("--volume", type=float, help="0-100, unchanged by default")
    parser.add_argument("--local", action="store_true", help="also play the audio on the Mac")
    parser.add_argument("--exclude", metavar="IDS", help="apps that keep playing on the Mac: bundle IDs, "
                        "separated by commas (systemsoundserverd = alert sounds)")
    parser.add_argument("--buffer", type=int, default=250, help="buffer in ms")
    parser.add_argument("--latency", type=int, default=LATENCY_MS, help="time from sending to playing in ms")
    parser.add_argument("--pause-after", type=float, default=PAUSE_AFTER, metavar="SEC",
                        help="release the speakers after this much silence, 0 = never")
    parser.add_argument("--probe", type=float, metavar="SEC", help="only test the capture, send nothing")
    parser.add_argument("--app", action="store_true", help=argparse.SUPPRESS)
    arguments = parser.parse_args()
    APP_MODE = arguments.app
    LATENCY_MS = arguments.latency
    if arguments.list:
        for output, members in asyncio.run(list_outputs()).items():
            print(json.dumps({"name": output, "pair": len(members) == 2}) if APP_MODE else
                  output + (" (stereo pair)" if len(members) == 2 else ""))
        sys.exit()
    if APP_MODE:
        LOG_DIR = Path.home() / "Library/Logs/HotspotCast"
        LOG_DIR.mkdir(parents=True, exist_ok=True)
    # Earlier sessions stay in the log, so that problems can still be examined after a restart
    logging.basicConfig(handlers=[logging.handlers.RotatingFileHandler(
                            LOG_DIR / "hotspotcast.log", maxBytes=2_000_000, backupCount=3)],
                        level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    log.info("Started: %s", " ".join(sys.argv[1:]))
    try:
        asyncio.run(main(arguments))
    except (KeyboardInterrupt, asyncio.CancelledError):
        report("end", "Stopped.")
    except Exception as error:
        log.exception("Aborted")
        report("error", f"Error: {error}", code=getattr(error, "code", "other"), detail=str(error))
        sys.exit(1)
