# MediaShelf for iOS

Native SwiftUI client for the MediaShelf backend in this repo. Same API, same accounts, same self-hosted stack. Built for iPhone Duo first, works on any iPhone running iOS 27.

Read `DESIGN-BRIEF.md` before changing any screen. It's the contract for what each screen does and how it folds.

## Build

You need Xcode 27 and [XcodeGen](https://github.com/yonaskolb/XcodeGen).

```bash
brew install xcodegen
cd ios
xcodegen generate
open MediaShelf.xcodeproj
```

The `.xcodeproj` is gitignored. `project.yml` is the source of truth; rerun `xcodegen generate` after adding files or changing settings. Xcode will also pick up new files automatically since the target uses a folder reference.

Put your Apple team ID in `Team.xcconfig` (gitignored, one line: `DEVELOPMENT_TEAM = ABCDE12345`), then run on your phone or the iPhone Duo simulator. Without that file, pick your team in Xcode under Signing & Capabilities for both the app and the widget, again after every `xcodegen generate`.

### Home Screen widget

`MediaShelfWidget` shows the last Turntable picks in small, medium, and large. Tapping a record opens it in the app, **Spin this** logs a play, and the arrow asks for new picks. It works with free signing because it opens its own app with `mediashelf://` links. It reads the server's public Turntable feed, which needs `PUBLIC_YEAR_USER` on the server, from the address in `MediaShelfServer` in `project.yml`.

### Website links for the Claude widget (needs the paid Apple Developer Program)

The widget's **Spin this** button opens `https://shelf.marchettimedia.com/turntable?spin=<id>`. For that to open the app instead of Safari, the app has to claim the site's links, and Apple only allows that on a paid team. So it's a separate spec, left out of the normal build:

1. Generate with `xcodegen generate --spec project-links.yml` and pick the paid team.
2. Add `frontend/public/.well-known/apple-app-site-association` with that team's ID, then deploy the site:

   ```json
   {"applinks": {"details": [{"appIDs": ["TEAMID.com.rcmarchetti.mediashelf"], "components": [{"/": "/turntable"}, {"/": "/collection/*"}]}]}}
   ```

3. Reinstall the app. iOS reads the file at install time.

With free signing the app stops opening after 7 days; run it from Xcode again to renew it. To test links without a paid team: `xcrun simctl openurl booted 'mediashelf://turntable?spin=<id>'`.

## First launch

The sign-in screen asks for the server URL. That's wherever your `docker compose` stack is reachable from the phone, for example `http://rj-server:8084` on the LAN or your Tailscale address. The app stores it in UserDefaults and tokens in the Keychain.

## Layout

```
MediaShelf/
├── App/            Entry point, auth gate, tab bar
├── Core/
│   ├── Auth/       AuthStore (sign in state), Keychain
│   ├── Config/     ServerConfig (base URL)
│   ├── OnDevice/   The phone's own model, and what every pick on it shares
│   ├── Models/     Codable types matching backend/app/schemas
│   └── Network/    APIClient (async, JSON, token refresh)
└── Features/       One folder per tab or screen
    ├── Auth/       Sign in, register           (LoginPage, RegisterPage)
    ├── Home/       Plaques, turntable, recent  (DashboardPage)
    ├── Shelf/      Collection and Up Next      (CollectionPage)
    ├── Upcoming/   Coming soon shelf           (ComingSoonShelf)
    ├── Downloads/  Seerr requests and fixes    (DownloadButton, FixDialog)
    ├── ForYou/     What should I watch, picks  (RecommendationsPage)
    ├── Year/       Year in review              (YearReviewPage)
    ├── Item/       Item detail and editing     (ItemDetailPage)
    ├── Turntable/  Picks, play log, Spin this links (TurntablePage)
    ├── Search/     External search, add        (SearchPage)
    ├── Settings/   Profile, server, household, custom fields (SettingsPage)
    └── Recommendations/  "You might like" on Home
```

Each file has a header comment saying what it does and which React page it replaces.

## How a screen works

Every feature follows the same shape:

1. A `Model` class marked `@MainActor @Observable`. It owns the screen's state and calls `APIClient`.
2. A `View` that creates the model with `@State` and reads from it.
3. The view branches on `horizontalSizeClass`: `.compact` for the outer display and regular iPhones, `.regular` for the inner display.

If you've written React, `@Observable` is roughly a store, `@State` is `useState`, and `.task {}` is `useEffect` with an async body that cancels when the view goes away.

## iPhone Duo notes

- Compact width = outer display. Regular width = inner display. Nothing keys off device model or screen size.
- The shelf grid uses an even column count so it splits cleanly across the fold.
- All bars are system bars with icon and title on every item, so iOS can move them to the side.
- `ItemDetailView` uses `ArrangementView` so the cover and the metadata sit on either side of the hinge when the phone is half open.
- Test every pose with Xcode's device hub, not just portrait.

## Recommendations

Turntable picks, "What should I watch?", "Recommended for you" and "You might like" all run on the phone's own model (Apple Intelligence). Each ask reads the whole library again first.

- The model holds about 4,000 tokens, so `PhonePicker` deals a long list into parts, shortlists each part, then picks from the finalists.
- It only answers with numbers from a list. New titles come from TMDB, or are named by the model and then checked against a real catalog search. Those lookups go through the server, which runs no AI for them.
- When the phone can't (Apple Intelligence off, too slow, an error), the server's AI picks instead. A brass Apple Intelligence symbol marks picks made on the phone.
- `PUT /turntable/picks` and `GET /recommendations/candidates` have to be on the server. Without the first, Turntable picks don't reach the web app or the widget; without the second, new titles come from the server's AI.
- Tests pass a pretend `PhoneModel`; under tests and the mock server the real one is never used.

## Not done yet

- Changing your password. The web page has a form for it, but the server ignores the password it sends.
- Household admin in Settings lists users but doesn't edit them yet.
- Offline cache. Everything fetches live.
