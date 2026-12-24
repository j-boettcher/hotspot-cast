#!/bin/zsh
# Baut MacTon.app. Nach jedem Neubau fragt macOS erneut nach der Berechtigung.
set -e
cd "${0:A:h}"
A=MacTon.app/Contents
mkdir -p $A/MacOS
cat > $A/Info.plist <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>MacTon</string>
<key>CFBundleIdentifier</key><string>local.macton</string>
<key>CFBundleName</key><string>MacTon</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>1</string>
<key>CFBundleShortVersionString</key><string>0.1</string>
<key>LSMinimumSystemVersion</key><string>14.4</string>
<key>LSUIElement</key><true/>
<key>NSAudioCaptureUsageDescription</key><string>MacTon überträgt den Ton deines Mac an die HomePods. Es wird nichts gespeichert.</string>
</dict></plist>
P
swiftc -O -swift-version 5 -target "$(uname -m)-apple-macosx14.4" MacTon.swift -o $A/MacOS/MacTon
codesign --force --sign - MacTon.app
echo "MacTon.app gebaut"
