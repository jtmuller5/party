#!/usr/bin/env bash
# The Mac's half of ../ship-mac.sh. Runs ON THE MAC, in ~/Dev/party-mac, with VERSION,
# BUILD, DOWNLOAD (where the DMG will be served), FEED (the update feed), SIGN_ID (the
# Developer ID identity), SPARKLE_KEY (the feed's public key), KEYS and QUICK set.
set -euo pipefail
cd "$(dirname "$0")"
export LANG=en_US.UTF-8

IDENTITY=${SIGN_ID:?SIGN_ID is the Developer ID identity}
KEYS=${KEYS:-$HOME/private_keys}
APP=build/Build/Products/Release/Party.app
DIST=dist

# 1. Dependencies, only when they changed. New node modules can bring native code, so
# the pods are installed again whenever they were (a library added without this was
# missing from the app, which then failed at launch asking for it).
pods=0
if ! cmp -s ../package-lock.json ../node_modules/.package-lock.stamp 2>/dev/null; then
  (cd .. && npm ci --no-audit --no-fund >/dev/null 2>&1 && cp package-lock.json node_modules/.package-lock.stamp)
  pods=1
fi
if [ $pods = 1 ] || ! cmp -s Podfile.lock Pods/Manifest.lock 2>/dev/null || [ Podfile -nt Pods/Manifest.lock ]; then
  pod install >/tmp/party-pod.log 2>&1 || { tail -30 /tmp/party-pod.log; exit 1; }
fi

# 2. Build, unsigned. Signing is step 3, where the certificate can be reached.
xcodebuild -workspace Party.xcworkspace -scheme Party-macOS -configuration Release \
  -derivedDataPath build MARKETING_VERSION="$VERSION" CURRENT_PROJECT_VERSION="$BUILD" \
  CODE_SIGNING_ALLOWED=NO build >/tmp/party-build.log 2>&1 ||
  { grep -E "error:|BUILD FAILED" /tmp/party-build.log | sort -u | head -30; exit 1; }

# Where this build looks for its updates, and the key they must be signed with: the
# server's address and the owner's key, so neither is in the repo.
/usr/libexec/PlistBuddy -c "Set :SUFeedURL ${FEED:?}" $APP/Contents/Info.plist
/usr/libexec/PlistBuddy -c "Set :SUPublicEDKey ${SPARKLE_KEY:?}" $APP/Contents/Info.plist

# 3. Sign with Developer ID and the hardened runtime, inside out (Sparkle's helpers
# first, then the frameworks, then the app). An SSH session cannot use the login
# keychain, where the certificate is, so the signing runs as a one-shot launchd job in
# the logged-in session and this script waits for it.
cat >/tmp/party-sign.sh <<EOF
#!/bin/bash
set -euo pipefail
cd "$PWD"
sign() { codesign --force --options runtime --timestamp --sign "$IDENTITY" "\$@"; }
S=$APP/Contents/Frameworks/Sparkle.framework/Versions/B
sign "\$S/XPCServices/Installer.xpc"
sign --preserve-metadata=entitlements "\$S/XPCServices/Downloader.xpc"
sign "\$S/Autoupdate"
sign "\$S/Updater.app"
for f in $APP/Contents/Frameworks/*; do sign "\$f"; done
sign --entitlements Party-macOS/Party.entitlements $APP
codesign --verify --deep --strict $APP
[ -z "\${1:-}" ] || sign "\$1"
echo signed
EOF
chmod +x /tmp/party-sign.sh
in_session() { # run /tmp/party-sign.sh [arg] in the logged-in session, and wait
  local label=com.sapidlabs.party.sign log=/tmp/party-sign.log
  rm -f $log
  cat >/tmp/$label.plist <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$label</string>
<key>ProgramArguments</key><array><string>/bin/bash</string><string>-c</string>
<string>/tmp/party-sign.sh ${1:-}; echo "exit \$?"</string></array>
<key>RunAtLoad</key><true/>
<key>StandardOutPath</key><string>$log</string>
<key>StandardErrorPath</key><string>$log</string>
</dict></plist>
EOF
  launchctl bootout gui/$(id -u)/$label 2>/dev/null || true
  launchctl bootstrap gui/$(id -u) /tmp/$label.plist
  for _ in $(seq 120); do grep -q '^exit ' $log 2>/dev/null && break; sleep 1; done
  launchctl bootout gui/$(id -u)/$label 2>/dev/null || true
  grep -q '^exit 0' $log || { echo "signing failed:"; cat $log; exit 1; }
}
in_session

rm -rf $DIST && mkdir -p $DIST

# 4. Notarize the app and staple the ticket to it, so it opens offline too.
if [ "$QUICK" != 1 ]; then
  key_id=$(python3 -c "import json;print(json.load(open('$KEYS/asc-key.json'))['key_id'])")
  issuer=$(python3 -c "import json;print(json.load(open('$KEYS/asc-key.json'))['issuer_id'])")
  notarize() {
    xcrun notarytool submit "$1" --key "$KEYS/AuthKey_$key_id.p8" --key-id "$key_id" \
      --issuer "$issuer" --wait >/tmp/party-notary.log 2>&1 && grep -q "status: Accepted" /tmp/party-notary.log ||
      { cat /tmp/party-notary.log; exit 1; }
  }
  ditto -c -k --keepParent $APP $DIST/Party.zip
  notarize $DIST/Party.zip
  xcrun stapler staple -q $APP
  rm $DIST/Party.zip

  # 5. The disk image people download: the app and a link to Applications.
  stage=$(mktemp -d)
  cp -R $APP "$stage/"
  ln -s /Applications "$stage/Applications"
  hdiutil create -quiet -volname Party -srcfolder "$stage" -ov -format UDZO $DIST/Party.dmg
  rm -rf "$stage"
  in_session "$PWD/$DIST/Party.dmg"
  notarize $DIST/Party.dmg
  xcrun stapler staple -q $DIST/Party.dmg

  # 6. The Sparkle feed for this build.
  sig=$(Pods/Sparkle/bin/sign_update --ed-key-file "$KEYS/party-sparkle-ed25519.key" $DIST/Party.dmg)
  cat >$DIST/appcast.xml <<EOF
<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">
  <channel>
    <title>Party</title>
    <item>
      <title>$VERSION ($BUILD)</title>
      <pubDate>$(date -R)</pubDate>
      <sparkle:version>$BUILD</sparkle:version>
      <sparkle:shortVersionString>$VERSION</sparkle:shortVersionString>
      <sparkle:minimumSystemVersion>14.0</sparkle:minimumSystemVersion>
      <enclosure url="$DOWNLOAD" type="application/octet-stream" $sig/>
    </item>
  </channel>
</rss>
EOF
fi

# 7. Install here. A running Party is quit and reopened behind whatever is in front.
was_running=0
pgrep -xq Party && was_running=1 && osascript -e 'quit app "Party"' 2>/dev/null || true
for _ in 1 2 3 4 5; do pgrep -xq Party || break; sleep 1; done
rm -rf /Applications/Party.app && cp -R $APP /Applications/
[ $was_running = 1 ] && open -g /Applications/Party.app
echo "Party $VERSION ($BUILD) is in /Applications."
