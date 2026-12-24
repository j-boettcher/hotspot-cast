<img src="docs/icon.png" width="128" alt="HotspotCast app icon">

# HotspotCast

Streams the Mac's audio live to a HomePod, a HomePod stereo pair or another AirPlay
speaker (only tested with a stereo pair of HomePod 2).

<img src="docs/menu.png" width="350" alt="HotspotCast menu with on/off switch, volume slider and output selection">

macOS's own AirPlay fails when the HomePods are connected through the Mac's Internet
Sharing: its clock synchronisation (PTP) does not support the `bridge100` interface
(`kAPSNetworkClockError_TimelineIDMismatch`). HotspotCast avoids this with its own sender.

## Download

Ready-made ZIP files are on the [releases page](https://github.com/j-boettcher/hotspot-cast/releases).
The app and the included instructions are available in six languages (see [Languages](#languages)). The Intel version is untested.

## Tested with

| | Version |
|---|---|
| HomePod (2nd generation), stereo pair | software 27.3.1 |
| iMac (M1) | macOS 27.3.1 |

As of December 2026. Apple does not officially support this way of streaming, so a
HomePod update could break it.

## Structure (folder `HotspotCast`)

| File | Purpose |
|---|---|
| `hotspotcast.py` | buffers the audio and sends it with pyatv to both speakers, one channel each, in sync |
| `app/MenuBar.swift` | menu bar icon with switch, volume slider and output selection |
| `app/Sender.swift` | runs `hotspotcast.py` and passes commands and events |
| `app/AudioCapture.swift` | captures the system audio and sends it to a local socket |
| `app/*.lproj` | texts of the app, see below |
| `app/readme` | instructions for the ZIP files, one file per language |
| `app/build.sh` | builds `HotspotCast.app` and the ZIP files |
| `app/icon.swift` | draws the app icon `HotspotCast.icns` |
| `HotspotCast.command` | starts HotspotCast in Terminal with a level meter (diagnostics) |
| `test_buffer.py` | tests without hardware: buffer, clock drift, sync, output selection |
| `send_file.py`, `test_tone.wav` | send a single file to one speaker (diagnostics) |

## Build

Requires the Xcode Command Line Tools and uv (`brew install uv`).

    HotspotCast/app/build.sh           # HotspotCast.app for this Mac
    HotspotCast/app/build.sh --dist    # ZIP files for other Macs, to dist/

The app contains Python and pyatv and runs without this folder. The versions are pinned
in `app/packages-*.txt`. For Intel, `cryptography` and `zeroconf` are older because there
are no newer prebuilt versions. The app is not notarized by Apple.

macOS asks for permission to record system audio and possibly for local network access
when streaming is turned on for the first time, and may do so again after every build.

For the tests and for use in Terminal (`HotspotCast.command`, `test_buffer.py`):

    cd HotspotCast
    python3.12 -m venv .venv
    .venv/bin/pip install -r requirements.txt

## Use

Open `HotspotCast.app`, click the speaker icon in the menu bar and turn on the switch. Keep
the Mac's own speakers selected as sound output, not the HomePod.
Log file: `~/Library/Logs/HotspotCast/hotspotcast.log`. `late` counts lost Wi-Fi packets that were
probably replaced too late. If it grows, a longer `LATENCY_MS` in `hotspotcast.py` helps.

After 5 minutes of silence the speakers are released for other devices. Streaming continues
when audio plays for more than a second. "Open at Login" and "Start Streaming When Opened" in
the menu start it automatically. It then waits up to 10 minutes until the speakers are reachable.

The target is selected in the menu under "Output". For a stereo pair, left and right can
be swapped there. Devices that need pairing or a password are not listed.

## Languages

The app is shown in the language of macOS if it is one of these: English, German, French,
Russian, Simplified Chinese and Arabic. For other languages it is shown in English.

The English texts are in the code as `L("…")`, the translations in `app/*.lproj`. The build
fails if one is missing (`app/check_translations.py`). To add a language, copy a `.lproj`
folder, translate it and add the language to `CFBundleLocalizations` in `app/build.sh`.
French, Russian, Chinese and Arabic have not been reviewed by native speakers yet;
corrections are welcome.

## License

MIT, see [LICENSE](LICENSE). The built app also contains Python, pyatv and other
libraries, which have their own licenses.
