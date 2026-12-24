#!/bin/zsh
# Baut MacTon.app mit eingebautem Python und pyatv.
#   ./bauen.sh                 für diesen Mac nach ../MacTon.app
#   ./bauen.sh --weitergabe    ZIP-Dateien für Apple- und Intel-Macs nach ../dist
# Benötigt die Xcode Command Line Tools und uv (brew install uv).
# Nach jedem Neubau fragt macOS unter Umständen erneut nach den Berechtigungen.
set -e
setopt pipefail
cd "${0:A:h}"
VERSION=0.3
PYTHON=3.12.16
CACHE="${PWD:h}/.bau"

baue() {  # <arm64|x86_64> <Zielordner>
  local arch=$1 ziel=$2 uvarch=${1/arm64/aarch64}
  local basis="$CACHE/python/cpython-$PYTHON-macos-$uvarch-none"
  local bau="$CACHE/$arch"
  rm -rf "$bau"; mkdir -p "$bau"
  local A="$bau/MacTon.app/Contents" R="$bau/MacTon.app/Contents/Resources"
  mkdir -p "$A/MacOS" "$R"

  # Python, ohne die Teile, die MacTon nicht braucht
  [[ -x "$basis/bin/python3.12" ]] || uv python install -q --no-bin --install-dir "$CACHE/python" "cpython-$PYTHON-macos-$uvarch-none"
  ditto "$basis" "$R/python"
  local L="$R/python/lib"
  rm -rf "$R/python/"{include,share} "$L/"(tcl|tk|itcl|thread|libtcl|pkgconfig)*(N) "$L/libpython3.12.dylib" \
    "$L/python3.12/"{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3,config-3.12-darwin,site-packages}(N) \
    "$L/python3.12/lib-dynload/"_tkinter*(N) "$R/python/bin/"^python3.12(N)
  uv pip install -q --target "$L/python3.12/site-packages" --python-platform "$uvarch-apple-darwin" \
    --python-version 3.12 --only-binary :all: --no-deps -r "pakete-$arch.txt"
  rm -rf "$L/python3.12/site-packages/bin"
  # uv trägt hier den Ordner dieses Mac ein, der hat in der App nichts zu suchen
  sed -i "" "s|$basis|/install|g" "$L/python3.12/_sysconfigdata__darwin_darwin.py"
  cp ../macton.py "$R/"
  cp MacTon.icns "$R/"
  # Vorab übersetzen: Im fertigen Paket darf sich nichts mehr ändern, sonst bricht die Signatur
  find "$R" -name __pycache__ -type d -prune -exec rm -rf {} +
  "$HOST_PYTHON" -m compileall -q -j 0 --invalidation-mode unchecked-hash -s "$R" -p MacTon "$R" >/dev/null || true

  cat > "$A/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>MacTon</string>
<key>CFBundleIdentifier</key><string>local.macton</string>
<key>CFBundleIconFile</key><string>MacTon</string>
<key>CFBundleName</key><string>MacTon</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>$VERSION</string>
<key>CFBundleShortVersionString</key><string>$VERSION</string>
<key>LSMinimumSystemVersion</key><string>14.4</string>
<key>LSUIElement</key><true/>
<key>NSAudioCaptureUsageDescription</key><string>MacTon überträgt den Ton deines Mac an deine AirPlay-Lautsprecher. Es wird nichts gespeichert.</string>
<key>NSLocalNetworkUsageDescription</key><string>MacTon sucht deine AirPlay-Lautsprecher und überträgt den Ton an sie.</string>
<key>NSBonjourServices</key><array><string>_airplay._tcp</string><string>_raop._tcp</string></array>
</dict></plist>
P
  swiftc -O -swift-version 5 -target "$arch-apple-macosx14.4" main.swift Aufnahme.swift Menueleiste.swift -o "$A/MacOS/MacTon"
  strip -S "$A/MacOS/MacTon"
  # Erst die enthaltenen Programme signieren, dann die App als Ganzes
  find "$R/python" -type f \( -name '*.so' -o -name '*.dylib' -o -name python3.12 \) -print0 \
    | xargs -0 codesign --force --sign - 2>&1 | { grep -v 'replacing existing signature' || true }
  codesign --force --sign - "$bau/MacTon.app"
  codesign --verify --deep --strict "$bau/MacTon.app"
  mkdir -p "$ziel"
  rm -rf "$ziel/MacTon.app"
  mv "$bau/MacTon.app" "$ziel/MacTon.app"
  echo "Gebaut ($arch): $ziel/MacTon.app"
}

# Übersetzt die Python-Dateien auch für den jeweils anderen Prozessor (Bytecode ist gleich)
HOST=$(uname -m)
uv python install -q --no-bin --install-dir "$CACHE/python" "cpython-$PYTHON-macos-${HOST/arm64/aarch64}-none"
HOST_PYTHON="$CACHE/python/cpython-$PYTHON-macos-${HOST/arm64/aarch64}-none/bin/python3.12"

if [[ "$1" == --weitergabe ]]; then
  mkdir -p ../dist
  for a name in arm64 AppleSilicon x86_64 Intel; do
    baue $a "$CACHE/fertig-$a/MacTon"
    cp LIESMICH.txt "$CACHE/fertig-$a/MacTon/"
    rm -f "../dist/MacTon-$VERSION-$name.zip"
    ditto -c -k --keepParent "$CACHE/fertig-$a/MacTon" "../dist/MacTon-$VERSION-$name.zip"
  done
  ls -lh ../dist
else
  baue $HOST "${PWD:h}"
fi
