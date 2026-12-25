# Contributing

Bugs and ideas go to the [issue tracker](https://github.com/hexmoss-dev/firefox-meridian/issues);
security problems do not, see [SECURITY.md](SECURITY.md).

Before a change goes in:

- Script syntax checks (`bash -n scripts/install.sh` and
  `python3 -m py_compile scripts/sync-meridian.py`) pass.
- Stylesheets imported from `userContent.css` stay scoped inside `@-moz-document` rules for
  `chrome://`, `resource://`, and `about:` (excluding `about:blank` and `about:srcdoc`) so
  styles do not affect ordinary websites.
- Native Firefox chrome layouts, third-party add-on themes, `forced-colors`, and
  `prefers-contrast` modes remain intact.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/):
  `fix:`, `feat:`, `docs:`, and so on, with a subject that says what changed for someone
  using the theme.
- Options, preferences, and file descriptions in `README.md` change with the files that
  implement them.

## Where things are

    userChrome.css                   entrypoint imported into a profile's chrome/ directory
    userContent.css                  in-content entrypoint for internal Firefox pages
    theme/tokens.css                 Oklab surface, accent, corner, shadow, font, and motion tokens
    theme/meridian-config.css        generated overrides written by scripts/sync-meridian.py
    theme/prefs.css                  @media -moz-pref(...) overrides from about:config
    theme/nova-tokens.css            Firefox design-token remapping
    theme/menus.css                  shared context menu and dropdown styling
    theme/downloads.css              shared downloads list styling
    theme/chrome/window-buttons.css  14 px circular CSD window buttons
    theme/chrome/chrome-polish.css   urlbar, findbar, bookmark panel, tabs, and popups
    theme/chrome/library.css         Library and Downloads window styling
    theme/content/in-content.css     internal about: pages and controls
    icons/window-*.svg               16x16 symbolic window-button glyphs using context-fill
    configuration/user.js            required Firefox preferences
    scripts/install.sh               profile installer, symlinker, and uninstaller
    scripts/sync-meridian.py         reads ~/.config/meridian/*.toml and writes meridian-config.css
    systemd/                         optional user .path and .service units for config sync

`scripts/sync-meridian.py` uses only the Python 3.11+ standard library (`tomllib`), and
`scripts/install.sh` calls it for profile discovery so `profiles.ini` parsing stays in one
place.

## Testing locally

    ./scripts/install.sh --profile /path/to/profile --link      # symlink for live editing
    ./scripts/install.sh --profile /path/to/profile --sync-only # regenerate meridian-config.css
    ./scripts/install.sh --profile /path/to/profile --uninstall # remove managed files and block
    python3 scripts/sync-meridian.py --list-profiles            # list discovered profiles
    bash -n scripts/install.sh                                  # check shell syntax
    python3 -m py_compile scripts/sync-meridian.py              # check Python syntax
