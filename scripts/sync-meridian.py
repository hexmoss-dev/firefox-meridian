#!/usr/bin/env python3
"""Sync Meridian TOML appearance, surface, and font settings into Firefox CSS tokens."""

from __future__ import annotations

import argparse
import configparser
import errno
import math
import os
import re
import secrets
import stat
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

# Caps Meridian TOML and Firefox profiles.ini reads so tampered or non-regular files
# cannot block or exhaust memory during background sync.
MAX_CONFIG_BYTES = 256 * 1024

CORNER_SCALES: dict[str, str] = {
    "none": "0",
    "small": "0.5",
    "default": "1",
    "large": "1.5",
    "largest": "2",
}

DENSITY_METRICS: dict[str, tuple[str, str, str, str]] = {
    "compact": ("6px", "8px", "28px", "28px"),
    "default": ("7px", "9px", "32px", "32px"),
    "comfortable": ("8px", "10px", "36px", "36px"),
}

ACCENT_PRESETS: dict[str, str] = {
    "teal": "#0f8b8d",
    "blue": "#2f6fed",
    "violet": "#7856d8",
    "pink": "#d6406b",
    "orange": "#e0552b",
    "amber": "#c27c0e",
    "green": "#4a8f3c",
    "slate": "#5f6b7a",
}

GENERIC_FONT_FAMILIES: dict[str, str] = {
    "sans": "sans-serif",
    "sans-serif": "sans-serif",
    "serif": "serif",
    "monospace": "monospace",
    "system-ui": "system-ui",
    "ui-sans-serif": "ui-sans-serif",
    "ui-monospace": "ui-monospace",
}

PANGO_STYLE_TOKENS = frozenset({
    "thin",
    "ultra-light",
    "ultralight",
    "extra-light",
    "extralight",
    "light",
    "semi-light",
    "semilight",
    "book",
    "regular",
    "normal",
    "medium",
    "semi-bold",
    "semibold",
    "demi-bold",
    "demibold",
    "bold",
    "ultra-bold",
    "ultrabold",
    "extra-bold",
    "extrabold",
    "heavy",
    "black",
    "italic",
    "oblique",
    "condensed",
    "expanded",
})

MOZ_DOCUMENT_SCOPE = (
    'url-prefix("chrome://"), url-prefix("resource://"), '
    'regexp("about:(?!(?:blank|srcdoc)(?:$|[?#])).*")'
)

SHADOWS_ENABLED_LINES = (
    "    --mrdn-shadow-bar: 0 2px 8px rgb(0 0 0 / 0.11);",
    "    --mrdn-shadow-card: 0 4px 16px rgb(0 0 0 / 0.2);",
    "    --mrdn-shadow-dialog: 0 16px 48px rgb(0 0 0 / 0.3);",
    "    --mrdn-shadow-list: light-dark(0 2px 8px rgb(0 0 0 / 0.12), 0 2px 8px rgb(0 0 0 / 0.2));",
    "    --mrdn-shadow-bar-layer: var(--mrdn-shadow-bar);",
    "    --mrdn-shadow-card-layer: var(--mrdn-shadow-card);",
    "    --mrdn-shadow-dialog-layer: var(--mrdn-shadow-dialog);",
)

SHADOWS_DISABLED_LINES = (
    "    --mrdn-shadow-bar: none;",
    "    --mrdn-shadow-card: none;",
    "    --mrdn-shadow-dialog: none;",
    "    --mrdn-shadow-list: none;",
    "    --mrdn-shadow-bar-layer: 0 0 0 0 transparent;",
    "    --mrdn-shadow-card-layer: 0 0 0 0 transparent;",
    "    --mrdn-shadow-dialog-layer: 0 0 0 0 transparent;",
)

BORDERS_ENABLED_LINES = (
    "    --mrdn-floating-border: var(--mrdn-surface-rim-outer);",
    "    --mrdn-floating-inner-rim: var(--mrdn-surface-rim-inner);",
)

BORDERS_DISABLED_LINES = (
    "    --mrdn-floating-border: var(--mrdn-rim);",
    "    --mrdn-floating-inner-rim: 0 0 0 0 transparent;",
)

