#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
THEME_NAME="firefox-meridian"

IMPORT_CHROME='@import "firefox-meridian/userChrome.css"; /* firefox-meridian */'
IMPORT_CONTENT='@import "firefox-meridian/userContent.css"; /* firefox-meridian */'
USERJS_BEGIN="// BEGIN firefox-meridian"
USERJS_END="// END firefox-meridian"

MODE="install"
LINK_MODE=0
SKIP_USERJS=0
SKIP_SYNC=0
PIN_ACCENT=0
INSTALL_SYSTEMD=0
CONFIG_DIR=""
EXPLICIT_PROFILES=()

usage() {
  cat <<'EOF'
Usage: ./scripts/install.sh [options]

Options:
  --profile <dir>     Target a specific Firefox profile directory (repeatable)
  --link              Symlink the theme directory for live editing
  --no-userjs         Skip updating user.js
  --no-sync           Skip syncing Meridian TOML settings
  --pin-accent        Pin named accent from appearance.toml instead of portal AccentColor
  --config-dir <dir>  Override Meridian config directory for sync
  --sync-only         Only regenerate meridian-config.css in installed profiles
  --install-systemd   Install and enable systemd user path unit to sync on Meridian config changes
  --uninstall         Remove theme files, CSS imports, and managed user.js block
  -h, --help          Show this help message
EOF
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --profile)
        [[ $# -ge 2 ]] || { echo "error: --profile requires a directory argument" >&2; exit 1; }
        EXPLICIT_PROFILES+=("$2")
        shift 2
        ;;
      --config-dir)
        [[ $# -ge 2 ]] || { echo "error: --config-dir requires a directory argument" >&2; exit 1; }
        CONFIG_DIR="$2"
        shift 2
        ;;
      --link) LINK_MODE=1; shift ;;
      --no-userjs) SKIP_USERJS=1; shift ;;
      --no-sync) SKIP_SYNC=1; shift ;;
      --pin-accent) PIN_ACCENT=1; shift ;;
      --sync-only) MODE="sync"; shift ;;
      --install-systemd) INSTALL_SYSTEMD=1; shift ;;
      --uninstall) MODE="uninstall"; shift ;;
      -h|--help) usage; exit 0 ;;
      *) echo "error: unknown option: $1" >&2; usage >&2; exit 1 ;;
    esac
  done
}

discover_profiles() {
  python3 "${REPO_DIR}/scripts/sync-meridian.py" --list-profiles
}

