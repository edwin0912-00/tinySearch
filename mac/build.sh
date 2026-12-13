#!/bin/zsh
# Build locally; installation requires --install. Never restart the running app.
set -eu
INSTALL=0
case "${1:-}" in
  "") ;;
  --install) INSTALL=1 ;;
  *) print -u2 "Usage: $0 [--install]"; exit 2 ;;
esac
cd "$(dirname "$0")"
mkdir -p build
STAGE=$(mktemp -d "$PWD/build/stage.XXXXXX")
A="$STAGE/tinySearch.app"
mkdir -p "$A/Contents/MacOS"
swiftc -O -parse-as-library -target arm64-apple-macos14 TinySearch.swift -o "$A/Contents/MacOS/tinySearch"
cat > "$A/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>dev.tinytv.search</string>
<key>CFBundleName</key><string>tinySearch</string>
<key>CFBundleExecutable</key><string>tinySearch</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>0.2.0</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>LSUIElement</key><true/>
</dict></plist>
PLIST
codesign -f -s "${SIGN_ID:--}" "$A"
if [[ -e build/tinySearch.app ]]; then mv build/tinySearch.app "$STAGE/previous-build.app"; fi
mv "$A" build/tinySearch.app
if (( INSTALL )); then
  mkdir -p "$HOME/Applications"
  if [[ -e "$HOME/Applications/tinySearch.app" ]]; then
    mv "$HOME/Applications/tinySearch.app" "$HOME/Applications/tinySearch.previous.$(date +%Y%m%d%H%M%S).$$.app"
  fi
  cp -R build/tinySearch.app "$HOME/Applications/"
fi
print "Built $PWD/build/tinySearch.app"