COLORED_WINBTN_LINES = (
    "    --mrdn-winbtn-close-fill: #ff5f57;",
    "    --mrdn-winbtn-close-fill-hover: #ff5f57;",
    "    --mrdn-winbtn-close-fill-active: #e0443e;",
    "    --mrdn-winbtn-close-rim: rgb(184 37 30 / 0.45);",
    "    --mrdn-winbtn-close-rim-hover: rgb(184 37 30 / 0.45);",
    "    --mrdn-winbtn-close-fg: rgb(77 0 0 / 0.52);",
    "    --mrdn-winbtn-close-fg-hover: rgb(77 0 0 / 0.9);",
    "    --mrdn-winbtn-min-fill: #febc2e;",
    "    --mrdn-winbtn-min-fill-hover: #febc2e;",
    "    --mrdn-winbtn-min-fill-active: #e09f18;",
    "    --mrdn-winbtn-min-rim: rgb(184 123 6 / 0.45);",
    "    --mrdn-winbtn-min-rim-hover: rgb(184 123 6 / 0.45);",
    "    --mrdn-winbtn-min-fg: rgb(90 45 0 / 0.52);",
    "    --mrdn-winbtn-min-fg-hover: rgb(90 45 0 / 0.9);",
    "    --mrdn-winbtn-max-fill: #28c840;",
    "    --mrdn-winbtn-max-fill-hover: #28c840;",
    "    --mrdn-winbtn-max-fill-active: #1da933;",
    "    --mrdn-winbtn-max-rim: rgb(18 134 36 / 0.45);",
    "    --mrdn-winbtn-max-rim-hover: rgb(18 134 36 / 0.45);",
    "    --mrdn-winbtn-max-fg: rgb(0 61 10 / 0.52);",
    "    --mrdn-winbtn-max-fg-hover: rgb(0 61 10 / 0.9);",
)


@dataclass(frozen=True)
class MeridianTokens:
    accent: str | None
    corner_scale: str
    simple_corners: bool
    density: str
    colored_window_buttons: bool
    surface_tint_percent: str
    shadows: bool
    window_borders: bool
    font_ui: str
    font_mono: str


def default_meridian_config_dir() -> Path:
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    base_dir = Path(xdg_config) if xdg_config else Path.home() / ".config"
    return base_dir / "meridian"


def _read_regular_bytes(file_path: Path, max_bytes: int = MAX_CONFIG_BYTES) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(file_path, flags)
    try:
        file_stat = os.fstat(fd)
        if not stat.S_ISREG(file_stat.st_mode):
            raise ValueError(f"{file_path} is not a regular file")
        if file_stat.st_size > max_bytes:
            raise ValueError(f"{file_path} exceeds {max_bytes} bytes")
    except BaseException:
        os.close(fd)
        raise
    with os.fdopen(fd, "rb") as handle:
        raw = handle.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"{file_path} exceeds {max_bytes} bytes")
    return raw


def load_toml_group(config_dir: Path, group_name: str) -> dict[str, object]:
    file_path = config_dir / f"{group_name}.toml"
    try:
        raw = _read_regular_bytes(file_path)
    except FileNotFoundError:
        return {}
    except OSError as err:
        raise ValueError(f"failed to read {file_path}: {err}") from err
    try:
        parsed = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as err:
        raise ValueError(f"failed to parse {file_path}: {err}") from err
    return parsed


def format_surface_tint(enabled: bool, strength: float) -> str:
    if not enabled:
        return "0%"
    finite = strength if math.isfinite(strength) else 0.0
    clamped = max(0.0, min(1.0, finite))
    percent = (0.02 + 0.06 * clamped) * 100.0
    rounded = round(percent, 2)
    return f"{rounded:g}%"


def strip_pango_suffix(font_description: str) -> str:
    tokens = font_description.strip().split()
    while tokens and re.fullmatch(r"\d+(?:\.\d+)?(?:px|pt)?", tokens[-1], re.IGNORECASE):
        tokens.pop()
    while tokens and tokens[-1].lower() in PANGO_STYLE_TOKENS:
        tokens.pop()
    return " ".join(tokens)


def format_css_font_stack(pango_font: str, fallbacks: tuple[str, ...]) -> str:
    cleaned = strip_pango_suffix(pango_font)
    families: list[str] = []
    seen: set[str] = set()
    for raw_part in cleaned.split(","):
        family = raw_part.strip().strip("\"'")
        if not family:
            continue
        generic = GENERIC_FONT_FAMILIES.get(family.lower())
        formatted = generic if generic is not None else _quote_css_family(family)
        key = formatted.lower()
        if key not in seen:
            seen.add(key)
            families.append(formatted)
    for fallback in fallbacks:
        if fallback.lower() not in seen:
            seen.add(fallback.lower())
            families.append(fallback)
    return ", ".join(families)


