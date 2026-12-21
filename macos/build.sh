#!/bin/bash
# Builds the menu bar app, then runs its self-check. Nothing here registers a login item or launches the app.
#   APP_PATH  output bundle (default: ~/Applications/Sync Supernote.app)
#   SIGN_ID   signing identity (default: ad hoc). A stable identity keeps macOS permissions across rebuilds.
set -euo pipefail
cd "$(dirname "$0")"
app="${APP_PATH:-$HOME/Applications/Sync Supernote.app}"
bash -n sync.sh
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
swiftc -swift-version 5 -Onone -target "$(uname -m)-apple-macos15.0" main.swift -o "$app/Contents/MacOS/SyncSupernote"
cp sync.sh "$app/Contents/Resources/"
cat > "$app/Contents/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>io.github.thopiax.supynote.sync</string>
<key>CFBundleName</key><string>Sync Supernote</string>
<key>CFBundleExecutable</key><string>SyncSupernote</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
<key>LSMinimumSystemVersion</key><string>15.0</string>
<key>LSUIElement</key><true/>
<key>CFBundleDocumentTypes</key><array><dict>
<key>CFBundleTypeName</key><string>PDF or EPUB</string>
<key>CFBundleTypeRole</key><string>Viewer</string>
<key>LSHandlerRank</key><string>Alternate</string>
<key>LSItemContentTypes</key><array><string>com.adobe.pdf</string><string>org.idpf.epub-container</string></array>
</dict></array>
<key>NSLocalNetworkUsageDescription</key><string>Finds your Supernote on the local network.</string>
<key>NSDocumentsFolderUsageDescription</key><string>Saves your notes to the folder you chose.</string>
</dict></plist>
P
codesign --force --sign "${SIGN_ID:--}" "$app"
"$app/Contents/MacOS/SyncSupernote" --self-check
