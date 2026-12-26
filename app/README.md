# Party app

React Native 0.83 (no Expo), Android first. Your projects as a party of pixel
characters, the Claude Code sessions working in them, the cards they wait on you for, and
chats with Claude Code in a project. It talks to one Party server (`../server`, contract
in `../docs/api.md`).

```bash
npm ci
npx jest && npx tsc --noEmit                                         # tests and types
cd android && ./gradlew assembleRelease -PbuildNumber=$(date +%s)    # arm64 release APK
# -> android/app/build/outputs/apk/release/app-release.apk
npm run icon                                                         # redraw the launcher icons
```

The release build is signed with the debug keystore, so it installs over itself.

**Updates.** `./ship.sh [--notes "..."]` builds the APK with the Unix time as its build
number (versionCode) and publishes it to the server in `PARTY_URL`/`PARTY_TOKEN` or
`~/.config/party/client.toml` (`POST /releases/android`; `--dry-run` only builds). The app
checks `GET /releases/android/latest` on launch and on resume (at most every ten
minutes), offers a newer build in a bar above the tabs, downloads it with progress,
checks its sha256 and hands it to the package installer (`src/selfUpdate.ts`,
on the shared `updatekit` package). Settings shows the installed build and Check for updates.

**The home screen widget** (Android, `android/.../widget/`, `src/widget.ts`) is every
project's icon in a scrolling grid. It fills itself from `GET /projects` (pinned first, then
by name), so a new project appears without anyone adding it: when the app sees the list
change, and every hour. A tap opens `ComposeActivity`, a message box over the home screen;
Send is one `POST /chats` with the text. All of it is Kotlin, so nothing waits for React
Native to start. An unsent message is kept per project, and Continue in Party carries it to
the app's new chat (`party://new/<project id>?text=`). Settings has a button that adds the
widget. Each widget's column count (Auto, or 3 to 8) is its own setting: long-press it, then
the launcher's settings button (`WidgetSettingsActivity`). On Android 12 and later every tile
is handed to the launcher up front (`RemoteCollectionItems`), so scrolling never waits for
this app; icons are fetched six at a time (`/icon?size=`), and each widget is
handed them at the size it draws them: three quarters of a column, so fewer columns means
larger icons. An app update or a restart puts the widget back to its initial layout until the
next draw, so that layout says "Loading projects…", never "No projects yet". A launcher can lose that draw
(seen on a Samsung), so it is made again 5 s and a minute later (`RedrawJob`) and when Party first goes
behind. Each fetch tells the server how the last draw went (`GET /projects?widget=`, in its access log). Its picker preview (`drawable/widget_preview.png`) is drawn with made-up names.

**The New app widget** (`NewAppWidget.kt`) is a second widget: one tap opens the same message
box, and Send posts the text to `POST /new-app`. The server names the app, makes a project for
it and starts an agent on it, following the instructions file in its `new_app_skill` setting.
The new project's tile is in the projects widget as soon as it is made, with its icon once the
agent has drawn one. Settings can add either widget.

**Demo mode** (Settings, or "Try the demo" on the first screen) answers every call from an
in-memory party (`src/api/mock.ts`): no server needed, and it is what the tests and the
screenshots run on.

## Layout

| Path | What |
|---|---|
| `src/units/` | the characters: `look.ts` and `pixels.ts` (a pure port of Gus's `unit_sprite.dart`, output pinned by `__tests__/sprites.test.ts`), `random.ts` (Dart's `Random`, bit for bit), `Sprite.tsx` (SVG, one rect per run), `UnitsGrid.tsx`, `sheets.tsx` (filter, unit menu, character editor), `stats.ts` (Lv, HP, MP, CT, filter and sort) |
| `src/screens/` | Party (units or recent chats), Agents, a project, a chat, Settings, Projects & folders, the first run |
| `src/agents/` | an agent's tile and its cards: the ask form, secrets |
| `src/api/` | the client (bearer token, stored on the device), the types, the demo server |
| `src/store.ts` | projects, agents and settings, polled and shared by every tab |
| `src/selfUpdate.ts` | the in-app updater |
| `tool/` | the launcher icon, drawn from the sprite code |

## Checking a screen at 340 px and 1.3x text

`__tests__/narrow.test.tsx` renders every screen at 340 px with the font scaled and fails
on any text in a row that is not told how to end. On a phone, the real look:

```bash
adb shell wm density 508 && adb shell settings put system font_scale 1.3   # ~340 dp wide
adb shell wm density reset && adb shell settings put system font_scale 1.0
```