def _quote_css_family(family: str) -> str:
    cleaned = "".join(ch for ch in family if ord(ch) >= 0x20 and ord(ch) != 0x7F)
    escaped = cleaned.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _read_bool(table: dict[str, object], key: str, default: bool, origin: str) -> bool:
    if key not in table:
        return default
    raw_value = table[key]
    if isinstance(raw_value, bool):
        return raw_value
    print(f"warning: {origin}: ignoring non-boolean {key}={raw_value!r}", file=sys.stderr)
    return default


def _read_float(table: dict[str, object], key: str, default: float, origin: str) -> float:
    if key not in table:
        return default
    raw_value = table[key]
    if isinstance(raw_value, (int, float)) and not isinstance(raw_value, bool):
        value = float(raw_value)
        if math.isfinite(value):
            return value
        print(f"warning: {origin}: ignoring non-finite {key}={raw_value!r}", file=sys.stderr)
        return default
    print(f"warning: {origin}: ignoring non-numeric {key}={raw_value!r}", file=sys.stderr)
    return default


def _read_choice(
    table: dict[str, object],
    key: str,
    allowed: dict[str, object],
    default: str,
    origin: str,
) -> str:
    raw_value = table.get(key, default)
    if isinstance(raw_value, str) and raw_value in allowed:
        return raw_value
    print(f"warning: {origin}: unknown {key}={raw_value!r}, using {default}", file=sys.stderr)
    return default


def read_meridian_tokens(config_dir: Path, pin_accent: bool) -> MeridianTokens:
    appearance = load_toml_group(config_dir, "appearance")
    surfaces = load_toml_group(config_dir, "surfaces")
    window_borders_group = load_toml_group(config_dir, "window-borders")
    fonts = load_toml_group(config_dir, "fonts")

    corner_name = _read_choice(appearance, "corners", CORNER_SCALES, "large", "appearance.toml")
    corner_scale = CORNER_SCALES[corner_name]
    simple_corners = _read_bool(appearance, "simple-corners", False, "appearance.toml")
    density = _read_choice(appearance, "density", DENSITY_METRICS, "default", "appearance.toml")
    colored_window_buttons = _read_bool(appearance, "colored-window-buttons", False, "appearance.toml")
    accent = _resolve_pinned_accent(appearance) if pin_accent else None

    tint_enabled = _read_bool(surfaces, "tint", True, "surfaces.toml")
    tint_strength = _read_float(surfaces, "tint-strength", 0.25, "surfaces.toml")
    surface_tint_percent = format_surface_tint(tint_enabled, tint_strength)
    shadows = _read_bool(surfaces, "shadows", False, "surfaces.toml")
    window_borders = _read_bool(window_borders_group, "enabled", True, "window-borders.toml")

    raw_ui_font = fonts.get("interface", "Manrope, Roboto 11")
    ui_font_desc = raw_ui_font if isinstance(raw_ui_font, str) and raw_ui_font.strip() else "Manrope, Roboto 11"
    raw_mono_font = fonts.get("monospace", "Monospace 11")
    mono_font_desc = raw_mono_font if isinstance(raw_mono_font, str) and raw_mono_font.strip() else "Monospace 11"

    return MeridianTokens(
        accent=accent,
        corner_scale=corner_scale,
        simple_corners=simple_corners,
        density=density,
        colored_window_buttons=colored_window_buttons,
        surface_tint_percent=surface_tint_percent,
        shadows=shadows,
        window_borders=window_borders,
        font_ui=format_css_font_stack(ui_font_desc, ("system-ui", "sans-serif")),
        font_mono=format_css_font_stack(mono_font_desc, ("monospace",)),
    )


def _resolve_pinned_accent(appearance: dict[str, object]) -> str | None:
    if _read_bool(appearance, "accent-from-wallpaper", False, "appearance.toml"):
        return None
    raw_accent = appearance.get("accent", "teal")
    if isinstance(raw_accent, str) and raw_accent in ACCENT_PRESETS:
        return ACCENT_PRESETS[raw_accent]
    print(f"warning: appearance.toml: unknown accent={raw_accent!r}, keeping portal AccentColor", file=sys.stderr)
    return None


