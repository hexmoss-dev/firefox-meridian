from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


class InstallScriptAndPrefsTests(unittest.TestCase):
    def test_prefs_css_default_surface_tint_is_3_5_percent(self) -> None:
        prefs = (REPO_ROOT / "theme" / "prefs.css").read_text(encoding="utf-8")
        match = re.search(
            r'@media\s+-moz-pref\("meridian\.surfaces\.tint\.default"\)\s*\{[^}]*--mrdn-surface-tint:\s*([^;]+);',
            prefs,
            re.DOTALL,
        )
        self.assertIsNotNone(match, "missing meridian.surfaces.tint.default media block")
        self.assertEqual(match.group(1).strip(), "3.5%")

    def test_systemd_path_unit_uses_xdg_config_specifier(self) -> None:
        unit = (REPO_ROOT / "systemd" / "firefox-meridian-sync.path").read_text(encoding="utf-8")
        self.assertIn("PathChanged=%E/meridian\n", unit)
        self.assertIn("PathChanged=%E/meridian/window-borders.toml\n", unit)
        self.assertNotIn("%h/.config/meridian", unit)

    def test_prefs_css_window_borders_overrides(self) -> None:
        prefs = (REPO_ROOT / "theme" / "prefs.css").read_text(encoding="utf-8")
        enabled = re.search(
            r'@media\s+-moz-pref\("meridian\.window-borders\.enabled"\)\s*\{([^}]*\{[^}]*\})',
            prefs,
            re.DOTALL,
        )
        disabled = re.search(
            r'@media\s+-moz-pref\("meridian\.window-borders\.disabled"\)\s*\{([^}]*\{[^}]*\})',
            prefs,
            re.DOTALL,
        )
        self.assertIsNotNone(enabled, "missing meridian.window-borders.enabled media block")
        self.assertIsNotNone(disabled, "missing meridian.window-borders.disabled media block")
        self.assertIn("--mrdn-floating-border: var(--mrdn-surface-rim-outer);", enabled.group(1))
        self.assertIn("--mrdn-floating-inner-rim: var(--mrdn-surface-rim-inner);", enabled.group(1))
        self.assertIn("--mrdn-floating-border: var(--mrdn-rim);", disabled.group(1))
        self.assertIn("--mrdn-floating-inner-rim: 0 0 0 0 transparent;", disabled.group(1))

    def test_unclosed_userjs_begin_marker_fails_without_wiping_prefs(self) -> None:
        install_sh = REPO_ROOT / "scripts" / "install.sh"
        original = (
            'user_pref("before.pref", 1);\n'
            "// BEGIN firefox-meridian\n"
            'user_pref("custom.keep", true);\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "prof.default"
            profile.mkdir()
            userjs = profile / "user.js"
            userjs.write_text(original, encoding="utf-8")

            for extra in ([], ["--uninstall"]):
                res = subprocess.run(
                    ["bash", str(install_sh), "--profile", str(profile), "--no-sync", *extra],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(res.returncode, 0, f"expected failure for args {extra}")
                self.assertEqual(userjs.read_text(encoding="utf-8"), original)

    def test_install_systemd_escapes_special_chars_and_forwards_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            weird_repo = base / "repo & | %space"
            for name in ("scripts", "systemd", "theme", "icons", "configuration"):
                shutil.copytree(REPO_ROOT / name, weird_repo / name)
            shutil.copy2(REPO_ROOT / "userChrome.css", weird_repo / "userChrome.css")
            shutil.copy2(REPO_ROOT / "userContent.css", weird_repo / "userContent.css")

            profile = base / "prof.default"
            profile.mkdir()
            custom_cfg = base / "cfg & %dir"
            custom_cfg.mkdir()
            xdg_config = base / "xdg-config"
            env = dict(os.environ)
            env["XDG_CONFIG_HOME"] = str(xdg_config)
            env["XDG_RUNTIME_DIR"] = str(base / "no-bus")

            res = subprocess.run(
                [
                    "bash",
                    str(weird_repo / "scripts" / "install.sh"),
                    "--profile",
                    str(profile),
                    "--no-sync",
                    "--pin-accent",
                    "--config-dir",
                    str(custom_cfg),
                    "--install-systemd",
                ],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)

            unit_dir = xdg_config / "systemd" / "user"
            service = (unit_dir / "firefox-meridian-sync.service").read_text(encoding="utf-8")
            path_unit = (unit_dir / "firefox-meridian-sync.path").read_text(encoding="utf-8")

            self.assertNotIn("@SYNC_SCRIPT@", service)
            escaped_script = str(weird_repo / "scripts" / "sync-meridian.py").replace("%", "%%")
            escaped_cfg = str(custom_cfg).replace("%", "%%")
            self.assertIn(f'"{escaped_script}"', service)
            self.assertIn("--pin-accent", service)
            self.assertIn(f'--config-dir "{escaped_cfg}"', service)
            self.assertIn(f"PathChanged={escaped_cfg}\n", path_unit)


if __name__ == "__main__":
    unittest.main()
