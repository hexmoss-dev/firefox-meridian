"""Tests for scripts/sync-meridian.py token defaults, float guards, and bounded reads."""

from __future__ import annotations

import importlib.util
import os
import queue
import sys
import tempfile
import threading
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "sync-meridian.py"
TOKENS_CSS_PATH = REPO_ROOT / "theme" / "tokens.css"


def _load_sync_module():
    spec = importlib.util.spec_from_file_location("sync_meridian", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


sync = _load_sync_module()


def _run_without_blocking(fifo_path: Path, func):
    results: queue.Queue[tuple[str, object]] = queue.Queue()

    def worker() -> None:
        try:
            results.put(("ok", func()))
        except BaseException as exc:  # noqa: BLE001
            results.put(("err", exc))

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    try:
        kind, payload = results.get(timeout=0.5)
    except queue.Empty as err:
        try:
            fd = os.open(fifo_path, os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
        except OSError:
            pass
        thread.join(timeout=0.5)
        raise AssertionError(f"reading FIFO {fifo_path} blocked") from err
    thread.join(timeout=0.5)
    if kind == "err":
        assert isinstance(payload, BaseException)
        raise payload
    return payload


class SyncMeridianTests(unittest.TestCase):
    def test_default_surface_tint_matches_tokens_css(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tokens = sync.read_meridian_tokens(Path(tmp), pin_accent=False)
            css = sync.render_config_css(tokens)
        self.assertEqual(tokens.surface_tint_percent, "3.5%")
        self.assertIn("--mrdn-surface-tint: 3.5%;", css)
        tokens_css = TOKENS_CSS_PATH.read_text(encoding="utf-8")
        self.assertIn("--mrdn-surface-tint: 3.5%;", tokens_css)

    def test_window_borders_default_enabled_and_respects_toml_toggle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp)
            default_tokens = sync.read_meridian_tokens(config_dir, pin_accent=False)
            default_css = sync.render_config_css(default_tokens)
            self.assertTrue(default_tokens.window_borders)
            self.assertIn("--mrdn-floating-border: var(--mrdn-surface-rim-outer);", default_css)
            self.assertIn("--mrdn-floating-inner-rim: var(--mrdn-surface-rim-inner);", default_css)
            tokens_css = TOKENS_CSS_PATH.read_text(encoding="utf-8")
            self.assertIn("--mrdn-floating-border: var(--mrdn-surface-rim-outer);", tokens_css)
            self.assertIn("--mrdn-floating-inner-rim: var(--mrdn-surface-rim-inner);", tokens_css)

            (config_dir / "window-borders.toml").write_text("enabled = false\n", encoding="utf-8")
            disabled_tokens = sync.read_meridian_tokens(config_dir, pin_accent=False)
            disabled_css = sync.render_config_css(disabled_tokens)
            self.assertFalse(disabled_tokens.window_borders)
            self.assertIn("--mrdn-floating-border: var(--mrdn-rim);", disabled_css)
            self.assertIn("--mrdn-floating-inner-rim: 0 0 0 0 transparent;", disabled_css)

            (config_dir / "window-borders.toml").write_text('enabled = "yes"\n', encoding="utf-8")
            invalid_tokens = sync.read_meridian_tokens(config_dir, pin_accent=False)
            self.assertTrue(invalid_tokens.window_borders)

            (config_dir / "window-borders.toml").write_text("enabled = [\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                sync.read_meridian_tokens(config_dir, pin_accent=False)

    def test_shadows_sync_updates_composable_shadow_layers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp)
            off_css = sync.render_config_css(sync.read_meridian_tokens(config_dir, pin_accent=False))
            self.assertIn("--mrdn-shadow-bar-layer: 0 0 0 0 transparent;", off_css)
            self.assertIn("--mrdn-shadow-card-layer: 0 0 0 0 transparent;", off_css)
            self.assertIn("--mrdn-shadow-dialog-layer: 0 0 0 0 transparent;", off_css)

            (config_dir / "surfaces.toml").write_text("shadows = true\n", encoding="utf-8")
            on_css = sync.render_config_css(sync.read_meridian_tokens(config_dir, pin_accent=False))
            self.assertIn("--mrdn-shadow-bar-layer: var(--mrdn-shadow-bar);", on_css)
            self.assertIn("--mrdn-shadow-card-layer: var(--mrdn-shadow-card);", on_css)
            self.assertIn("--mrdn-shadow-dialog-layer: var(--mrdn-shadow-dialog);", on_css)

    def test_non_finite_surface_tint_falls_back_safely(self) -> None:
        self.assertEqual(sync.format_surface_tint(True, float("nan")), "2%")
        self.assertEqual(sync.format_surface_tint(True, float("inf")), "2%")
        self.assertEqual(sync.format_surface_tint(True, float("-inf")), "2%")

        for raw in ("nan", "inf", "-inf"):
            with tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "surfaces.toml").write_text(
                    f"tint = true\ntint-strength = {raw}\n",
                    encoding="utf-8",
                )
                tokens = sync.read_meridian_tokens(Path(tmp), pin_accent=False)
            self.assertEqual(tokens.surface_tint_percent, "3.5%", f"failed for {raw}")

    def test_load_toml_group_rejects_oversized_and_fifo_without_blocking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp)
            huge_path = config_dir / "surfaces.toml"
            huge_path.write_text("# " + ("a" * (256 * 1024)), encoding="utf-8")
            with self.assertRaises(ValueError):
                sync.load_toml_group(config_dir, "surfaces")

            fifo_path = config_dir / "appearance.toml"
            os.mkfifo(fifo_path)
            with self.assertRaises(ValueError):
                _run_without_blocking(
                    fifo_path,
                    lambda: sync.load_toml_group(config_dir, "appearance"),
                )

    def test_profiles_in_root_skips_oversized_and_fifo_without_blocking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile_dir = root / "default-release"
            profile_dir.mkdir()
            ini_path = root / "profiles.ini"
            padding = "# " + ("x" * (256 * 1024))
            ini_path.write_text(
                f"[Profile0]\nName=default\nIsRelative=1\nPath=default-release\n{padding}\n",
                encoding="utf-8",
            )
            self.assertEqual(sync._profiles_in_root(root), [])

            ini_path.unlink()
            os.mkfifo(ini_path)
            profiles = _run_without_blocking(ini_path, lambda: sync._profiles_in_root(root))
            self.assertEqual(profiles, [])


if __name__ == "__main__":
    unittest.main()
