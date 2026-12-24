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
macOS asks for the permissions again after every update. To avoid that, see
[Keep the permissions after updates](#keep-the-permissions-after-updates).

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
| `app/AudioApps.swift` | finds the apps behind the audio processes, for excluding them |
| `app/MacVolume.swift` | lets the Mac's volume keys control the speakers |
| `app/UpdateCheck.swift` | asks GitHub once a day for a newer version |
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
when streaming is turned on for the first time, and may do so again after every build. The next
section shows how to avoid that.

For the tests and for use in Terminal (`HotspotCast.command`, `test_buffer.py`):

    cd HotspotCast
    python3.12 -m venv .venv
    .venv/bin/pip install -r requirements.txt

## Keep the permissions after updates

macOS ties the permissions for system audio and the local network to the app's signature.
HotspotCast is not signed with an Apple developer certificate, so macOS treats every new version
as a different app and asks again. If you sign it with your own certificate, macOS recognizes new
versions. This is free and optional, and you do not need an Apple developer account.

### 1. Create a certificate (once)

1. Open Keychain Access:

       open "/System/Library/CoreServices/Applications/Keychain Access.app"

2. In the menu bar, choose **Keychain Access > Certificate Assistant > Create a Certificate…**
3. Fill in the form and click **Create**:

   | Field | Value |
   |---|---|
   | Name | `HotspotCast Signing` (exactly like this) |
   | Identity Type | Self Signed Root |
   | Certificate Type | Code Signing |

To check it, run this command. It should list `HotspotCast Signing`. The note
`CSSMERR_TP_NOT_TRUSTED` is normal for a self-signed certificate.

    security find-identity -p codesigning

### 2. Sign the app (after every download or build)

**Downloaded ZIP file:** unpack it and sign the app before you move it to Applications. Adjust the
path if you unpacked it somewhere else:

    codesign --force --sign "HotspotCast Signing" ~/Downloads/HotspotCast/HotspotCast.app

**Built from source:** `HotspotCast/app/build.sh` uses the certificate automatically if it exists.
Builds with `--dist` do not use it.

If macOS asks whether `codesign` may use the key, enter your Mac password and choose
**Always Allow**.

### 3. Install the app

Quit HotspotCast, move the signed app to Applications and open it. macOS asks for the permissions
once more, because the signature has changed. After that, it should no longer ask as long as you
sign every new version with the same certificate.

To check the signature, run this command. It should show `Authority=HotspotCast Signing`.

    codesign -dvv /Applications/HotspotCast.app

### Good to know

- **Only for your Mac:** other Macs do not know your certificate. Everyone creates their own.
- **It does not replace notarization:** a downloaded app still has to be allowed once under
  System Settings > Privacy & Security > "Open Anyway".
- **Keep the private key to yourself.** Do not export or share it. Anyone who has it could sign
  a program that your Mac takes for HotspotCast, including its permissions.
- **Validity:** by default, the certificate is valid for one year. Then delete it, create a new
  one with the same name and allow the permissions once more.

## Use

Open `HotspotCast.app`, click the speaker icon in the menu bar and turn on the switch. Keep
the Mac's own speakers selected as sound output, not the HomePod.
"Show Log" in the menu opens the log file, `~/Library/Logs/HotspotCast/hotspotcast.log`. `late` counts lost Wi-Fi packets that were
probably replaced too late. If it grows, choose a longer delay.

After 5 minutes of silence the speakers are released for other devices. Streaming continues
when audio plays for more than a second. "Open at Login" and "Start Streaming When Opened" in
the menu start it automatically. It then waits up to 10 minutes until the speakers are reachable.

While streaming, the Mac's volume keys and its volume slider in the Control Center control the
speakers, without an extra permission. The Mac gets its own volume back afterwards. This does not
work if the selected sound output has no adjustable volume, for example many HDMI displays.

Apps checked under "Exclude Apps" keep playing on the Mac, for example alert sounds or calls. They
use the Mac's volume, which is the same as that of the speakers while streaming. An app is listed
once it has used audio.

"Delay" in the menu sets how much time there is to replace lost Wi-Fi packets: Short (about
0.75 s in total), Normal (1 s) or Stable (1.75 s). Changing it interrupts the audio briefly.

Once a day, the app asks GitHub for a newer version and shows it in the menu. Nothing is downloaded
by itself. "Check for New Versions" in the menu turns this off.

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
