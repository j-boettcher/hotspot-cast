HotspotCast
===========

Streams your Mac's audio live to a HomePod, a HomePod stereo pair or another AirPlay speaker. Useful when macOS's own AirPlay fails, for example because the speakers are connected through the Mac's Internet Sharing.

Requires macOS 14.4 or later. "AppleSilicon" is for Macs with an M chip, "Intel" for older Macs (see Apple menu > About This Mac).


INSTALL

1. Drag HotspotCast to the Applications folder and open it.
2. macOS says that it cannot verify the app, because it is not notarized by Apple. Only open it if you trust the source: System Settings > Privacy & Security > at the bottom "Open Anyway".
3. A speaker icon appears at the top right in the menu bar.


USE

1. Click the icon and turn on the switch. macOS asks for access to the local network and to system audio recording. Allow both. Nothing is stored.
2. If you have several speakers, choose one under "Output".
3. Keep the Mac's own speakers selected as its sound output. The Mac is muted while HotspotCast is streaming.


GOOD TO KNOW

- The audio is delayed by about a second: good for music, unsuitable for videos.
- Dropouts or crackling: Delay > "Stable". The audio is then delayed by just under 2 seconds.
- The Mac's volume keys control the speakers while HotspotCast is streaming. Afterwards, the Mac gets its own volume back.
- "Exclude Apps": checked apps and system sounds play on the Mac instead of the speakers.
- After 5 minutes of silence, HotspotCast releases the speakers. It continues when audio plays for more than a second.
- Once a day, HotspotCast asks GitHub for a newer version and shows it in the menu. Nothing is installed by itself. "Check for New Versions" turns this off.
- Left and right are the wrong way round: Output > "Swap Left and Right".
- Devices that need pairing or a password are not listed.
- Tested with a stereo pair of HomePod 2 and an iMac with M1. The Intel version has been built but not tested yet.
- Log file in case of problems: "Show Log" in the menu (~/Library/Logs/HotspotCast/hotspotcast.log)
- Source code, new versions and bug reports: https://github.com/j-boettcher/hotspot-cast

HotspotCast is free software under the MIT License (see LICENSE). It contains Python, pyatv and other free libraries. Their licenses are inside the app under Contents/Resources/python/lib/python3.12.
