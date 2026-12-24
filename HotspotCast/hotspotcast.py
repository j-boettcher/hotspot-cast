"""HotspotCast: streams the Mac's audio live to a HomePod, a stereo pair or another AirPlay speaker.

Works around macOS's own AirPlay, whose clock synchronisation fails when the speakers are
connected through Internet Sharing (bridge100). Press Ctrl-C to quit.
"""
import argparse, array, asyncio, json, logging, os, subprocess, sys, tempfile
from pathlib import Path

import pyatv
from pyatv.const import PairingRequirement, Protocol
from pyatv.interface import MediaMetadata
from pyatv.protocols import raop
from pyatv.protocols.raop import timing
from pyatv.protocols.raop.audio_source import AudioSource
from pyatv.protocols.raop.protocols import StreamContext
from pyatv.protocols.raop.stream_client import ControlClient, StreamClient
from pyatv.settings import MrpTunnel
from pyatv.storage.memory_storage import MemoryStorage

ROOT = Path(__file__).resolve().parent
LOG_DIR = ROOT  # ~/Library/Logs/HotspotCast when started by the app
RATE, FRAME_SIZE = 44100, 4  # Hz, bytes per stereo frame
PACKET_FRAMES = 352
LATENCY_MS = 500  # from sending to playing: time to resend packets lost on Wi-Fi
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
        self.target = RATE * buffer_ms // 1000
        self.average = float(self.target)
        self.running = False
        self.gaps = self.corrections = self.dropped = 0
        self.level = [0, 0]  # left, right
        self.streaming = False
        self.received = 0

    def feed(self, data: bytes) -> None:
        self.buffer += data
        self.received += len(data) // FRAME_SIZE
        filled = len(self.buffer) // FRAME_SIZE
        if filled > self.target * 4:  # far behind: do not let the delay grow
            excess = filled - self.target
            del self.buffer[: excess * FRAME_SIZE]
            self.dropped += excess
            self.average = float(self.target)

    def clear(self) -> None:
        self.buffer.clear()
        self.running = False

    async def readframes(self, nframes: int) -> bytes:
        filled = len(self.buffer) // FRAME_SIZE
        if not self.running:
            if filled < self.target:
                return bytes(nframes * FRAME_SIZE)
            # Drop audio that piled up while connecting instead of slowly catching up
            del self.buffer[: (filled - self.target) * FRAME_SIZE]
            filled = self.target
            self.running, self.average = True, float(filled)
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


def _reset(self) -> None:
    """pyatv always uses a latency of 1.5 s."""
    _original_reset(self)
    self.latency = LATENCY_MS * RATE // 1000


class Resent:
    """Statistics on packets that a speaker did not receive and requested again."""
    packets = 0
    oldest_ms = 0  # close to the latency means that they arrive too late


def _resend(self, request, addr) -> None:
    age = (self.context.rtpseq - request.lost_seqno) % 2**16 * PACKET_FRAMES * 1000 // RATE
    Resent.packets += request.lost_packets
    Resent.oldest_ms = max(Resent.oldest_ms, age)
    _original_resend(self, request, addr)


StreamContext.reset = _reset
ControlClient._retransmit_lost_packets = _resend
raop.open_source = _open_source
StreamClient.send_audio = _send_audio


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


async def read_commands(volume: Volume, main_task: asyncio.Task) -> None:
    """Commands from the app on stdin. The sender quits when the app closes the pipe."""
    reader = asyncio.StreamReader()
    await asyncio.get_running_loop().connect_read_pipe(
        lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)
    while line := await reader.readline():
        words = line.decode().split()
        try:
            if len(words) == 2 and words[0] == "volume":
                volume.set(float(words[1]))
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
        raise ConnectionError(f"Connection to {device.address} ended")
    finally:
        volume.connected.discard(atv)
        await asyncio.gather(*atv.close(), return_exceptions=True)


async def stream(timeline: Timeline, args, volume: Volume, speakers=None) -> None:
    speakers = speakers or await find_speakers(args)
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