def render_config_css(tokens: MeridianTokens) -> str:
    control_cap = "9999px" if tokens.simple_corners else "12px"
    sm_base, md_base, menu_height, tree_height = DENSITY_METRICS[tokens.density]
    shadow_lines = SHADOWS_ENABLED_LINES if tokens.shadows else SHADOWS_DISABLED_LINES
    border_lines = BORDERS_ENABLED_LINES if tokens.window_borders else BORDERS_DISABLED_LINES
    declarations = [
        f"    --mrdn-surface-tint: {tokens.surface_tint_percent};",
        f"    --mrdn-corner-scale: {tokens.corner_scale};",
        f"    --mrdn-radius-control-cap: {control_cap};",
        f"    --mrdn-radius-sm-base: {sm_base};",
        f"    --mrdn-radius-md-base: {md_base};",
        f"    --mrdn-menu-item-height: {menu_height};",
        f"    --mrdn-tree-row-height: {tree_height};",
        f"    --mrdn-font-ui: {tokens.font_ui};",
        f"    --mrdn-font-mono: {tokens.font_mono};",
        *shadow_lines,
        *border_lines,
    ]
    if tokens.colored_window_buttons:
        declarations.extend(COLORED_WINBTN_LINES)
    if tokens.accent is not None:
        declarations.insert(0, f"    --mrdn-accent: {tokens.accent};")

    body = "\n".join(declarations)
    return (
        "/* Generated by scripts/sync-meridian.py from Meridian settings. */\n\n"
        f"@-moz-document {MOZ_DOCUMENT_SCOPE} {{\n"
        "  :root,\n"
        "  :root.nova-tokens,\n"
        "  :host(.anonymous-content-host) {\n"
        f"{body}\n"
        "  }\n"
        "}\n"
    )


def _sandbox_base_for(path: Path) -> tuple[Path, tuple[str, ...]] | None:
    parts = path.parts
    for idx, part in enumerate(parts):
        if part == ".var" and idx + 2 < len(parts) and parts[idx + 1] == "app":
            return Path(*parts[: idx + 3]), parts[idx + 3 :]
        if part == "snap" and idx + 2 < len(parts) and parts[idx + 2] == "common":
            return Path(*parts[: idx + 3]), parts[idx + 3 :]
    return None


def _is_sandboxed_root(root: Path) -> bool:
    return _sandbox_base_for(root) is not None


def _open_dir_nofollow(
    base_dir: Path,
    rel_parts: tuple[str, ...],
    *,
    allow_symlink_index: int | None = None,
    create_missing: bool = False,
) -> int | None:
    try:
        cur_fd = os.open(base_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        for idx, part in enumerate(rel_parts):
            if not part or part in (".", "..") or "/" in part:
                os.close(cur_fd)
                return None
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
            if idx != allow_symlink_index:
                flags |= os.O_NOFOLLOW
            try:
                next_fd = os.open(part, flags, dir_fd=cur_fd)
            except FileNotFoundError:
                if not create_missing:
                    os.close(cur_fd)
                    return None
                os.mkdir(part, dir_fd=cur_fd)
                next_fd = os.open(part, flags | os.O_NOFOLLOW, dir_fd=cur_fd)
            except OSError:
                os.close(cur_fd)
                return None
            os.close(cur_fd)
            cur_fd = next_fd
        return cur_fd
    except BaseException:
        os.close(cur_fd)
        raise


def _open_firefox_root_fd(root: Path) -> int | None:
    sandbox = _sandbox_base_for(root)
    if sandbox is not None:
        base, rel = sandbox
        return _open_dir_nofollow(base, rel)
    try:
        return os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError:
        return None


def _open_target_parent_fd(target: Path, *, create_missing: bool) -> int:
    parent = target.parent
    sandbox = _sandbox_base_for(parent)
    if sandbox is not None:
        base, rel = sandbox
        fd = _open_dir_nofollow(base, rel, create_missing=create_missing)
        if fd is None:
            raise OSError(errno.ELOOP, "refusing symlinked or missing sandbox path", str(parent))
        return fd

    if len(parent.parts) >= 4 and parent.parts[-3:] == ("chrome", "firefox-meridian", "theme"):
        profile_dir = parent.parents[2]
        if profile_dir.is_symlink():
            raise OSError(errno.ELOOP, "refusing symlinked profile directory", str(profile_dir))
        fd = _open_dir_nofollow(
            profile_dir,
            ("chrome", "firefox-meridian", "theme"),
            allow_symlink_index=1,
            create_missing=create_missing,
        )
        if fd is None:
            raise OSError(errno.ELOOP, "refusing symlinked or missing theme path", str(parent))
        return fd

    if create_missing:
        parent.mkdir(parents=True, exist_ok=True)
    return os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)


