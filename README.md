# firefox-meridian

A Meridian token theme and window-control mod for Firefox 162 and newer.

It keeps Firefox's native toolbar, horizontal tab, vertical tab, Split View, sidebar, and `about:*` page layouts intact while replacing Nova's violet palette, lavender grays, toolbox gradient, and window buttons with Meridian's colors, surface tint, corner scale, shadow policy, typography, and 14 px circular window controls.

## What it changes

- Live light and dark mode via CSS `light-dark()` (follows the `org.freedesktop.appearance` `color-scheme` portal under Firefox's system theme, and follows explicit Light/Dark themes when chosen in Firefox).
- Live accent color via CSS `AccentColor` from `org.freedesktop.appearance` `accent-color`, deriving Meridian 0.7.0's perceptual Oklab surface palette (cool-neutral graphite when untinted, accent-toned when tinted) and contrast-safe button and ink forms in CSS.
- Removes Nova's violet-to-orange toolbox gradient and selected tab border gradient, leaving third-party add-on themes, forced-colors, and high-contrast modes alone.
- Restyles Linux CSD window buttons (`minimize`, `maximize`/`restore`, `close`) to Meridian's 14 px circles with 8 px 1.5 px-stroke symbolic glyphs, 9 px spacing, neutral circles by default (with unfocused dimming and red Close hover), and optional Colored Window Buttons mode while preserving native `button-layout` visibility, order, and side.
- Syncs Meridian settings that Firefox cannot read from the portal (`~/.config/meridian/{appearance,surfaces,window-borders,fonts}.toml`: corner scale, simple corners, density, colored window buttons, surface tint toggle and strength, surface shadows, double-hairline floating borders, and interface/monospace fonts) into `theme/meridian-config.css`.
- Applies Meridian's double-hairline rim (1 px dark outer outline paired with a 1 px translucent white inner specular rim) to context menus, arrow panels, Ctrl+Tab, the open address bar popover, tooltips, status label, and modal dialogs when `window-borders.toml` has `enabled = true` (default), leaving outer toplevel window framing to the compositor.
- Skins Firefox's internal pages (`about:preferences`, `about:settings`, `about:addons`, `about:newtab`, `about:home`, `about:privatebrowsing`, and other `about:` / `chrome://` pages) without injecting rules into ordinary websites or `about:blank`.

## Installation

```sh
./scripts/install.sh
```

`install.sh` detects native (`~/.config/mozilla/firefox` and `~/.mozilla/firefox`), Flatpak, and Snap profiles from `profiles.ini`, installs the theme into `<profile>/chrome/firefox-meridian/`, prepends `@import` lines to `userChrome.css` and `userContent.css`, writes the required prefs to `user.js`, and runs `scripts/sync-meridian.py`.

Restart Firefox after installing.

Options:

- `./scripts/install.sh --profile /path/to/profile` targets a specific profile directory.
- `./scripts/install.sh --link` symlinks this repository for live editing.
- `./scripts/install.sh --no-userjs` leaves `user.js` untouched.
- `./scripts/install.sh --no-sync` skips reading `~/.config/meridian/*.toml` (uses Meridian defaults: Large 1.5x corners, Default density, neutral window buttons, 3.5% surface tint, shadows off, double-hairline floating borders on, Manrope font).
- `./scripts/install.sh --pin-accent` pins the named accent from `appearance.toml` instead of using live `AccentColor`.
- `./scripts/install.sh --sync-only` refreshes `meridian-config.css` in installed profiles after changing Meridian settings.
- `./scripts/install.sh --install-systemd` installs and enables a systemd user `.path` unit (`firefox-meridian-sync.path`) that re-runs `sync-meridian.py --all-profiles` when `appearance.toml`, `surfaces.toml`, `window-borders.toml`, or `fonts.toml` changes (changes apply on next Firefox launch).
- `./scripts/install.sh --uninstall` removes the theme folder or symlink, `@import` lines, managed `user.js` block, empty `chrome/` folder, and (without `--profile`) the systemd user sync units. Firefox copies `user.js` preferences into `prefs.js` on startup, so removing the theme restores vanilla appearance on restart while leaving those four preferences enabled unless reset in `about:config`.

## Manual `about:config` overrides

Boolean preferences created in `about:config` override synced values from `meridian-config.css`:

| Preference | Effect |
| --- | --- |
| `meridian.accent.teal` (or `blue`, `violet`, `pink`, `orange`, `amber`, `green`, `slate`) | Override live `AccentColor` with a Meridian preset |
| `meridian.corners.none` / `small` / `default` / `large` / `largest` | Set corner scale (0%, 50%, 100%, 150%, 200%) |
| `meridian.corners.simple` | Allow circular pill ends on controls |
| `meridian.surfaces.tint.off` / `subtle` / `default` / `strong` | Set surface accent tint (0%, 3%, 5%, 8%) |
| `meridian.shadows.enabled` / `disabled` | Toggle floating surface and card shadows |
| `meridian.window-borders.enabled` / `disabled` | Toggle double-hairline borders on menus, panels, popups, tooltips, and dialogs |
| `meridian.density.compact` / `default` / `comfortable` | Set control radius and menu/list row density tier |
| `meridian.window-buttons.colored` / `neutral` | Switch between colored and neutral circular window buttons |
| `meridian.font.system` | Use the system UI font instead of Manrope |

## Layout

- `userChrome.css`, `userContent.css`: entrypoints imported from the profile `chrome/` directory.
- `theme/tokens.css`: Meridian Oklab surface, accent, signal, corner, shadow, font, and motion tokens.
- `theme/meridian-config.css`: generated overrides written by `scripts/sync-meridian.py`.
- `theme/prefs.css`: `@media -moz-pref(...)` overrides.
- `theme/nova-tokens.css`: Firefox 162 Nova design-token remapping.
- `theme/menus.css`: shared XUL context menu and dropdown (`menupopup`) styling for chrome, Library, and `about:` pages.
- `theme/dialogs.css`: shared double-hairline rim styling for modal dialogs and subdialogs across chrome and `about:` pages.
- `theme/downloads.css`: shared Downloads list styling for `about:downloads` and the Library Downloads view.
- `theme/chrome/window-buttons.css`, `icons/window-*.svg`: Meridian 14 px circular window buttons and symbolic glyphs.
- `theme/chrome/chrome-polish.css`: address bar and results popover rounding, findbar, bookmark panel, Ctrl+Tab, vertical tab selection, Private Browsing accent, panels, and tooltips.
- `theme/chrome/library.css`: Library and Downloads window (`Ctrl+Shift+Y` / `Ctrl+Shift+O`) toolbar, inset sidebar tree, content table, and details pane.
- `theme/content/in-content.css`: internal `about:` pages, `moz-page-nav`, `moz-toggle`, `about:newtab`, and `about:privatebrowsing`.
- `configuration/user.js`: required Firefox preferences.
- `scripts/sync-meridian.py`, `scripts/install.sh`, `systemd/`: config sync, installer, and optional user path unit.