assert_safe_profile_dir() {
  local profile_dir="$1"
  local link_mode="$2"
  python3 - "$profile_dir" "$link_mode" "$THEME_NAME" <<'PY'
import os
import stat
import sys
from pathlib import Path

profile = Path(sys.argv[1])
link_mode = sys.argv[2] == "1"
theme_name = sys.argv[3]

parts = profile.parts
sandbox_base = None
sandbox_rel = ()
for idx, part in enumerate(parts):
    if part == ".var" and idx + 2 < len(parts) and parts[idx + 1] == "app":
        sandbox_base = Path(*parts[: idx + 3])
        sandbox_rel = parts[idx + 3 :]
        break
    if part == "snap" and idx + 2 < len(parts) and parts[idx + 2] == "common":
        sandbox_base = Path(*parts[: idx + 3])
        sandbox_rel = parts[idx + 3 :]
        break

if sandbox_base is not None:
    if link_mode:
        sys.exit(f"error: refusing --link on sandboxed profile: {profile}")
    cur = os.open(sandbox_base, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for comp in sandbox_rel:
            if not comp or comp in (".", ".."):
                sys.exit(f"error: invalid profile path: {profile}")
            nxt = os.open(
                comp,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                dir_fd=cur,
            )
            os.close(cur)
            cur = nxt
    finally:
        os.close(cur)
else:
    if profile.is_symlink():
        sys.exit(f"error: refusing symlinked profile directory: {profile}")
    fd = os.open(profile, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    os.close(fd)

prof_fd = os.open(profile, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
try:
    for leaf in ("user.js",):
        try:
            st = os.lstat(leaf, dir_fd=prof_fd)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                sys.exit(f"error: refusing non-regular or symlinked file: {profile / leaf}")
        except FileNotFoundError:
            pass
    try:
        st = os.lstat("chrome", dir_fd=prof_fd)
    except FileNotFoundError:
        st = None
    if st is not None:
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            sys.exit(f"error: refusing symlinked or non-directory chrome path: {profile / 'chrome'}")
        chrome_fd = os.open(
            "chrome",
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
            dir_fd=prof_fd,
        )
        try:
            for css in ("userChrome.css", "userContent.css"):
                try:
                    cst = os.lstat(css, dir_fd=chrome_fd)
                    if stat.S_ISLNK(cst.st_mode) or not stat.S_ISREG(cst.st_mode):
                        sys.exit(f"error: refusing symlinked or non-regular file: {profile / 'chrome' / css}")
                except FileNotFoundError:
                    pass
            try:
                tst = os.lstat(theme_name, dir_fd=chrome_fd)
                if sandbox_base is not None and stat.S_ISLNK(tst.st_mode):
                    sys.exit(f"error: refusing symlinked theme directory in sandboxed profile: {profile / 'chrome' / theme_name}")
            except FileNotFoundError:
                pass
        finally:
            os.close(chrome_fd)
finally:
    os.close(prof_fd)
PY
}

upsert_css_import() {
  local target_file="$1"
  local import_line="$2"
  python3 - "$target_file" "$import_line" <<'PY'
import errno
import os
import secrets
import stat
import sys
from pathlib import Path

target = Path(sys.argv[1])
import_line = sys.argv[2]
marker = "/* firefox-meridian */"

parent_fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
tmp_name = None
try:
    lines = []
    try:
        in_fd = os.open(
            target.name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
            dir_fd=parent_fd,
        )
        try:
            st = os.fstat(in_fd)
            if not stat.S_ISREG(st.st_mode):
                raise OSError(errno.EINVAL, "not a regular file", str(target))
            with os.fdopen(in_fd, "r", encoding="utf-8") as handle:
                in_fd = -1
                lines = handle.read().splitlines()
        finally:
            if in_fd >= 0:
                os.close(in_fd)
    except FileNotFoundError:
        pass

    filtered = [line for line in lines if marker not in line and "firefox-meridian/" not in line]
    insert_at = 1 if filtered and filtered[0].lstrip().startswith("@charset") else 0
    filtered.insert(insert_at, import_line)

    tmp_name = f".{target.name}.{secrets.token_hex(8)}.tmp"
    out_fd = os.open(
        tmp_name,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
        0o600,
        dir_fd=parent_fd,
    )
    with os.fdopen(out_fd, "w", encoding="utf-8") as handle:
        handle.write("\n".join(filtered) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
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
PY
}

remove_css_import() {
  local target_file="$1"
  [[ -e "$target_file" || -L "$target_file" ]] || return 0
  python3 - "$target_file" <<'PY'
import errno
import os
import secrets
import stat
import sys
from pathlib import Path

target = Path(sys.argv[1])
marker = "/* firefox-meridian */"
parent_fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
tmp_name = None
try:
    try:
        in_fd = os.open(
            target.name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
            dir_fd=parent_fd,
        )
    except FileNotFoundError:
        sys.exit(0)
    try:
        st = os.fstat(in_fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(errno.EINVAL, "not a regular file", str(target))
        with os.fdopen(in_fd, "r", encoding="utf-8") as handle:
            in_fd = -1
            lines = handle.read().splitlines()
    finally:
        if in_fd >= 0:
            os.close(in_fd)

    remaining = [line for line in lines if marker not in line and "firefox-meridian/" not in line]
    if any(line.strip() for line in remaining):
        tmp_name = f".{target.name}.{secrets.token_hex(8)}.tmp"
        out_fd = os.open(
            tmp_name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600,
            dir_fd=parent_fd,
        )
        with os.fdopen(out_fd, "w", encoding="utf-8") as handle:
            handle.write("\n".join(remaining) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target.name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        tmp_name = None
    else:
        os.unlink(target.name, dir_fd=parent_fd)
except OSError:
    if tmp_name is not None:
        try:
            os.unlink(tmp_name, dir_fd=parent_fd)
        except OSError:
            pass
    raise
finally:
    os.close(parent_fd)
PY
}

upsert_userjs() {
  local userjs_file="$1"
  local source_userjs="${REPO_DIR}/configuration/user.js"
  python3 - "$userjs_file" "$source_userjs" "$USERJS_BEGIN" "$USERJS_END" <<'PY'
import errno
import os
import secrets
import stat
import sys
from pathlib import Path

target = Path(sys.argv[1])
source = Path(sys.argv[2])
begin, end = sys.argv[3], sys.argv[4]

managed_lines = [
    line for line in source.read_text(encoding="utf-8").splitlines()
    if line.strip() and not line.lstrip().startswith("//")
]
block = [begin, *managed_lines, end]

parent_fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
tmp_name = None
try:
    existing = []
    try:
        in_fd = os.open(
            target.name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
            dir_fd=parent_fd,
        )
        try:
            st = os.fstat(in_fd)
            if not stat.S_ISREG(st.st_mode):
                raise OSError(errno.EINVAL, "not a regular file", str(target))
            with os.fdopen(in_fd, "r", encoding="utf-8") as handle:
                in_fd = -1
                existing = handle.read().splitlines()
        finally:
            if in_fd >= 0:
                os.close(in_fd)
    except FileNotFoundError:
        pass

    cleaned = []
    inside = False
    for line in existing:
        stripped = line.strip()
        if stripped == begin:
            if inside:
                sys.exit(f"error: nested {begin} marker in {target}")
            inside = True
            continue
        if stripped == end:
            if not inside:
                sys.exit(f"error: stray {end} marker without {begin} in {target}")
            inside = False
            continue
        if not inside:
            cleaned.append(line)

    if inside:
        sys.exit(f"error: unclosed {begin} marker in {target}; refusing to overwrite user.js")

    if cleaned and cleaned[-1].strip():
        cleaned.append("")
    cleaned.extend(block)

    tmp_name = f".{target.name}.{secrets.token_hex(8)}.tmp"
    out_fd = os.open(
        tmp_name,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
        0o600,
        dir_fd=parent_fd,
    )
    with os.fdopen(out_fd, "w", encoding="utf-8") as handle:
        handle.write("\n".join(cleaned) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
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
PY
}

remove_userjs_block() {
  local userjs_file="$1"
  [[ -e "$userjs_file" || -L "$userjs_file" ]] || return 0
  python3 - "$userjs_file" "$USERJS_BEGIN" "$USERJS_END" <<'PY'
import errno
import os
import secrets
import stat
import sys
from pathlib import Path

target = Path(sys.argv[1])
begin, end = sys.argv[2], sys.argv[3]
parent_fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
tmp_name = None
try:
    try:
        in_fd = os.open(
            target.name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
            dir_fd=parent_fd,
        )
    except FileNotFoundError:
        sys.exit(0)
    try:
        st = os.fstat(in_fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(errno.EINVAL, "not a regular file", str(target))
        with os.fdopen(in_fd, "r", encoding="utf-8") as handle:
            in_fd = -1
            lines = handle.read().splitlines()
    finally:
        if in_fd >= 0:
            os.close(in_fd)

    cleaned = []
    inside = False
    for line in lines:
        stripped = line.strip()
        if stripped == begin:
            if inside:
                sys.exit(f"error: nested {begin} marker in {target}")
            inside = True
            continue
        if stripped == end:
            if not inside:
                sys.exit(f"error: stray {end} marker without {begin} in {target}")
            inside = False
            continue
        if not inside:
            cleaned.append(line)

    if inside:
        sys.exit(f"error: unclosed {begin} marker in {target}; refusing to overwrite user.js")

    while cleaned and not cleaned[-1].strip():
        cleaned.pop()

    if cleaned:
        tmp_name = f".{target.name}.{secrets.token_hex(8)}.tmp"
        out_fd = os.open(
            tmp_name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600,
            dir_fd=parent_fd,
        )
        with os.fdopen(out_fd, "w", encoding="utf-8") as handle:
            handle.write("\n".join(cleaned) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target.name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        tmp_name = None
    else:
        os.unlink(target.name, dir_fd=parent_fd)
except OSError:
    if tmp_name is not None:
        try:
            os.unlink(tmp_name, dir_fd=parent_fd)
        except OSError:
            pass
    raise
finally:
    os.close(parent_fd)
PY
}

run_sync() {
  local -a cmd=("python3" "${REPO_DIR}/scripts/sync-meridian.py")
  [[ -n "$CONFIG_DIR" ]] && cmd+=("--config-dir" "$CONFIG_DIR")
  [[ "$PIN_ACCENT" -eq 1 ]] && cmd+=("--pin-accent")
  cmd+=("$@")
  "${cmd[@]}"
}

install_profile() {
  local profile_dir="$1"
  local chrome_dir="${profile_dir}/chrome"
  local theme_dir="${chrome_dir}/${THEME_NAME}"

  assert_safe_profile_dir "$profile_dir" "$LINK_MODE"

  if [[ ! -e "$chrome_dir" ]]; then
    mkdir "$chrome_dir"
  fi
  if [[ -L "$theme_dir" ]]; then
    rm -f "$theme_dir"
  elif [[ -e "$theme_dir" ]]; then
    rm -rf "$theme_dir"
  fi

  if [[ "$LINK_MODE" -eq 1 ]]; then
    ln -s "$REPO_DIR" "$theme_dir"
  else
    mkdir "$theme_dir"
    cp -a "${REPO_DIR}/userChrome.css" "${REPO_DIR}/userContent.css" "${REPO_DIR}/theme" "${REPO_DIR}/icons" "$theme_dir/"
  fi

  upsert_css_import "${chrome_dir}/userChrome.css" "$IMPORT_CHROME"
  upsert_css_import "${chrome_dir}/userContent.css" "$IMPORT_CONTENT"

  if [[ "$SKIP_USERJS" -eq 0 ]]; then
    upsert_userjs "${profile_dir}/user.js"
  fi

  if [[ "$SKIP_SYNC" -eq 0 ]]; then
    run_sync --profile "$profile_dir"
  fi

  echo "Installed ${THEME_NAME} -> ${profile_dir}"
}

uninstall_profile() {
  local profile_dir="$1"
  local chrome_dir="${profile_dir}/chrome"
  local theme_dir="${chrome_dir}/${THEME_NAME}"

  assert_safe_profile_dir "$profile_dir" 0

  if [[ -L "$theme_dir" ]]; then
    rm -f "$theme_dir"
  elif [[ -e "$theme_dir" ]]; then
    rm -rf "$theme_dir"
  fi
  if [[ -d "$chrome_dir" && ! -L "$chrome_dir" ]]; then
    remove_css_import "${chrome_dir}/userChrome.css"
    remove_css_import "${chrome_dir}/userContent.css"
  fi
  remove_userjs_block "${profile_dir}/user.js"

  if [[ -d "$chrome_dir" && ! -L "$chrome_dir" && -z "$(ls -A "$chrome_dir")" ]]; then
    rmdir "$chrome_dir"
  fi

  echo "Removed ${THEME_NAME} from ${profile_dir}"
}

has_user_systemd() {
  command -v systemctl >/dev/null 2>&1 && [[ -S "${XDG_RUNTIME_DIR:-}/bus" ]]
}

install_systemd_units() {
  local unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
  mkdir -p "$unit_dir"

  python3 - "${REPO_DIR}/systemd/firefox-meridian-sync.service" \
    "${REPO_DIR}/systemd/firefox-meridian-sync.path" \
    "${unit_dir}/firefox-meridian-sync.service" \
    "${unit_dir}/firefox-meridian-sync.path" \
    "${REPO_DIR}/scripts/sync-meridian.py" \
    "$CONFIG_DIR" \
    "$PIN_ACCENT" <<'PY'
import os
import sys
import tempfile
from pathlib import Path

(
    service_tpl,
    path_tpl,
    service_out,
    path_out,
    script_path,
    config_dir,
    pin_accent,
) = (
    Path(sys.argv[1]),
    Path(sys.argv[2]),
    Path(sys.argv[3]),
    Path(sys.argv[4]),
    sys.argv[5],
    sys.argv[6],
    sys.argv[7] == "1",
)

def systemd_quote(value: str) -> str:
    if any(ch in value for ch in ("\n", "\r", "\0")):
        sys.exit(f"error: systemd argument contains control characters: {value!r}")
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'"{escaped}"'

def write_atomic_unit(dest: Path, text: str) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=dest.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, dest)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise

extra_args: list[str] = []
if config_dir:
    extra_args.extend(["--config-dir", systemd_quote(config_dir)])
if pin_accent:
    extra_args.append("--pin-accent")

exec_tail = " ".join([systemd_quote(script_path), *extra_args])
service_text = service_tpl.read_text(encoding="utf-8").replace("@SYNC_SCRIPT@", exec_tail)
write_atomic_unit(service_out, service_text)

path_text = path_tpl.read_text(encoding="utf-8")
if config_dir:
    if any(ch in config_dir for ch in ("\n", "\r", "\0")):
        sys.exit(f"error: config directory contains control characters: {config_dir!r}")
    escaped_dir = config_dir.replace("%", "%%")
    path_text = path_text.replace("%E/meridian", escaped_dir)
write_atomic_unit(path_out, path_text)
PY

  if has_user_systemd; then
    systemctl --user daemon-reload
    systemctl --user enable --now firefox-meridian-sync.path
    echo "Enabled systemd user path unit: firefox-meridian-sync.path"
  else
    echo "Installed systemd unit files in ${unit_dir} (no active user systemd bus)."
  fi
}

uninstall_systemd_units() {
  local unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
  local path_unit="${unit_dir}/firefox-meridian-sync.path"
  local service_unit="${unit_dir}/firefox-meridian-sync.service"

  [[ -f "$path_unit" || -f "$service_unit" ]] || return 0

  if has_user_systemd; then
    systemctl --user disable --now firefox-meridian-sync.path 2>/dev/null || true
  fi
  rm -f "$path_unit" "$service_unit"
  if has_user_systemd; then
    systemctl --user daemon-reload
  fi
  echo "Removed systemd user units from ${unit_dir}"
}

main() {
  parse_args "$@"

  local -a profiles=()
  if [[ ${#EXPLICIT_PROFILES[@]} -gt 0 ]]; then
    profiles=("${EXPLICIT_PROFILES[@]}")
  else
    while IFS= read -r line; do
      [[ -n "$line" ]] && profiles+=("$line")
    done < <(discover_profiles)
  fi

  if [[ ${#profiles[@]} -eq 0 ]]; then
    echo "error: no Firefox profiles found (pass --profile <dir> to specify one)" >&2
    exit 1
  fi

  for profile_dir in "${profiles[@]}"; do
    if [[ ! -d "$profile_dir" ]]; then
      echo "error: profile directory does not exist: ${profile_dir}" >&2
      exit 1
    fi
    case "$MODE" in
      install) install_profile "$profile_dir" ;;
      uninstall) uninstall_profile "$profile_dir" ;;
      sync) run_sync --profile "$profile_dir" ;;
    esac
  done

  if [[ "$MODE" == "uninstall" && ${#EXPLICIT_PROFILES[@]} -eq 0 ]]; then
    uninstall_systemd_units
  elif [[ "$INSTALL_SYSTEMD" -eq 1 && "$MODE" != "uninstall" ]]; then
    install_systemd_units
  fi

  if [[ "$MODE" == "install" ]]; then
    echo "Restart Firefox to apply the theme."
  elif [[ "$MODE" == "uninstall" ]]; then
    echo "Restart Firefox to finish removing the theme."
  fi
}

main "$@"
