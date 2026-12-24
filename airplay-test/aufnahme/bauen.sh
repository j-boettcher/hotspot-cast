#!/bin/zsh
# Baut MacTon.app. Nach jedem Neubau fragt macOS erneut nach der Berechtigung.
set -e
cd "${0:A:h}"
ZIEL="${PWD:h}/MacTon.app"
BAU=$(mktemp -d)
trap 'rm -rf "$BAU"' EXIT
A="$BAU/MacTon.app/Contents"
mkdir -p "$A/MacOS" "$A/Resources"
cp MacTon.icns "$A/Resources/"
cat > "$A/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>MacTon</string>
<key>CFBundleIdentifier</key><string>local.macton</string>
<key>CFBundleIconFile</key><string>MacTon</string>
<key>CFBundleName</key><string>MacTon</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>1</string>
<key>CFBundleShortVersionString</key><string>0.1</string>
<key>LSMinimumSystemVersion</key><string>14.4</string>
<key>LSUIElement</key><true/>
<key>NSAudioCaptureUsageDescription</key><string>MacTon überträgt den Ton deines Mac an die HomePods. Es wird nichts gespeichert.</string>
<key>NSLocalNetworkUsageDescription</key><string>MacTon sucht deine HomePods und überträgt den Ton an sie.</string>
<key>NSBonjourServices</key><array><string>_airplay._tcp</string><string>_raop._tcp</string></array>
</dict></plist>
P
swiftc -O -swift-version 5 -target "$(uname -m)-apple-macosx14.4" main.swift Aufnahme.swift Menueleiste.swift -o "$A/MacOS/MacTon"
# Die App findet den Sender (macton.py) über diesen Pfad, auch wenn sie verschoben wird
plutil -insert MacTonOrdner -string "${PWD:h}" "$A/Info.plist"
codesign --force --sign - "$BAU/MacTon.app"
rm -rf "$ZIEL"
mv "$BAU/MacTon.app" "$ZIEL"
echo "Gebaut: $ZIEL"
