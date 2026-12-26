#!/usr/bin/env bash
# Ship the Party Mac app. Run on the server's machine; the build happens on a Mac over ssh.
#
#   ./ship-mac.sh           build, sign, notarize, install on the Mac, publish the update
#   ./ship-mac.sh --quick   build and install only, signed but not notarized (to look at it)
#
# The working tree is copied to ~/Dev/party-mac on the Mac and built there with xcodebuild
# (macos/build-on-mac.sh). The app is react-native-macos (macos/) with the JS bundle built
# in, so it needs no Metro. The build number is the Unix time, which is what Sparkle compares.
#
# Updates come from the Party server itself (docs/mac.md):
#   <data dir>/releases/mac/Party-<build>.dmg   signed, notarized and stapled
#   <data dir>/releases/mac/appcast.xml         the Sparkle feed naming it, written LAST
#
# Your values live in ~/.config/party/mac.env, not here:
#   PARTY_MAC_HOST      the Mac's ssh name                       (default: macbook)
#   PARTY_PUBLIC_URL    where installed apps reach this server   (the update feed and DMGs)
#   PARTY_SIGN_ID       "Developer ID Application: Your Name (TEAMID)"
#   PARTY_SPARKLE_KEY   Sparkle's public EdDSA key (the private half stays on the Mac, in
#                       $PARTY_KEYS/party-sparkle-ed25519.key, beside the notarization key)
set -euo pipefail
cd "$(dirname "$0")"

quick=0
for a in "$@"; do
  case $a in
    --quick) quick=1 ;;
    *) echo "ship-mac.sh: unknown option $a" >&2; exit 2 ;;
  esac
done

[ -f "$HOME/.config/party/mac.env" ] && . "$HOME/.config/party/mac.env"
MAC=${PARTY_MAC_HOST:-macbook}
SERVER=${PARTY_PUBLIC_URL:?set PARTY_PUBLIC_URL in ~/.config/party/mac.env}
: "${PARTY_SIGN_ID:?set PARTY_SIGN_ID in ~/.config/party/mac.env}"
: "${PARTY_SPARKLE_KEY:?set PARTY_SPARKLE_KEY in ~/.config/party/mac.env}"
version="0.1.$(git rev-list --count HEAD)"  # as ship.sh numbers it
build=$(date +%s)
out="$HOME/.local/share/party/releases/mac"

rsync -a --delete --exclude node_modules --exclude android --exclude macos/Pods \
  --exclude macos/build --exclude macos/dist ./ "$MAC:Dev/party-mac/"
ssh "$MAC" "zsh -lic 'cd ~/Dev/party-mac && VERSION=$version BUILD=$build DOWNLOAD=$SERVER/releases/mac/Party-$build.dmg FEED=$SERVER/releases/mac/appcast.xml SIGN_ID=\"$PARTY_SIGN_ID\" SPARKLE_KEY=$PARTY_SPARKLE_KEY KEYS=\"${PARTY_KEYS:-}\" QUICK=$quick macos/build-on-mac.sh'"

# A first install connects without the first screen: the server and its token go in the
# app's defaults once (AppDelegate.swift reads them; the app keeps its own after that).
if ! ssh "$MAC" 'defaults read com.sapidlabs.party token' >/dev/null 2>&1; then
  ssh "$MAC" "defaults write com.sapidlabs.party server $SERVER && defaults write com.sapidlabs.party token $(cat ~/.config/party/token)"
fi

if [ $quick = 1 ]; then
  echo "Quick build $build installed on $MAC (not notarized, not published)."
  exit 0
fi

# Publish: the disk image, then the feed that names it, so Sparkle never sees a build
# before its file is whole. The last three images are kept.
mkdir -p "$out"
rsync -a "$MAC:Dev/party-mac/macos/dist/Party.dmg" "$out/.Party-$build.dmg"
mv "$out/.Party-$build.dmg" "$out/Party-$build.dmg"
rsync -a "$MAC:Dev/party-mac/macos/dist/appcast.xml" "$out/.appcast.xml"
mv "$out/.appcast.xml" "$out/appcast.xml"
ls -1t "$out"/Party-*.dmg | tail -n +4 | xargs -r rm -f
echo "Published Mac build $build: $SERVER/releases/mac/Party-$build.dmg"
