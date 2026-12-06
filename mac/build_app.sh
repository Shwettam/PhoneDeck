#!/bin/bash
# Builds ../PhoneDeck.dmg: the menu-bar app (PhoneDeck.app) with the server and its own Python inside,
# so the Mac it's installed on needs nothing else. Needs Apple's command line tools (swiftc). Run: ./build_app.sh
set -euo pipefail
cd "$(dirname "$0")"
APP=build/PhoneDeck.app
rm -rf build
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/deck" build/icon.iconset .cache

echo "Compiling the menu-bar app…"
swiftc -O -target arm64-apple-macos12.0 macapp/PhoneDeck.swift -o "$APP/Contents/MacOS/PhoneDeck"

echo "Adding the server and default buttons…"
cp -R server.py ../web config.json requirements.txt "$APP/Contents/Resources/deck/"
date +%s > "$APP/Contents/Resources/deck/VERSION"  # tells the app to refresh its copy of the server

echo "Adding Python and the server's packages…"
PY_TGZ="cpython-3.13.18+20261201-aarch64-apple-darwin-install_only.tar.gz"
PY_SHA="2b0c3a141c5af9ea19383ecfc42fd52158e9ef74cfdaf5a18050534436bf27b1"
if [ ! -f ".cache/$PY_TGZ" ]; then  # download to a temp name so a cut-off download never looks finished
  curl -fL -o ".cache/$PY_TGZ.part" "https://github.com/astral-sh/python-build-standalone/releases/download/20261201/$PY_TGZ"
  mv ".cache/$PY_TGZ.part" ".cache/$PY_TGZ"
fi
echo "$PY_SHA  .cache/$PY_TGZ" | shasum -a 256 -c - >/dev/null || { rm -f ".cache/$PY_TGZ"; echo "Python download is damaged; run again."; exit 1; }
tar -xzf ".cache/$PY_TGZ" -C "$APP/Contents/Resources"  # -> Resources/python
"$APP/Contents/Resources/python/bin/python3" -m pip install -q --no-cache-dir --disable-pip-version-check -r requirements.txt

echo "Adding cloudflared (the internet link for Wi-Fi networks that keep devices apart)…"
CF_VER="2026.12.0"
CF_TGZ="cloudflared-darwin-arm64.tgz"
CF_SHA="95b34a85e06aa1d11e3b62fc305fa41078f33db0774f9c6ef5a298f52b1ba9dc"  # of the program inside, as Cloudflare publishes it
if [ ! -f ".cache/$CF_VER-$CF_TGZ" ]; then
  curl -fL -o ".cache/$CF_VER-$CF_TGZ.part" "https://github.com/cloudflare/cloudflared/releases/download/$CF_VER/$CF_TGZ"
  mv ".cache/$CF_VER-$CF_TGZ.part" ".cache/$CF_VER-$CF_TGZ"
fi
tar -xzf ".cache/$CF_VER-$CF_TGZ" -C "$APP/Contents/Resources/deck"  # -> deck/cloudflared
echo "$CF_SHA  $APP/Contents/Resources/deck/cloudflared" | shasum -a 256 -c - >/dev/null || { rm -f ".cache/$CF_VER-$CF_TGZ"; echo "cloudflared download is damaged; run again."; exit 1; }

echo "Making the icon…"
swift macapp/make_icon.swift build/icon.png
for s in 16 32 128 256 512; do
  sips -z $s $s build/icon.png --out "build/icon.iconset/icon_${s}x${s}.png" >/dev/null
  sips -z $((s * 2)) $((s * 2)) build/icon.png --out "build/icon.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns build/icon.iconset -o "$APP/Contents/Resources/AppIcon.icns"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>PhoneDeck</string>
  <key>CFBundleDisplayName</key><string>PhoneDeck</string>
  <key>CFBundleIdentifier</key><string>app.phonedeck.mac</string>
  <key>CFBundleExecutable</key><string>PhoneDeck</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>LSUIElement</key><true/>
  <key>NSAppleEventsUsageDescription</key>
  <string>PhoneDeck controls apps (like Finder for AirDrop, and Music) when you tap buttons on your phone.</string>
  <key>NSDownloadsFolderUsageDescription</key>
  <string>PhoneDeck opens the files you select in Finder so it can AirDrop them.</string>
  <key>NSDesktopFolderUsageDescription</key>
  <string>PhoneDeck opens the files you select in Finder so it can AirDrop them.</string>
  <key>NSDocumentsFolderUsageDescription</key>
  <string>PhoneDeck opens the files you select in Finder so it can AirDrop them.</string>
  <key>NSLocalNetworkUsageDescription</key>
  <string>PhoneDeck lets your phone on the same Wi-Fi connect to this Mac.</string>
</dict></plist>
PLIST

# Ad-hoc signature: enough for this Mac. macOS ties permissions (Accessibility) to it,
# so after a rebuild you may need to switch PhoneDeck off and on again in that list.
codesign --force --deep -s - "$APP"

echo "Making the disk image…"
mkdir build/dmg
cp -R "$APP" build/dmg/
ln -s /Applications build/dmg/Applications
hdiutil create -volname PhoneDeck -srcfolder build/dmg -ov -format UDZO ../PhoneDeck.dmg >/dev/null
rm -rf build
echo "Done: ../PhoneDeck.dmg"
