# The Mac app

React Native for macOS (`app/macos`, react-native-macos 0.83), the same screens as the
phone, since 2026-12-06.

## What is different on the Mac

- **Always the wide layout.** The window is wider than 600 points, so it is the rail, the
  list and the page (`WideShell`), as on the open Fold.
- **Sheets are dialogs** in the middle of the window, drawn by chatkit's `Layer` (React
  Native's `Modal` takes the Mac app down when it opens).
- **No safe area library and no file picker.** Both have no Mac side and are left out of
  the Mac build (`app/react-native.config.js`). Screens import `src/safeArea` (zeros on the
  Mac) and `src/files` (no picker on the Mac: the chat has no +, a file drop says to send
  it from the phone).
- **It connects itself.** The first launch reads the server and token from the app's
  defaults (`defaults write com.sapidlabs.party server … token …`, which `ship-mac.sh`
  sets once), so the first screen is skipped. After that the app keeps its own.
- **No APK updates and no keyboard pictures.** Those are the phone's.

## Building and shipping

Run on the server's machine; the build happens on a Mac over ssh, in `~/Dev/party-mac`.
The values that are yours (the Mac's ssh name, the server's public address, your Developer
ID identity and your Sparkle key) go in `~/.config/party/mac.env`; `app/ship-mac.sh` lists them.

| Command | What |
|---|---|
| `app/ship-mac.sh --quick` | build, sign, install on the Mac. Not notarized, not published |
| `app/ship-mac.sh` | the same, notarized, and published as the update |

The first build compiles React Native: about 20 minutes and 4.5 GB in
`~/Dev/party-mac/macos/build`. Later ones are incremental.

## Updates

Sparkle, from Party's own server (Party has no GitHub remote). `ship-mac.sh` puts
`Party-<build>.dmg` and then `appcast.xml` in `<data dir>/releases/mac/`, and the server
serves both WITHOUT a token (`auth.MAC_OPEN`), since Sparkle sends none. The app reads
its server's `releases/mac/appcast.xml` (set at build time from `PARTY_PUBLIC_URL`) hourly and installs a newer build
when it quits; Party → Check for Updates… checks now. Updates are signed with
`party-sparkle-ed25519.key` in the Mac's keys folder (`PARTY_KEYS`, default `~/private_keys`).
Keep a copy somewhere safe.
**If that key is lost, installed copies can never update again.**

## Looking at the running app (for an agent)

```bash
ssh macbook 'pkill -USR1 -x Party'      # draws the window to /tmp/party-live/window-0.png
ssh macbook 'echo "150 215" > /tmp/party-live/click; pkill -USR2 -x Party'   # clicks there
```

Click coordinates are points from the window's top left: the snapshot's pixels halved.