async def monitor(audio: LiveAudio) -> None:
    """Show the level meter, warn about silence and write statistics to the log."""
    seconds, silent, warned = 0, 0, False
    while True:
        await asyncio.sleep(1)
        seconds += 1
        (left, right), audio.level = audio.level, [0, 0]
        silent = 0 if left or right else silent + 1
        if silent == 20 and not warned:
            warned = True
            report("silence", "Note: only silence for 20 s. If audio is playing, check the permission:\n"
                   "System Settings > Privacy & Security > Screen & System Audio Recording")
        if sys.stdout.isatty() and audio.streaming:
            l, r = ("#" * min(15, round(15 * (p / 32768) ** 0.5)) for p in (left, right))
            print(f"\r\033[KLeft [{l:<15}]  Right [{r:<15}]  Gaps {audio.gaps}", end="", flush=True)
        if seconds % 10 == 0:
            log.info("t=%ds buffer=%dms average=%dms gaps=%d corrections=%d dropped=%d level=%d/%d received=%d "
                     "resent=%d oldest=%dms",
                     seconds, len(audio.buffer) // FRAME_SIZE * 1000 // RATE, audio.average * 1000 / RATE,
                     audio.gaps, audio.corrections, audio.dropped, left, right, audio.received,
                     Resent.packets, Resent.oldest_ms)


async def wait_for_speakers(args) -> list:
    """Find the speakers first, so that the Mac is not muted for nothing."""
    # Search longer in the app: macOS may have to ask for local network access first
    attempts = 15 if APP_MODE else 3
    for n in range(attempts):
        try:
            if speakers := await find_speakers(args):
                return speakers
        except HotspotCastError as e:  # a speaker may simply have missed one scan
            if e.code != "pair_incomplete" or n >= 2:
                raise
        report("searching", "Searching for speakers ...")
    raise HotspotCastError("not_found", f'"{args.name}" not found on the network' if args.name
                      else "No AirPlay speakers found")


async def main(args) -> None:
    audio = LiveAudio(args.buffer)
    timeline = Timeline(audio)
    volume = Volume(args.volume)
    connected, finished = asyncio.Event(), asyncio.Event()
    speakers = None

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
            tasks.append(asyncio.create_task(read_commands(volume, asyncio.current_task())))
        try:
            if args.probe is None:
                speakers = await wait_for_speakers(args)
            if APP_MODE:
                report("socket", path)  # the app captures the audio itself
            else:
                print("Press Ctrl-C to quit.", flush=True)
                capture_log.write_text("")
                subprocess.run(["open", "-n", "-g", "--stderr", str(capture_log), str(ROOT / "HotspotCast.app"),
                                "--args", path] + (["--local"] if args.local else []), check=True)
            try:
                await asyncio.wait_for(connected.wait(), 15)
            except asyncio.TimeoutError:
                raise HotspotCastError("capture", "Audio capture does not start"
                                  + ("" if APP_MODE else ": " + capture_log.read_text()))
            end = asyncio.create_task(finished.wait())
            tasks.append(end)
            if args.probe is not None:
                peak = 0
                for _ in range(round(args.probe * 10)):
                    await asyncio.sleep(0.1)
                    samples = array.array("h", bytes(audio.buffer))
                    peak = max(peak, max(samples, default=0), -min(samples, default=0))
                    audio.buffer.clear()
                print(f"Captured {audio.received} frames in {args.probe:g} s, peak level {peak}")
                return
            tasks.append(asyncio.create_task(monitor(audio)))
            while True:
                sending = asyncio.create_task(stream(timeline, args, volume, speakers))
                speakers = None  # search again after an interruption
                tasks.append(sending)
                await asyncio.wait({sending, end}, return_when=asyncio.FIRST_COMPLETED)
                if end.done():
                    raise HotspotCastError("capture", "Audio capture ended"
                                      + ("" if APP_MODE else ": " + capture_log.read_text()))
                log.warning("Streaming interrupted", exc_info=sending.exception())
                audio.streaming = False
                report("interrupted", f"Interrupted: {sending.exception()}. Retrying in 3 s ...")
                tasks.remove(sending)
                await asyncio.sleep(3)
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
    parser.add_argument("--buffer", type=int, default=250, help="buffer in ms")
    parser.add_argument("--latency", type=int, default=LATENCY_MS, help="time from sending to playing in ms")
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
    logging.basicConfig(filename=LOG_DIR / "hotspotcast.log", filemode="w", level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    try:
        asyncio.run(main(arguments))
    except (KeyboardInterrupt, asyncio.CancelledError):
        report("end", "Stopped.")
    except Exception as error:
        log.exception("Aborted")
        report("error", f"Error: {error}", code=getattr(error, "code", "other"), detail=str(error))
        sys.exit(1)