def _is_symlink_in_dir(dir_fd: int, name: str) -> bool:
    try:
        st = os.lstat(name, dir_fd=dir_fd)
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(st.st_mode)


def write_atomic(target: Path, content: str) -> None:
    if not target.name or target.name in (".", "..") or "/" in target.name:
        raise OSError(errno.EINVAL, "invalid target filename", str(target))
    parent_fd = _open_target_parent_fd(target, create_missing=True)
    tmp_name: str | None = None
    try:
        if _is_symlink_in_dir(parent_fd, target.name):
            raise OSError(errno.ELOOP, "refusing to overwrite symlink", str(target))
        for _ in range(32):
            candidate = f".meridian-config-{secrets.token_hex(8)}.css"
            try:
                fd = os.open(
                    candidate,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                    0o600,
                    dir_fd=parent_fd,
                )
                tmp_name = candidate
                break
            except FileExistsError:
                continue
        else:
            raise OSError(errno.EEXIST, "failed to allocate unique temp file", str(target))

        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if _is_symlink_in_dir(parent_fd, target.name):
            raise OSError(errno.ELOOP, "refusing to overwrite symlink", str(target))
        os.replace(tmp_name, target.name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        tmp_name = None
    except OSError:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name, dir_fd=parent_fd)
            except OSError:
                pass
        raise
    finally:
        os.close(parent_fd)


def discover_firefox_roots() -> list[Path]:
    home = Path.home()
    xdg_config = Path(os.environ["XDG_CONFIG_HOME"]) if os.environ.get("XDG_CONFIG_HOME") else home / ".config"
    candidates = [
        xdg_config / "mozilla" / "firefox",
        home / ".mozilla" / "firefox",
        home / ".var" / "app" / "org.mozilla.firefox" / ".config" / "mozilla" / "firefox",
        home / ".var" / "app" / "org.mozilla.firefox" / ".mozilla" / "firefox",
        home / "snap" / "firefox" / "common" / ".config" / "mozilla" / "firefox",
        home / "snap" / "firefox" / "common" / ".mozilla" / "firefox",
    ]
    roots: list[Path] = []
    seen: set[tuple[int, int]] = set()
    for candidate in candidates:
        fd = _open_firefox_root_fd(candidate)
        if fd is None:
            continue
        try:
            st = os.fstat(fd)
        finally:
            os.close(fd)
        key = (st.st_dev, st.st_ino)
        if key not in seen:
            seen.add(key)
            roots.append(candidate)
    return roots


def discover_profiles() -> list[Path]:
    profiles: list[Path] = []
    seen: set[tuple[int, int]] = set()
    for root in discover_firefox_roots():
        for profile_dir in _profiles_in_root(root):
            try:
                st = os.lstat(profile_dir)
            except OSError:
                continue
            if not stat.S_ISDIR(st.st_mode):
                continue
            key = (st.st_dev, st.st_ino)
            if key not in seen:
                seen.add(key)
                profiles.append(profile_dir)
    return profiles


def discover_installed_targets() -> list[Path]:
    targets: list[Path] = []
    seen_targets: set[tuple[int, int, str]] = set()
    for root in discover_firefox_roots():
        for profile_dir in _profiles_in_root(root):
            config_css = profile_dir / "chrome" / "firefox-meridian" / "theme" / "meridian-config.css"
            try:
                theme_fd = _open_target_parent_fd(config_css, create_missing=False)
            except OSError:
                continue
            try:
                if _is_symlink_in_dir(theme_fd, config_css.name):
                    continue
                st = os.fstat(theme_fd)
            finally:
                os.close(theme_fd)
            key = (st.st_dev, st.st_ino, config_css.name)
            if key not in seen_targets:
                seen_targets.add(key)
                targets.append(config_css)
    return targets


