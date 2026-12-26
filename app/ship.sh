#!/usr/bin/env bash
# Ship the Party phone app: build the arm64 release APK and publish it to a Party server,
# which the app updates itself from (src/selfUpdate.ts, updatekit).
#
# The build number is the Unix time, captured once: the APK is built with it as its
# versionCode and published with it as `build`, which the app compares with its own.
# The server comes from the environment (PARTY_URL, PARTY_TOKEN) or
# ~/.config/party/client.toml (url = "...", token = "..."), as the party CLI reads it.
#
#   ./ship.sh                 build and publish
#   ./ship.sh --notes "..."   with release notes
#   ./ship.sh --dry-run       build only, print what would be sent
set -euo pipefail
cd "$(dirname "$0")"

notes=""
dry=0
while [ $# -gt 0 ]; do
  case "$1" in
    --notes) notes="$2"; shift 2;;
    --dry-run) dry=1; shift;;
    *) echo "unknown argument: $1" >&2; exit 2;;
  esac
done

config="${PARTY_CLIENT_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/party/client.toml}"
read_toml() { [ -f "$config" ] && sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*[\"']\\(.*\\)[\"'][[:space:]]*$/\\1/p" "$config" | head -1; }
url="${PARTY_URL:-$(read_toml url || true)}"
token="${PARTY_TOKEN:-$(read_toml token || true)}"
if [ -z "$token" ] && [ -f "${XDG_CONFIG_HOME:-$HOME/.config}/party/token" ]; then
  token="$(cat "${XDG_CONFIG_HOME:-$HOME/.config}/party/token")"
fi
url="${url:-http://127.0.0.1:8140}"
url="${url%/}"

# 0.1.<commits in this repo>: goes up with every change shipped, with nothing to edit.
version="0.1.$(git rev-list --count HEAD)"
build=$(date +%s)
echo "Building Party $version (build $build)…"
# The bundle task does not see a change in node_modules (a new chatkit): without this a
# build can carry the last build's JavaScript (seen 2026-12-03).
rm -rf android/app/build/generated/assets/react android/app/build/intermediates/sourcemaps/react
(cd android && ./gradlew assembleRelease -PbuildNumber="$build" -PappVersion="$version" -q)
apk=android/app/build/outputs/apk/release/app-release.apk
size=$(stat -c%s "$apk")
sha=$(sha256sum "$apk" | cut -d' ' -f1)
echo "Built $apk ($((size / 1048576)) MB, sha256 $sha)"

if [ "$dry" = 1 ]; then
  echo "Dry run: would POST $url/releases/android (build=$build version=$version)"
  exit 0
fi
[ -n "$token" ] || { echo "No token: set PARTY_TOKEN or token in $config" >&2; exit 1; }

echo "Publishing to $url…"
out=$(curl -sS -w '\n%{http_code}' -X POST "$url/releases/android" \
  -H "Authorization: Bearer $token" \
  -F "file=@$apk;type=application/vnd.android.package-archive" \
  --form-string "build=$build" --form-string "version=$version" --form-string "sha256=$sha" --form-string "notes=$notes")
code=$(printf '%s' "$out" | tail -n1)
body=$(printf '%s' "$out" | sed '$d')
echo "$body"
if [ "$code" -ge 200 ] && [ "$code" -lt 300 ]; then
  echo "Published build $build. Party offers it on its next launch or resume."
else
  echo "Publishing failed (HTTP $code)" >&2
  exit 1
fi
