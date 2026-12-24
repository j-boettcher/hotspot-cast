#!/bin/zsh
# Builds HotspotCast.app with Python and pyatv included.
#   ./build.sh          for this Mac, to ../HotspotCast.app
#   ./build.sh --dist   ZIP files for Apple silicon and Intel Macs, to ../dist
# Requires the Xcode Command Line Tools and uv (brew install uv).
#
# macOS ties the permissions to the signature. Without a certificate, it asks again after every
# build. To avoid that, create a self-signed certificate of the type "Code Signing" with the name
# "HotspotCast Signing" in Keychain Access. Builds for this Mac then use it. The ZIP files do not.
set -eu
setopt pipefail
cd "${0:A:h}"
[[ -f build.sh && -f ../hotspotcast.py ]] || { echo "Unexpected folder: $PWD"; exit 1 }
VERSION=0.9.1
PYTHON=3.12.16
CERTIFICATE="HotspotCast Signing"
SIGN_WITH=-  # no certificate
if [[ "${1:-}" != --dist ]] && security find-identity -p codesigning | grep -F "\"$CERTIFICATE\"" >/dev/null; then
  SIGN_WITH=$CERTIFICATE
fi

# Builds ../.build/work/HotspotCast.app. Only fixed paths below ../.build are ever deleted.
build() {  # <arm64|x86_64>
  local arch=$1 uvarch=${1/arm64/aarch64}
  local base="${PWD:h}/.build/python/cpython-$PYTHON-macos-$uvarch-none"
  local contents=../.build/work/HotspotCast.app/Contents
  local res=$contents/Resources
  local lib=$res/python/lib/python3.12
  rm -rf ../.build/work
  mkdir -p $contents/MacOS $res/python/bin $lib

  # Copy Python without the parts that HotspotCast does not need
  [[ -x "$base/bin/python3.12" ]] || uv python install -q --no-bin --install-dir ../.build/python "cpython-$PYTHON-macos-$uvarch-none"
  cp "$base/bin/python3.12" $res/python/bin/
  rsync -a --exclude __pycache__ --exclude '_tkinter*' --exclude /test --exclude /idlelib --exclude /tkinter \
    --exclude /turtledemo --exclude /ensurepip --exclude /lib2to3 --exclude '/config-3.12-darwin' \
    --exclude /site-packages "$base/lib/python3.12/" $lib/
  uv pip install -q --target $lib/site-packages --python-platform "$uvarch-apple-darwin" \
    --python-version 3.12 --only-binary :all: --no-deps -r "packages-$arch.txt"
  # Command line tools of the packages: unused, and they contain this Mac's folder
  rm -rf ../.build/work/HotspotCast.app/Contents/Resources/python/lib/python3.12/site-packages/bin
  # uv writes this Mac's folder into this file as well
  sed -i "" -E "s#/[^\" =]*/cpython-$PYTHON-macos-$uvarch-none#/install#g" $lib/_sysconfigdata__darwin_darwin.py
  cp ../hotspotcast.py HotspotCast.icns $res/
  cp -R *.lproj $res/
  # Compile in advance: nothing may change inside the finished app, or the signature breaks
  "$HOST_PYTHON" -m compileall -q -j 0 --invalidation-mode unchecked-hash -s $res -p HotspotCast $res >/dev/null || true

  cat > $contents/Info.plist <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleDevelopmentRegion</key><string>en</string>
<key>CFBundleLocalizations</key><array><string>en</string><string>de</string><string>fr</string><string>ru</string><string>zh-Hans</string><string>ar</string></array>
<key>CFBundleExecutable</key><string>HotspotCast</string>
<key>CFBundleIdentifier</key><string>local.hotspotcast</string>
<key>CFBundleIconFile</key><string>HotspotCast</string>
<key>CFBundleName</key><string>HotspotCast</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>$VERSION</string>
<key>CFBundleShortVersionString</key><string>$VERSION</string>
<key>LSMinimumSystemVersion</key><string>14.4</string>
<key>LSUIElement</key><true/>
<key>NSAudioCaptureUsageDescription</key><string>HotspotCast streams your Mac's audio to your AirPlay speakers. Nothing is stored.</string>
<key>NSLocalNetworkUsageDescription</key><string>HotspotCast looks for your AirPlay speakers and streams the audio to them.</string>
<key>NSBonjourServices</key><array><string>_airplay._tcp</string><string>_raop._tcp</string></array>
</dict></plist>
P
  swiftc -O -swift-version 5 -target "$arch-apple-macosx14.4" \
    main.swift AudioApps.swift AudioCapture.swift MacVolume.swift Sender.swift UpdateCheck.swift MenuBar.swift Localization.swift -o $contents/MacOS/HotspotCast
  strip -S $contents/MacOS/HotspotCast
  # Sign the included programs first, then the app as a whole
  find $res/python -type f \( -name '*.so' -o -name '*.dylib' -o -name python3.12 \) -print0 \
    | xargs -0 codesign --force --sign "$SIGN_WITH" 2>&1 | { grep -v 'replacing existing signature' || true }
  codesign --force --sign "$SIGN_WITH" ../.build/work/HotspotCast.app
  codesign --verify --deep --strict ../.build/work/HotspotCast.app
  if /usr/bin/grep -rlaF "$HOME/" ../.build/work/HotspotCast.app; then
    echo "The app contains paths of this Mac (see above)"; exit 1
  fi
}

HOST=$(uname -m)
uv python install -q --no-bin --install-dir ../.build/python "cpython-$PYTHON-macos-${HOST/arm64/aarch64}-none"
HOST_PYTHON="${PWD:h}/.build/python/cpython-$PYTHON-macos-${HOST/arm64/aarch64}-none/bin/python3.12"
"$HOST_PYTHON" check_translations.py

if [[ "${1:-}" == --dist ]]; then
  mkdir -p ../dist
  for arch name in arm64 AppleSilicon x86_64 Intel; do
    build $arch
    rm -rf ../.build/dist
    mkdir -p ../.build/dist/HotspotCast
    mv ../.build/work/HotspotCast.app ../.build/dist/HotspotCast/
    cp readme/README-*.txt ../../LICENSE ../.build/dist/HotspotCast/
    ditto -c -k --keepParent ../.build/dist/HotspotCast "../dist/HotspotCast-$VERSION-$name.zip"
  done
  ls -lh ../dist
else
  build $HOST
  rm -rf ../HotspotCast.app
  mv ../.build/work/HotspotCast.app ../HotspotCast.app
  echo "Built: ${PWD:h}/HotspotCast.app"
  if [[ $SIGN_WITH == - ]]; then
    echo "Signed without a certificate: macOS will ask for the permissions again"
  else
    echo "Signed with \"$SIGN_WITH\""
  fi
fi
