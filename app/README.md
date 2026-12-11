# Lighting Desk app

The phone remote for the lighting desk, in Flutter (Android first; also runs as a web page), with a home-screen
widget written in Kotlin. The design is prototype v5 (`docs/design/app-prototype/desk-prototype-v5.html`). The simple
web page in `web/` stays as it is.

## How it finds the desk

Home network first (the Pi's Wi-Fi and cable addresses, both at the same time), then Tailscale (the Pi's name). The defaults are at the top of `lib/desk.dart`.
Both can be changed in the app (the gear on Home → Connection). If neither answers, it says so and offers a
button that opens the Tailscale app.

It speaks the same WebSocket messages as `web/app.js` (see `lightdesk/server.py`).

## Files

- `lib/desk.dart` — the connection, the desk's state, and every message the app sends
- `lib/home.dart` — Home: brightness, the three modes, the Now panel, the power button
- `lib/scope.dart` — what you're controlling (rooms, groups, bulbs; fixtures as one light)
- `lib/mode.dart` — a mode's page (Settings ›, or press and hold a mode)
- `lib/vibe.dart` — Shape this vibe, including Listening
- `lib/room.dart` — the room plan and hand control for a light
- `lib/palettes.dart` — palettes in families, and making your own
- `lib/looks.dart` — Moments (the desk's saved looks); not on Home since 18 Oct 2026, kept for now
- `lib/house.dart` — the house page: on/off, what it hears and chose, habits, connection
- `lib/widgets.dart`, `lib/theme.dart`, `lib/colours.dart` — shared pieces, the dark theme, colour names
- `lib/connect.dart`, `lib/power_widget.dart` — trying the desk's addresses, and the home-screen widget's side of the app
- `android/app/src/main/kotlin/` — the widget itself and the push messages that keep it right

## Desk features the app expects

- Vibes (snapshot `vibes`; `vibe_try`, `vibe_save`, `vibe_reset`, `vibe_delete`): Shape this vibe's dials,
  patterns, colours at once, Save / Save as new / Reset / Delete.
- Living's day curve (`mode.day`, `day_set`) and Theatre's levels (`mode.theatreLevels`, `theatre_levels`).
- Hall dimmer (snapshot `hallDimmer`, `hall_dimmer`) on the house page.
- The house deciding (snapshot `house`; `house_auto`, `house_release`, `habit_forget`).

On a desk without one of these, its controls show greyed out with "Not on the desk yet" (or, for the hall,
don't show), so the app works on older desks too. Groups made in the app are kept on the phone.

## Building (on the laptop)

Flutter is at `C:\dev\flutter\bin\flutter` and needs `JAVA_HOME=C:\dev\jdk17`.

```
flutter build apk --release      # build/app/outputs/flutter-apk/app-release.apk
flutter build web --release      # build/web
```

`scripts/install-app.ps1` builds the app and puts it on the phone. The build also needs
`android/app/google-services.json`, which is not in git. The checks, which need no Firebase file:

```
flutter analyze
flutter test
```