def _read_bounded_ini(root_fd: int) -> str | None:
    try:
        ini_fd = os.open(
            "profiles.ini",
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
            dir_fd=root_fd,
        )
    except OSError:
        return None
    try:
        st = os.fstat(ini_fd)
        if not stat.S_ISREG(st.st_mode):
            return None
        with os.fdopen(ini_fd, "rb") as handle:
            ini_fd = -1
            raw = handle.read(MAX_CONFIG_BYTES + 1)
    except OSError:
        if ini_fd >= 0:
            os.close(ini_fd)
        return None
    if len(raw) > MAX_CONFIG_BYTES:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _open_rel_dir_from_fd(root_fd: int, rel_parts: tuple[str, ...]) -> int | None:
    if not rel_parts:
        return None
    cur_fd = os.dup(root_fd)
    try:
        for part in rel_parts:
            if not part or part in (".", "..") or "/" in part:
                os.close(cur_fd)
                return None
            try:
                next_fd = os.open(
                    part,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                    dir_fd=cur_fd,
                )
            except OSError:
                os.close(cur_fd)
                return None
            os.close(cur_fd)
            cur_fd = next_fd
        return cur_fd
    except BaseException:
        os.close(cur_fd)
        raise


def _profiles_in_root(root: Path) -> list[Path]:
    root_fd = _open_firefox_root_fd(root)
    if root_fd is None:
        return []
    try:
        ini_text = _read_bounded_ini(root_fd)
        if ini_text is None:
            return []
        parser = configparser.RawConfigParser()
        try:
            parser.read_string(ini_text)
        except configparser.Error:
            return []
        profiles: list[Path] = []
        for section in parser.sections():
            if not section.startswith("Profile") or not parser.has_option(section, "Path"):
                continue
            raw_path = parser.get(section, "Path")
            is_relative = parser.get(section, "IsRelative", fallback="1") == "1"
            if not is_relative or not raw_path:
                continue
            rel = Path(raw_path)
            if rel.is_absolute():
                continue
            prof_fd = _open_rel_dir_from_fd(root_fd, rel.parts)
            if prof_fd is None:
                continue
            os.close(prof_fd)
            profiles.append(root / rel)
        return profiles
    finally:
        os.close(root_fd)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate theme/meridian-config.css from Meridian TOML settings."
    )
    parser.add_argument(
        "--config-dir",
        type=Path,
        default=default_meridian_config_dir(),
        help="Meridian config directory (default: $XDG_CONFIG_HOME/meridian or ~/.config/meridian).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Write generated CSS to a specific file path.",
    )
    parser.add_argument(
        "--profile",
        type=Path,
        action="append",
        default=[],
        help="Update meridian-config.css inside the given Firefox profile directory.",
    )
    parser.add_argument(
        "--all-profiles",
        action="store_true",
        help="Update meridian-config.css in all installed Firefox profiles.",
    )
    parser.add_argument(
        "--pin-accent",
        action="store_true",
        help="Pin the named accent from appearance.toml instead of tracking live portal AccentColor.",
    )
    parser.add_argument(
        "--stdout",
        action="store_true",
        help="Print generated CSS to stdout instead of writing files.",
    )
    parser.add_argument(
        "--list-profiles",
        action="store_true",
        help="List discovered Firefox profile directories, one per line.",
    )
    return parser.parse_args(argv)


def resolve_outputs(args: argparse.Namespace) -> list[Path]:
    targets: list[Path] = []
    if args.output is not None:
        targets.append(args.output)
    for profile_dir in args.profile:
        targets.append(profile_dir / "chrome" / "firefox-meridian" / "theme" / "meridian-config.css")
    if args.all_profiles:
        targets.extend(discover_installed_targets())
    if not targets and not args.stdout:
        repo_root = Path(__file__).resolve().parent.parent
        targets.append(repo_root / "theme" / "meridian-config.css")

    deduped: list[Path] = []
    seen: set[tuple[int, int, str] | Path] = set()
    for target in targets:
        try:
            parent_fd = _open_target_parent_fd(target, create_missing=False)
        except OSError:
            key: tuple[int, int, str] | Path = target
        else:
            try:
                st = os.fstat(parent_fd)
            finally:
                os.close(parent_fd)
            key = (st.st_dev, st.st_ino, target.name)
        if key not in seen:
            seen.add(key)
            deduped.append(target)
    return deduped


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    if args.list_profiles:
        for profile_dir in discover_profiles():
            print(profile_dir)
        return 0

    try:
        tokens = read_meridian_tokens(args.config_dir, pin_accent=args.pin_accent)
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1

    css = render_config_css(tokens)
    if args.stdout:
        sys.stdout.write(css)
        return 0

    targets = resolve_outputs(args)
    if not targets:
        print("No installed Firefox profiles found for firefox-meridian.", file=sys.stderr)
        return 0

    for target in targets:
        try:
            write_atomic(target, css)
        except OSError as err:
            print(f"error: failed to write {target}: {err}", file=sys.stderr)
            return 1
        print(f"Synced Meridian settings -> {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
