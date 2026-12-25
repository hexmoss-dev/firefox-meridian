# Security

Please report a vulnerability privately instead of in a public issue: through
[a private advisory](https://github.com/hexmoss-dev/firefox-meridian/security/advisories/new)
on GitHub, or by mail to sachesi <xsachesi@pm.me>. Say what you found, how to reproduce it,
and which version you ran; a fix is worked out with you before anything is published.

Only the latest state on `main` gets fixes.

## What counts

The installer and sync script read `~/.config/meridian/*.toml` and Firefox `profiles.ini`,
then write generated CSS, profile `chrome/` imports, a managed `user.js` block, and
optional user systemd units. The parts where a mistake matters most:

- File and path handling in `scripts/install.sh` and `scripts/sync-meridian.py`, which must
  stay inside the selected Firefox profile and user systemd unit directories without
  following crafted links or overwriting unrelated files.
- CSS generation from TOML settings such as font names or accent choices, which must
  validate or reject malformed values so configuration input cannot break out of CSS
  declarations or inject arbitrary rules into `theme/meridian-config.css`.
- In-content stylesheet scoping in `userContent.css`, which must keep rules restricted to
  `chrome://`, `resource://`, and internal `about:` pages so theme rules do not leak onto
  ordinary websites.

A misaligned control or unstyled widget after a Firefox update is a bug; please file it as
an ordinary issue.
