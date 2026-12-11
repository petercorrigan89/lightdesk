# 0007: Dark only, never colour alone, colours named

**Status:** Accepted, 30 Nov 2026.

## Context
Peter is colour blind. He can't tell blue from purple, and his exact type is unknown. Screens that show meaning by
colour alone, and light themes, don't work for him.

## Decision
- Every interface is dark: the app, the widget, the web page, the virtual room, every report. No light theme, and
  never follow a device's light mode.
- Never use colour alone. Anything shown by colour also has a name, a number, an icon, a shape or a clear lightness
  difference.
- Colours are always named (names and/or numbers, not only swatches), on screen and in anything he checks.
- In tests he watches, use differences he can see for sure: brightness, on and off.

## Consequences
- Every palette swatch and status display carries a text label.
- Design reviews check the screen in greyscale as well.

## How it's enforced
Code review and the rules check before merge. No automatic check yet.
