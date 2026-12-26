from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "sync-meridian.py"
SPEC = importlib.util.spec_from_file_location("sync_meridian", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
sync_meridian = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sync_meridian)


class ProfileContainmentTests(unittest.TestCase):
    def test_profiles_in_root_rejects_absolute_traversal_and_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "firefox"
            root.mkdir()
            valid = root / "abc.default"
            valid.mkdir()
            outside = base / "outside"
            outside.mkdir()
            symlink_profile = root / "linked"
            symlink_profile.symlink_to(outside)

            (root / "profiles.ini").write_text(
                "\n".join(
                    [
                        "[Profile0]",
                        "Name=valid",
                        "IsRelative=1",
                        "Path=abc.default",
                        "[Profile1]",
                        "Name=abs",
                        "IsRelative=0",
                        f"Path={outside}",
                        "[Profile2]",
                        "Name=traversal",
                        "IsRelative=1",
                        "Path=../outside",
                        "[Profile3]",
                        "Name=symlink",
                        "IsRelative=1",
                        "Path=linked",
                    ]
                ),
                encoding="utf-8",
            )

            found = sync_meridian._profiles_in_root(root)
            self.assertEqual(found, [valid])

    def test_discover_and_write_atomic_refuse_symlink_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sandbox_root = base / ".var" / "app" / "org.mozilla.firefox" / ".mozilla" / "firefox"
            profile = sandbox_root / "prof.default"
            theme_dir = profile / "chrome" / "firefox-meridian" / "theme"
            theme_dir.mkdir(parents=True)
            victim = base / "victim.txt"
            victim.write_text("keep-me", encoding="utf-8")

            config_css = theme_dir / "meridian-config.css"
            config_css.symlink_to(victim)

            with (
                mock.patch.object(sync_meridian, "discover_firefox_roots", return_value=[sandbox_root]),
                mock.patch.object(sync_meridian, "_profiles_in_root", return_value=[profile]),
            ):
                targets = sync_meridian.discover_installed_targets()
                self.assertEqual(targets, [])

            with self.assertRaises(OSError):
                sync_meridian.write_atomic(config_css, "/* overwrite */")
            self.assertEqual(victim.read_text(encoding="utf-8"), "keep-me")

            # A symlinked theme directory escaping a sandboxed root must also be skipped.
            outside_dir = base / "outside-theme"
            outside_dir.mkdir()
            profile2 = sandbox_root / "prof2.default"
            (profile2 / "chrome" / "firefox-meridian").mkdir(parents=True)
            (profile2 / "chrome" / "firefox-meridian" / "theme").symlink_to(outside_dir)
            with (
                mock.patch.object(sync_meridian, "discover_firefox_roots", return_value=[sandbox_root]),
                mock.patch.object(sync_meridian, "_profiles_in_root", return_value=[profile2]),
            ):
                self.assertEqual(sync_meridian.discover_installed_targets(), [])

    def test_quote_css_family_strips_control_characters(self) -> None:
        quoted = sync_meridian._quote_css_family("Manrope\x00\x07\x1f\x7f Sans")
        self.assertEqual(quoted, '"Manrope Sans"')

    def test_symlinked_sandbox_root_and_profiles_ini_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            outside = base / "outside-root"
            outside_prof = outside / "p.default"
            (outside_prof / "chrome" / "firefox-meridian" / "theme").mkdir(parents=True)
            (outside / "profiles.ini").write_text(
                "[Profile0]\nName=p\nIsRelative=1\nPath=p.default\n",
                encoding="utf-8",
            )

            # Flatpak .mozilla/firefox replaced with symlink to outside host dir
            sandbox_mozilla = base / ".var" / "app" / "org.mozilla.firefox" / ".mozilla"
            sandbox_mozilla.mkdir(parents=True)
            symlinked_root = sandbox_mozilla / "firefox"
            symlinked_root.symlink_to(outside)

            with mock.patch.object(Path, "home", return_value=base):
                self.assertEqual(sync_meridian.discover_firefox_roots(), [])
                self.assertEqual(sync_meridian._profiles_in_root(symlinked_root), [])
                self.assertEqual(sync_meridian.discover_installed_targets(), [])

            # Symlinked profiles.ini inside a real sandbox root must be rejected
            real_root = base / "snap" / "firefox" / "common" / ".mozilla" / "firefox"
            real_root.mkdir(parents=True)
            (real_root / "p.default").mkdir()
            (real_root / "profiles.ini").symlink_to(outside / "profiles.ini")
            self.assertEqual(sync_meridian._profiles_in_root(real_root), [])

            # Symlinked intermediate chrome/theme dir under --profile must be refused
            prof_escape = real_root / "escape.default"
            prof_escape.mkdir()
            (prof_escape / "chrome").symlink_to(outside_prof / "chrome")
            target = prof_escape / "chrome" / "firefox-meridian" / "theme" / "meridian-config.css"
            with self.assertRaises(OSError):
                sync_meridian.write_atomic(target, "/* escape */")
            self.assertFalse(
                (outside_prof / "chrome" / "firefox-meridian" / "theme" / "meridian-config.css").exists()
            )

    def test_install_sh_refuses_symlinks_and_quotes_systemd_execstart(self) -> None:
        import os
        import shutil
        import subprocess

        repo_root = Path(__file__).resolve().parent.parent
        install_sh = repo_root / "scripts" / "install.sh"

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            victim = base / "victim.txt"
            victim.write_text("do-not-touch\n", encoding="utf-8")

            profile = base / ".var" / "app" / "org.mozilla.firefox" / ".mozilla" / "firefox" / "p.default"
            profile.mkdir(parents=True)
            (profile / "user.js").symlink_to(victim)

            for extra in ([], ["--uninstall"]):
                res = subprocess.run(
                    ["bash", str(install_sh), "--profile", str(profile), "--no-sync", *extra],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(res.returncode, 0)
                self.assertEqual(victim.read_text(encoding="utf-8"), "do-not-touch\n")

            profile2 = base / ".var" / "app" / "org.mozilla.firefox" / ".mozilla" / "firefox" / "p2.default"
            outside_chrome = base / "outside-chrome"
            outside_chrome.mkdir()
            outside_marker = outside_chrome / "keep"
            outside_marker.write_text("safe", encoding="utf-8")
            profile2.mkdir(parents=True)
            (profile2 / "chrome").symlink_to(outside_chrome)

            for extra in ([], ["--uninstall"]):
                res2 = subprocess.run(
                    ["bash", str(install_sh), "--profile", str(profile2), "--no-sync", *extra],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(res2.returncode, 0)
                self.assertTrue(outside_marker.exists())
                self.assertFalse((outside_chrome / "firefox-meridian").exists())

            # REPO_DIR with space, ampersand, and pipe must render valid quoted ExecStart=
            weird_repo = base / "repo & | space"
            shutil.copytree(repo_root / "scripts", weird_repo / "scripts")
            shutil.copytree(repo_root / "systemd", weird_repo / "systemd")
            shutil.copytree(repo_root / "theme", weird_repo / "theme")
            shutil.copytree(repo_root / "icons", weird_repo / "icons")
            shutil.copytree(repo_root / "configuration", weird_repo / "configuration")
            shutil.copy2(repo_root / "userChrome.css", weird_repo / "userChrome.css")
            shutil.copy2(repo_root / "userContent.css", weird_repo / "userContent.css")
            good_profile = base / "native-profile"
            good_profile.mkdir()
            xdg_config = base / "xdg-config"
            env = dict(os.environ)
            env["XDG_CONFIG_HOME"] = str(xdg_config)
            env["XDG_RUNTIME_DIR"] = str(base / "no-bus")
            res3 = subprocess.run(
                [
                    "bash",
                    str(weird_repo / "scripts" / "install.sh"),
                    "--profile",
                    str(good_profile),
                    "--no-sync",
                    "--install-systemd",
                ],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(res3.returncode, 0, res3.stderr)
            unit_text = (
                xdg_config / "systemd" / "user" / "firefox-meridian-sync.service"
            ).read_text(encoding="utf-8")
            expected_script = f"{weird_repo}/scripts/sync-meridian.py"
            self.assertIn(
                f'ExecStart=/usr/bin/python3 "{expected_script}" --all-profiles',
                unit_text,
            )


if __name__ == "__main__":
    unittest.main()
