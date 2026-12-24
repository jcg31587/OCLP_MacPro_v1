#!/usr/bin/env python3
"""
electron_app_fixer.py — Seamless, automated in-place Hybrid GPU fixer for macOS Electron apps.

Target hardware: Late 2013 Mac Pro (MacPro6,1) with Dual AMD FirePro D500 GPUs
running OCLP (macOS Ventura through Tahoe 26).

Modeled on ElectronAppFixer.sh, this utility wraps detected Electron app executables
in-place so normal Dock icons, Spotlight searches, Finder drag-and-drop, and URL
schemes transparently pass:
    --ignore-gpu-blocklist --disable-accelerated-2d-canvas --disable-gpu-rasterization

Enhancements over a manual shell script:
  - Safely detects legacy ElectronAppFixer.sh wrappers and upgrades them in-place
  - Detects partial in-place updates (fresh binary at orig_bin + stale .real) without
    ever overwriting the new binary with an older backup
  - Defers patching while an app is running and guards against in-flight updates
  - Preserves non-root ownership when re-signing so Squirrel/ShipIt updaters keep working
  - Supports automated LaunchDaemon (recommended, /Applications + ~/Applications) and
    LaunchAgent (no-sudo user scope) watchers with RunAtLoad + WatchPaths + StartInterval
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import glob
import json
import os
import plistlib
import pwd
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Iterator, Optional

LABEL = "com.macpro61.electron-app-fixer"
WRAPPER_MARKER = "# OCLP-MACPRO61-ELECTRON-APP-FIXER"

DEFAULT_FLAGS = [
    "--ignore-gpu-blocklist",
    "--disable-accelerated-2d-canvas",
    "--disable-gpu-rasterization",
]
DEFAULT_PERIPHERAL_APPS = [
    "Jabra Direct.app",
    "Logi Tune.app",
    "logioptionsplus.app",
    "Logi Options+.app",
]
DEFAULT_EXCLUDE_APPS = [*DEFAULT_PERIPHERAL_APPS, "OpenCore-Patcher.app"]
DEFAULT_EXCLUDE_BUNDLE_IDS = ["com.dortania.opencore-legacy-patcher"]
DEFAULT_NESTED_APP_GLOBS = [
    "~/Library/Application Support/discord/app-*/*.app",
    "~/Library/Application Support/discordptb/app-*/*.app",
    "~/Library/Application Support/discordcanary/app-*/*.app",
]

SYSTEM_SUPPORT_DIR = Path("/Library/Application Support/MacPro61-Electron-App-Fixer")
SYSTEM_LAUNCHD_PLIST = Path(f"/Library/LaunchDaemons/{LABEL}.plist")
SYSTEM_LOG_PATH = Path("/Library/Logs/MacPro61-Electron-App-Fixer.log")

USER_SUPPORT_DIR = Path.home() / "Library" / "Application Support" / "MacPro61-Electron-App-Fixer"
USER_LAUNCHD_PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
USER_LOG_PATH = Path.home() / "Library" / "Logs" / "MacPro61-Electron-App-Fixer.log"

MAX_WRAPPER_BYTES = 16384


def resolve_invoking_user_home() -> Path:
    """Resolve the invoking user's home directory, even when run under sudo."""
    if os.geteuid() == 0:
        sudo_user = os.environ.get("SUDO_USER", "").strip()
        if sudo_user and sudo_user != "root":
            try:
                return Path(pwd.getpwnam(sudo_user).pw_dir)
            except KeyError:
                pass
    return Path.home()


def resolve_scope(scope: str) -> str:
    """Resolve 'auto', 'system', or 'user' to 'system' or 'user'."""
    if scope == "system":
        return "system"
    if scope == "user":
        return "user"
    return "system" if os.geteuid() == 0 else "user"


def scope_paths(scope: str) -> dict[str, Path]:
    """Return support, config, script, launchd plist, log, and lock paths for a scope."""
    resolved = resolve_scope(scope)
    if resolved == "system":
        support_dir = SYSTEM_SUPPORT_DIR
        plist_path = SYSTEM_LAUNCHD_PLIST
        log_path = SYSTEM_LOG_PATH
    else:
        support_dir = USER_SUPPORT_DIR
        plist_path = USER_LAUNCHD_PLIST
        log_path = USER_LOG_PATH
    return {
        "support_dir": support_dir,
        "config_path": support_dir / "config.json",
        "installed_script": support_dir / "electron_app_fixer.py",
        "plist_path": plist_path,
        "log_path": log_path,
        "lock_path": support_dir / "fixer.lock",
    }


def default_scan_dirs_for_scope(scope: str) -> list[str]:
    """Return default application scan directories for the given scope."""
    resolved = resolve_scope(scope)
    if resolved == "system":
        dirs = ["/Applications"]
        user_home = resolve_invoking_user_home()
        if str(user_home) not in ("/var/root", "/root"):
            user_apps = user_home / "Applications"
            dirs.append(str(user_apps))
        return dirs
    return ["/Applications", "~/Applications"]


def default_nested_app_globs_for_scope(scope: str) -> list[str]:
    """Return default nested Electron updater bundle globs (e.g. Discord app-*) for a scope."""
    resolved = resolve_scope(scope)
    if resolved == "system":
        user_home = resolve_invoking_user_home()
        if str(user_home) not in ("/var/root", "/root"):
            return [
                f"{user_home}/Library/Application Support/discord/app-*/*.app",
                f"{user_home}/Library/Application Support/discordptb/app-*/*.app",
                f"{user_home}/Library/Application Support/discordcanary/app-*/*.app",
            ]
        return []
    return list(DEFAULT_NESTED_APP_GLOBS)


def _glob_watch_parent(pattern: str) -> Optional[Path]:
    """Return the longest non-wildcard parent directory for a glob pattern."""
    expanded = os.path.expanduser(str(pattern))
    parts = Path(expanded).parts
    prefix_parts: list[str] = []
    for part in parts:
        if glob.has_magic(part):
            break
        prefix_parts.append(part)
    if not prefix_parts:
        return None
    return Path(*prefix_parts)


def _default_config(
    scan_dirs: Optional[list[str]] = None,
    nested_app_globs: Optional[list[str]] = None,
) -> dict[str, Any]:
    return {
        "flags": list(DEFAULT_FLAGS),
        "scan_dirs": list(scan_dirs) if scan_dirs is not None else ["/Applications", "~/Applications"],
        "nested_app_globs": list(nested_app_globs) if nested_app_globs is not None else list(DEFAULT_NESTED_APP_GLOBS),
        "exclude_apps": list(DEFAULT_EXCLUDE_APPS),
        "exclude_bundle_ids": list(DEFAULT_EXCLUDE_BUNDLE_IDS),
        "include_apps": [],
        "skip_mas_apps": True,
    }


def _expand_path(raw: str | Path) -> Path:
    return Path(os.path.expanduser(str(raw)))


def _resolve_active_config_path(explicit_config: Optional[str]) -> tuple[Path, bool]:
    """
    Pick the config path to read.

    Returns (path, was_explicit). When not explicit, prefers an existing system config,
    then an existing user config, then the default path for the current privilege scope.
    """
    if explicit_config:
        return _expand_path(explicit_config), True
    sys_cfg = scope_paths("system")["config_path"]
    if sys_cfg.is_file():
        return sys_cfg, False
    user_cfg = scope_paths("user")["config_path"]
    if user_cfg.is_file():
        return user_cfg, False
    return scope_paths(resolve_scope("auto"))["config_path"], False


def load_config(
    config_path: Path,
    scan_dirs_default: Optional[list[str]] = None,
    nested_app_globs_default: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Load configuration JSON merged with defaults, enforcing strict types."""
    config = _default_config(scan_dirs=scan_dirs_default, nested_app_globs=nested_app_globs_default)
    config_path = _expand_path(config_path)
    if not config_path.exists():
        return config

    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"Invalid config JSON in {config_path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ValueError(f"Config in {config_path} must be a JSON object")

    for list_key in ("flags", "scan_dirs", "nested_app_globs", "exclude_apps", "exclude_bundle_ids", "include_apps"):
        if list_key in raw:
            if not isinstance(raw[list_key], list):
                raise ValueError(f"Config key '{list_key}' must be a list")
            config[list_key] = [str(item) for item in raw[list_key] if str(item).strip()]

    if "skip_mas_apps" in raw:
        if not isinstance(raw["skip_mas_apps"], bool):
            raise ValueError("Config key 'skip_mas_apps' must be a boolean")
        config["skip_mas_apps"] = raw["skip_mas_apps"]

    return config


def ensure_default_config(
    config_path: Path,
    scan_dirs: Optional[list[str]] = None,
    nested_app_globs: Optional[list[str]] = None,
) -> bool:
    """Create default config.json if it does not yet exist. Returns True if created."""
    config_path = _expand_path(config_path)
    if config_path.exists():
        return False
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        json.dumps(_default_config(scan_dirs=scan_dirs, nested_app_globs=nested_app_globs), indent=2) + "\n",
        encoding="utf-8",
    )
    return True


def read_app_info(app_path: Path) -> dict[str, Any]:
    """Safely parse Contents/Info.plist for an application bundle."""
    info_path = app_path / "Contents" / "Info.plist"
    if not info_path.is_file():
        return {}
    try:
        with info_path.open("rb") as fh:
            data = plistlib.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def is_electron_app(app_path: Path) -> bool:
    """Detect Electron apps via Electron Framework.framework or Contents/MacOS/Electron(.real)."""
    contents = app_path / "Contents"
    if (contents / "Frameworks" / "Electron Framework.framework").is_dir():
        return True
    macos = contents / "MacOS"
    return (macos / "Electron").is_file() or (macos / "Electron.real").is_file()


def _matches_excluded_app_name(app_name: str, excluded_names: set[str]) -> bool:
    app_lower = app_name.lower()
    if app_lower in excluded_names:
        return True
    return Path(app_name).stem.lower() in excluded_names


def _is_under_system(path: Path) -> bool:
    s = str(path)
    return s == "/System" or s.startswith("/System/")


def _walk_for_app_bundles(scan_root: Path, visited_dirs: set[tuple[int, int]]) -> Iterator[Path]:
    """
    Recursively discover *.app directories following symlinks, pruning inside each .app.

    Equivalent to `find -L <root> -type d -name '*.app' -prune`, with cycle protection.
    """
    try:
        root_stat = os.stat(scan_root)
    except OSError:
        return
    if not stat.S_ISDIR(root_stat.st_mode):
        return

    dir_key = (root_stat.st_dev, root_stat.st_ino)
    if dir_key in visited_dirs:
        return
    visited_dirs.add(dir_key)

    try:
        entries = sorted(os.scandir(scan_root), key=lambda e: e.name.lower())
    except OSError:
        return

    for entry in entries:
        entry_path = Path(entry.path)
        try:
            st = os.stat(entry.path)
        except OSError:
            continue
        if not stat.S_ISDIR(st.st_mode):
            continue
        if entry.name.lower().endswith(".app"):
            yield entry_path
            continue
        yield from _walk_for_app_bundles(entry_path, visited_dirs)


def discover_electron_apps(
    config: dict[str, Any],
    include_peripherals: bool = False,
    include_mas: bool = False,
    override_scan_dirs: Optional[list[str]] = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Discover Electron .app bundles across scan_dirs + explicit include_apps.

    Returns (targets, skipped) sorted case-insensitively by (name, path).
    """
    raw_scan_dirs = override_scan_dirs if override_scan_dirs is not None else config.get("scan_dirs", [])
    peripheral_names = {p.lower() for p in DEFAULT_PERIPHERAL_APPS} | {Path(p).stem.lower() for p in DEFAULT_PERIPHERAL_APPS}

    exclude_apps = {str(x).strip().lower() for x in config.get("exclude_apps", []) if str(x).strip()}
    if include_peripherals:
        exclude_apps = {name for name in exclude_apps if name not in peripheral_names}

    exclude_bundle_ids = {str(x).strip().lower() for x in config.get("exclude_bundle_ids", []) if str(x).strip()}
    skip_mas_apps = bool(config.get("skip_mas_apps", True)) and not include_mas

    candidates: list[tuple[Path, bool]] = []
    seen_paths: set[str] = set()
    visited_dirs: set[tuple[int, int]] = set()

    for raw_dir in raw_scan_dirs:
        scan_dir = _expand_path(raw_dir)
        if not scan_dir.is_dir():
            continue
        for app_entry in _walk_for_app_bundles(scan_dir, visited_dirs):
            try:
                resolved = app_entry.resolve()
            except OSError:
                continue
            if _is_under_system(resolved):
                continue
            key = str(resolved)
            if key not in seen_paths:
                seen_paths.add(key)
                candidates.append((resolved, False))

    if override_scan_dirs is None:
        for raw_pattern in config.get("nested_app_globs", []):
            expanded = os.path.expanduser(str(raw_pattern))
            for match in sorted(glob.glob(expanded)):
                match_path = Path(match)
                if not match_path.is_dir() or match_path.suffix.lower() != ".app":
                    continue
                try:
                    resolved = match_path.resolve()
                except OSError:
                    continue
                if _is_under_system(resolved):
                    continue
                key = str(resolved)
                if key not in seen_paths:
                    seen_paths.add(key)
                    candidates.append((resolved, False))

    for raw_include in config.get("include_apps", []):
        inc_path = _expand_path(raw_include)
        if not inc_path.is_dir() or inc_path.suffix.lower() != ".app":
            continue
        try:
            resolved = inc_path.resolve()
        except OSError:
            continue
        if _is_under_system(resolved):
            continue
        key = str(resolved)
        if key not in seen_paths:
            seen_paths.add(key)
            candidates.append((resolved, True))
        else:
            candidates = [(p, True if str(p) == key else exp) for p, exp in candidates]

    targets: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for app_path, is_explicit in candidates:
        if not is_explicit and not is_electron_app(app_path):
            continue

        info = read_app_info(app_path)
        exec_name = str(info.get("CFBundleExecutable") or "").strip()
        bundle_id = str(info.get("CFBundleIdentifier") or "").strip()
        version = str(info.get("CFBundleVersion") or "1").strip()
        short_version = str(info.get("CFBundleShortVersionString") or version).strip()

        entry: dict[str, Any] = {
            "path": app_path,
            "name": app_path.name,
            "display_name": app_path.stem,
            "exec_name": exec_name,
            "bundle_id": bundle_id,
            "version": version,
            "short_version": short_version,
            "explicit": is_explicit,
        }

        if _matches_excluded_app_name(app_path.name, exclude_apps):
            entry["reason"] = "excluded_app_name"
            skipped.append(entry)
            continue

        if bundle_id and bundle_id.lower() in exclude_bundle_ids:
            entry["reason"] = "excluded_bundle_id"
            skipped.append(entry)
            continue

        if skip_mas_apps and (app_path / "Contents" / "_MASReceipt").exists():
            entry["reason"] = "mac_app_store_receipt"
            skipped.append(entry)
            continue

        targets.append(entry)

    targets.sort(key=lambda item: (item["name"].lower(), str(item["path"]).lower()))
    skipped.sort(key=lambda item: (item["name"].lower(), str(item["path"]).lower()))
    return targets, skipped


def build_wrapper_script(exec_name: str, flags: list[str]) -> str:
    """Build a symlink-safe bash wrapper script invoking <exec_name>.real with literal flags."""
    quoted_real = shlex.quote(f"{exec_name}.real")
    quoted_flags = " ".join(shlex.quote(flag) for flag in flags if str(flag))
    if quoted_flags:
        exec_line = f'exec "$DIR/$REAL_BIN" {quoted_flags} "$@"'
    else:
        exec_line = 'exec "$DIR/$REAL_BIN" "$@"'

    return (
        "#!/bin/bash\n"
        f"{WRAPPER_MARKER}\n"
        'SOURCE="$0"\n'
        'while [ -L "$SOURCE" ]; do\n'
        '  DIR=$(cd -P "$(dirname "$SOURCE")" && pwd)\n'
        '  SOURCE=$(readlink "$SOURCE")\n'
        '  [[ "$SOURCE" != /* ]] && SOURCE="$DIR/$SOURCE"\n'
        "done\n"
        'DIR=$(cd -P "$(dirname "$SOURCE")" && pwd)\n'
        f"REAL_BIN={quoted_real}\n"
        f"{exec_line}\n"
    )


def classify_executable(path: Path, exec_name: str) -> str:
    """Classify an executable path as 'missing', 'managed_wrapper', 'legacy_wrapper', or 'binary'."""
    if not path.is_file():
        return "missing"
    try:
        st = path.stat()
        if st.st_size <= MAX_WRAPPER_BYTES:
            with path.open("rb") as fh:
                data = fh.read(MAX_WRAPPER_BYTES)
            if data.startswith(b"#!"):
                text = data.decode("utf-8", errors="replace")
                if WRAPPER_MARKER in text:
                    return "managed_wrapper"
                if exec_name and f"{exec_name}.real" in text:
                    return "legacy_wrapper"
    except OSError:
        return "missing"
    return "binary"


def inspect_bundle_state(app_path: Path, exec_name: str, expected_script: str) -> dict[str, Any]:
    """Inspect Contents/MacOS/<exec_name> and <exec_name>.real and classify bundle state."""
    if not exec_name:
        return {
            "state": "missing_executable",
            "orig_bin": None,
            "real_bin": None,
            "orig_kind": "missing",
            "real_kind": "missing",
        }

    macos_dir = app_path / "Contents" / "MacOS"
    orig_bin = macos_dir / exec_name
    real_bin = macos_dir / f"{exec_name}.real"
    orig_kind = classify_executable(orig_bin, exec_name)
    real_kind = classify_executable(real_bin, exec_name)

    if orig_kind == "missing" and real_kind == "missing":
        state = "missing_executable"
    elif real_kind in ("managed_wrapper", "legacy_wrapper") or (
        orig_kind in ("managed_wrapper", "legacy_wrapper", "missing") and real_kind != "binary"
    ):
        state = "broken"
    elif orig_kind == "managed_wrapper" and real_kind == "binary":
        try:
            current_text = orig_bin.read_text(encoding="utf-8")
            is_exec = (orig_bin.stat().st_mode & 0o111) != 0
        except OSError:
            current_text = ""
            is_exec = False
        state = "patched" if (current_text == expected_script and is_exec) else "needs_upgrade"
    elif orig_kind == "legacy_wrapper" and real_kind == "binary":
        state = "needs_upgrade"
    elif orig_kind == "binary" and real_kind == "binary":
        state = "partial_update"
    else:
        state = "unpatched"

    return {
        "state": state,
        "orig_bin": orig_bin,
        "real_bin": real_bin,
        "orig_kind": orig_kind,
        "real_kind": real_kind,
    }


def get_running_processes() -> list[tuple[str, str, str]]:
    """Return list of (pid_str, ppid_str, command) from /bin/ps."""
    try:
        proc = subprocess.run(["/bin/ps", "-axo", "pid=,ppid=,command="], check=False, capture_output=True, text=True)
    except OSError:
        return []
    if proc.returncode != 0:
        return []

    items: list[tuple[str, str, str]] = []
    for line in proc.stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 2)
        if len(parts) == 3:
            items.append((parts[0], parts[1], parts[2]))
    return items


def get_running_commands() -> list[tuple[str, str]]:
    """Return list of (pid_str, command) from /bin/ps."""
    return [(pid_str, command) for pid_str, _, command in get_running_processes()]


def is_app_running(app_path: Path, running_commands: list[tuple[str, str]]) -> bool:
    """Return True if any running process executes out of <app_path>/Contents/."""
    needle = f"{app_path}/Contents/"
    return any(needle in cmd for _, cmd in running_commands)


def _is_bundle_settling(app_path: Path, orig_bin: Path, settle_seconds: float) -> bool:
    """Return True if the app bundle appears to be mid-update and still changing."""
    if settle_seconds <= 0:
        return False

    now = time.time()
    recent = False
    for check_path in (orig_bin, app_path / "Contents" / "Info.plist"):
        try:
            if now - check_path.stat().st_mtime < settle_seconds:
                recent = True
                break
        except OSError:
            continue

    if not recent:
        return False

    try:
        before = orig_bin.stat()
        before_sig = (before.st_size, before.st_mtime_ns)
    except OSError:
        return True

    time.sleep(min(settle_seconds, 3.0))

    try:
        after = orig_bin.stat()
        after_sig = (after.st_size, after.st_mtime_ns)
    except OSError:
        return True

    return before_sig != after_sig


@contextlib.contextmanager
def file_lock(lock_path: Path) -> Iterator[None]:
    """Acquire an exclusive non-blocking flock at lock_path."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _resign_bundle_on_macos(
    app_path: Path,
    owner_uid: Optional[int],
    owner_gid: Optional[int],
) -> Optional[str]:
    """Clear quarantine/xattrs and ad-hoc deep-sign app_path, preserving non-root ownership."""
    if sys.platform != "darwin":
        return None

    xattr_cmd = ["/usr/bin/xattr", "-cr", str(app_path)]
    codesign_cmd = ["/usr/bin/codesign", "--force", "--deep", "--sign", "-", str(app_path)]

    as_owner_kwargs: dict[str, Any] = {}
    tried_as_owner = False
    if os.geteuid() == 0 and owner_uid is not None and owner_uid != 0:
        as_owner_kwargs["user"] = owner_uid
        if owner_gid is not None:
            as_owner_kwargs["group"] = owner_gid
        tried_as_owner = True

    warning: Optional[str] = None
    if tried_as_owner:
        subprocess.run(xattr_cmd, check=False, capture_output=True, **as_owner_kwargs)
        sign_proc = subprocess.run(codesign_cmd, check=False, capture_output=True, text=True, **as_owner_kwargs)
        if sign_proc.returncode != 0:
            subprocess.run(xattr_cmd, check=False, capture_output=True)
            retry = subprocess.run(codesign_cmd, check=False, capture_output=True, text=True)
            if retry.returncode != 0:
                detail = (retry.stderr or retry.stdout or "").strip()
                warning = f"codesign reported an issue on {app_path}" + (f": {detail}" if detail else "")
    else:
        subprocess.run(xattr_cmd, check=False, capture_output=True)
        sign_proc = subprocess.run(codesign_cmd, check=False, capture_output=True, text=True)
        if sign_proc.returncode != 0:
            detail = (sign_proc.stderr or sign_proc.stdout or "").strip()
            hint = " (try running with sudo if root-owned)" if os.geteuid() != 0 else ""
            warning = f"codesign reported an issue on {app_path}{hint}" + (f": {detail}" if detail else "")

    try:
        os.utime(app_path, None)
    except OSError:
        pass
    return warning


def patch_bundle(
    target: dict[str, Any],
    flags: list[str],
    dry_run: bool = False,
    skip_running: bool = True,
    running_commands: Optional[list[tuple[str, str]]] = None,
    settle_seconds: float = 0.0,
    sign_macos: bool = True,
) -> dict[str, Any]:
    """Patch, upgrade, or repatch a single Electron app bundle in-place."""
    app_path = Path(target["path"])
    exec_name = str(target.get("exec_name") or "").strip()
    expected_script = build_wrapper_script(exec_name, flags) if exec_name else ""
    info = inspect_bundle_state(app_path, exec_name, expected_script)
    state = info["state"]

    if state == "patched":
        return {"status": "unchanged", "app_path": app_path, "exec_name": exec_name, "warning": None}

    if state == "missing_executable":
        return {
            "status": "error",
            "app_path": app_path,
            "exec_name": exec_name,
            "warning": f"Missing CFBundleExecutable or binary in {app_path}",
        }

    if state == "broken":
        return {
            "status": "error",
            "app_path": app_path,
            "exec_name": exec_name,
            "warning": f"Refusing to modify inconsistent bundle state in {app_path} (orig={info['orig_kind']}, real={info['real_kind']})",
        }

    cmds = running_commands if running_commands is not None else get_running_commands()
    if skip_running and is_app_running(app_path, cmds):
        return {"status": "deferred_running", "app_path": app_path, "exec_name": exec_name, "warning": None}

    action_map = {
        "unpatched": "patched",
        "partial_update": "repatched",
        "needs_upgrade": "upgraded",
    }
    action_status = action_map[state]

    if dry_run:
        return {"status": action_status, "app_path": app_path, "exec_name": exec_name, "warning": None}

    orig_bin: Path = info["orig_bin"]
    real_bin: Path = info["real_bin"]

    if _is_bundle_settling(app_path, orig_bin, settle_seconds):
        return {"status": "deferred_updating", "app_path": app_path, "exec_name": exec_name, "warning": None}

    try:
        st = orig_bin.stat()
        if state in ("unpatched", "partial_update") and st.st_size <= 0:
            return {
                "status": "error",
                "app_path": app_path,
                "exec_name": exec_name,
                "warning": f"Refusing to patch empty executable: {orig_bin}",
            }
        orig_uid, orig_gid = st.st_uid, st.st_gid
    except PermissionError:
        return {
            "status": "permission_denied",
            "app_path": app_path,
            "exec_name": exec_name,
            "warning": f"Permission denied accessing {orig_bin} (run with sudo)",
        }
    except OSError as exc:
        return {"status": "error", "app_path": app_path, "exec_name": exec_name, "warning": str(exc)}

    tmp_path = orig_bin.parent / f".electron_app_fixer.tmp.{os.getpid()}"
    moved_orig = False
    try:
        tmp_path.write_text(expected_script, encoding="utf-8")
        os.chmod(tmp_path, 0o755)
        if os.geteuid() == 0:
            os.chown(tmp_path, orig_uid, orig_gid)

        if state in ("unpatched", "partial_update"):
            os.replace(orig_bin, real_bin)
            moved_orig = True

        os.replace(tmp_path, orig_bin)
    except PermissionError:
        if moved_orig and state == "unpatched":
            try:
                os.replace(real_bin, orig_bin)
            except OSError:
                pass
        return {
            "status": "permission_denied",
            "app_path": app_path,
            "exec_name": exec_name,
            "warning": f"Permission denied writing wrapper in {app_path} (run with sudo)",
        }
    except OSError as exc:
        if moved_orig and state == "unpatched":
            try:
                os.replace(real_bin, orig_bin)
            except OSError:
                pass
        return {"status": "error", "app_path": app_path, "exec_name": exec_name, "warning": str(exc)}
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    warning = _resign_bundle_on_macos(app_path, orig_uid, orig_gid) if sign_macos else None
    return {"status": action_status, "app_path": app_path, "exec_name": exec_name, "warning": warning}


def restore_bundle(
    target: dict[str, Any],
    dry_run: bool = False,
    skip_running: bool = True,
    running_commands: Optional[list[tuple[str, str]]] = None,
    sign_macos: bool = True,
) -> dict[str, Any]:
    """Restore a wrapped Electron app bundle or remove an orphan .real backup."""
    app_path = Path(target["path"])
    exec_name = str(target.get("exec_name") or "").strip()
    info = inspect_bundle_state(app_path, exec_name, "")
    orig_kind = info["orig_kind"]
    real_kind = info["real_kind"]

    if orig_kind in ("managed_wrapper", "legacy_wrapper", "missing") and real_kind == "binary":
        cmds = running_commands if running_commands is not None else get_running_commands()
        if skip_running and is_app_running(app_path, cmds):
            return {"status": "deferred_running", "app_path": app_path, "exec_name": exec_name, "warning": None}
        if dry_run:
            return {"status": "restored", "app_path": app_path, "exec_name": exec_name, "warning": None}

        orig_bin: Path = info["orig_bin"]
        real_bin: Path = info["real_bin"]
        try:
            st = real_bin.stat()
            real_uid, real_gid = st.st_uid, st.st_gid
            os.replace(real_bin, orig_bin)
        except PermissionError:
            return {
                "status": "permission_denied",
                "app_path": app_path,
                "exec_name": exec_name,
                "warning": f"Permission denied restoring {app_path} (run with sudo)",
            }
        except OSError as exc:
            return {"status": "error", "app_path": app_path, "exec_name": exec_name, "warning": str(exc)}

        warning = _resign_bundle_on_macos(app_path, real_uid, real_gid) if sign_macos else None
        return {"status": "restored", "app_path": app_path, "exec_name": exec_name, "warning": warning}

    if orig_kind == "binary" and real_kind == "binary":
        if dry_run:
            return {"status": "cleaned_orphan_backup", "app_path": app_path, "exec_name": exec_name, "warning": None}
        real_bin = info["real_bin"]
        try:
            real_bin.unlink()
        except PermissionError:
            return {
                "status": "permission_denied",
                "app_path": app_path,
                "exec_name": exec_name,
                "warning": f"Permission denied removing orphan backup {real_bin} (run with sudo)",
            }
        except OSError as exc:
            return {"status": "error", "app_path": app_path, "exec_name": exec_name, "warning": str(exc)}
        return {"status": "cleaned_orphan_backup", "app_path": app_path, "exec_name": exec_name, "warning": None}

    if orig_kind == "binary" and real_kind == "missing":
        return {"status": "unchanged", "app_path": app_path, "exec_name": exec_name, "warning": None}

    return {
        "status": "error",
        "app_path": app_path,
        "exec_name": exec_name,
        "warning": f"Cannot safely restore {app_path} (orig={orig_kind}, real={real_kind})",
    }


def build_launchd_plist(
    python_executable: str,
    installed_script: Path,
    config_path: Path,
    watch_paths: list[str],
    log_path: Path,
    start_interval: int = 900,
) -> dict[str, Any]:
    """Generate the macOS LaunchDaemon or LaunchAgent plist dictionary."""
    expanded_watches = [str(_expand_path(p)) for p in watch_paths if str(p).strip()]
    if not expanded_watches:
        expanded_watches = ["/Applications"]

    return {
        "Label": LABEL,
        "ProgramArguments": [
            str(python_executable),
            str(installed_script),
            "--config",
            str(config_path),
            "fix",
            "--skip-running",
            "--settle-seconds",
            "3",
        ],
        "RunAtLoad": True,
        "WatchPaths": expanded_watches,
        "StartInterval": int(start_interval),
        "ThrottleInterval": 10,
        "StandardOutPath": str(log_path),
        "StandardErrorPath": str(log_path),
    }


def _extract_app_bundle_path(command: str) -> Optional[Path]:
    match = re.match(r"^(.+?\.app)/Contents/", command.strip())
    if match:
        return Path(match.group(1))
    return None


def _command_has_flag(command: str, flag: str) -> bool:
    return re.search(rf"(?:^|\s){re.escape(flag)}(?:=|\s|$)", command) is not None


def _extract_app_name_from_command(command: str) -> str:
    match = re.search(r"/([^/]+?)\.app/", command)
    if match:
        return match.group(1)
    first_tok = command.strip().split(" ", 1)[0]
    return Path(first_tok).name or command


def _safe_resolve(path: Path) -> Path:
    try:
        return path.resolve()
    except OSError:
        return path


def verify_running_gpu_processes(
    required_flags: Optional[list[str]] = None,
    processes: Optional[list[tuple[str, str, str]]] = None,
    managed_app_paths: Optional[set[Path]] = None,
    excluded_app_paths: Optional[set[Path]] = None,
) -> list[dict[str, Any]]:
    """Inspect running Chromium/Electron `--type=gpu-process` processes and their main app process."""
    flags = list(required_flags) if required_flags is not None else list(DEFAULT_FLAGS)
    proc_list = list(processes) if processes is not None else get_running_processes()
    by_pid = {pid: (ppid, cmd) for pid, ppid, cmd in proc_list}

    results: list[dict[str, Any]] = []
    for pid_str, ppid_str, command in proc_list:
        if "--type=gpu-process" not in command:
            continue

        app_path = _extract_app_bundle_path(command)
        resolved_app = _safe_resolve(app_path) if app_path is not None else None
        bundle_prefix = f"{app_path}/Contents/" if app_path is not None else None

        ancestors: list[tuple[str, str]] = []
        seen: set[str] = {pid_str}
        cur_ppid = ppid_str
        for _ in range(8):
            if not cur_ppid or cur_ppid in seen or cur_ppid not in by_pid:
                break
            seen.add(cur_ppid)
            next_ppid, anc_cmd = by_pid[cur_ppid]
            if bundle_prefix is not None and not anc_cmd.startswith(bundle_prefix):
                break
            ancestors.append((cur_ppid, anc_cmd))
            cur_ppid = next_ppid

        if not ancestors and app_path is not None:
            macos_prefix = f"{app_path}/Contents/MacOS/"
            for cand_pid, _, cand_cmd in proc_list:
                if cand_cmd.startswith(macos_prefix) and "--type=" not in cand_cmd:
                    ancestors.append((cand_pid, cand_cmd))
                    break

        parent_pid, parent_command = ancestors[-1] if ancestors else ("", "")

        gpu_flags = [flag for flag in flags if _command_has_flag(command, flag)]
        parent_flags = [
            flag
            for flag in flags
            if any(_command_has_flag(anc_cmd, flag) for _, anc_cmd in ancestors)
        ]
        present = [flag for flag in flags if flag in gpu_flags or flag in parent_flags]
        missing = [flag for flag in flags if flag not in present]

        if managed_app_paths is None and excluded_app_paths is None:
            category = "managed"
        elif app_path is not None and (
            (managed_app_paths and (app_path in managed_app_paths or resolved_app in managed_app_paths))
        ):
            category = "managed"
        elif app_path is not None and (
            (excluded_app_paths and (app_path in excluded_app_paths or resolved_app in excluded_app_paths))
        ):
            category = "excluded"
        else:
            category = "unmanaged"

        results.append(
            {
                "pid": pid_str,
                "parent_pid": parent_pid,
                "app_name": _extract_app_name_from_command(command),
                "app_path": str(app_path) if app_path is not None else "",
                "category": category,
                "command": command,
                "parent_command": parent_command,
                "gpu_flags": gpu_flags,
                "parent_flags": parent_flags,
                "present_flags": present,
                "missing_flags": missing,
                "ok": len(missing) == 0,
            }
        )
    return results


def _launchd_domain(scope: str) -> str:
    return "system" if resolve_scope(scope) == "system" else f"gui/{os.getuid()}"


def _is_launchd_loaded(scope: str) -> bool:
    if sys.platform != "darwin":
        return False
    proc = subprocess.run(
        ["/bin/launchctl", "print", f"{_launchd_domain(scope)}/{LABEL}"],
        check=False,
        capture_output=True,
    )
    return proc.returncode == 0


def _run_fix_pass(
    config: dict[str, Any],
    dry_run: bool = False,
    include_peripherals: bool = False,
    include_mas: bool = False,
    override_scan_dirs: Optional[list[str]] = None,
    skip_running: bool = True,
    settle_seconds: float = 0.0,
) -> dict[str, Any]:
    targets, skipped = discover_electron_apps(
        config,
        include_peripherals=include_peripherals,
        include_mas=include_mas,
        override_scan_dirs=override_scan_dirs,
    )
    running_commands = get_running_commands()
    counts: dict[str, list[str]] = {
        "patched": [],
        "repatched": [],
        "upgraded": [],
        "unchanged": [],
        "deferred_running": [],
        "deferred_updating": [],
        "permission_denied": [],
        "error": [],
    }
    warnings: list[str] = []

    for target in targets:
        res = patch_bundle(
            target,
            flags=config["flags"],
            dry_run=dry_run,
            skip_running=skip_running,
            running_commands=running_commands,
            settle_seconds=settle_seconds,
        )
        counts[res["status"]].append(str(res["app_path"]))
        if res["warning"]:
            warnings.append(res["warning"])

    return {"targets": targets, "skipped": skipped, "counts": counts, "warnings": warnings}


def _print_fix_summary(result: dict[str, Any], dry_run: bool) -> None:
    prefix = "[DRY-RUN] " if dry_run else ""
    c = result["counts"]
    print(
        f"{prefix}Electron apps: "
        f"{len(c['patched'])} patched, "
        f"{len(c['repatched'])} repatched, "
        f"{len(c['upgraded'])} upgraded, "
        f"{len(c['unchanged'])} unchanged, "
        f"{len(c['deferred_running']) + len(c['deferred_updating'])} deferred, "
        f"{len(c['permission_denied'])} permission-denied, "
        f"{len(c['error'])} error(s), "
        f"{len(result['skipped'])} excluded"
    )
    labels = [
        ("PATCHED", "patched"),
        ("REPATCHED", "repatched"),
        ("UPGRADED", "upgraded"),
        ("DEFERRED (running)", "deferred_running"),
        ("DEFERRED (updating)", "deferred_updating"),
        ("DENIED", "permission_denied"),
        ("ERROR", "error"),
    ]
    for label, key in labels:
        for path in c[key]:
            print(f"  [{label}] {path}")
    for warn in result["warnings"]:
        print(f"  ! Warning: {warn}", file=sys.stderr)


def _validate_override_paths(paths: Optional[list[str]]) -> Optional[list[str]]:
    if not paths:
        return None
    for raw in paths:
        p = _expand_path(raw)
        if not p.is_dir():
            raise ValueError(f"Expected existing directory after --path: {raw}")
    return [str(_expand_path(raw)) for raw in paths]


def cmd_scan(args: argparse.Namespace) -> int:
    config_path, _ = _resolve_active_config_path(args.config)
    config = load_config(config_path, scan_dirs_default=default_scan_dirs_for_scope(resolve_scope("auto")))
    override_dirs = _validate_override_paths(args.path)
    targets, skipped = discover_electron_apps(
        config,
        include_peripherals=args.include_peripherals,
        include_mas=args.include_mas,
        override_scan_dirs=override_dirs,
    )
    running_commands = get_running_commands()

    print(f"Scan directories: {', '.join(override_dirs or config['scan_dirs'])}")
    print(f"Flags           : {' '.join(config['flags'])}")
    print(f"\nDetected Electron apps ({len(targets)}):")
    if not targets:
        print("  (none)")
    for target in targets:
        expected = build_wrapper_script(target["exec_name"], config["flags"]) if target["exec_name"] else ""
        state = inspect_bundle_state(target["path"], target["exec_name"], expected)["state"]
        running_tag = " [running]" if is_app_running(target["path"], running_commands) else ""
        print(f"  - {target['path']} [{target['short_version']}] ({state}){running_tag}")

    if skipped:
        print(f"\nExcluded apps ({len(skipped)}):")
        for item in skipped:
            print(f"  - {item['path']} ({item['reason']})")
    return 0


def cmd_fix(args: argparse.Namespace) -> int:
    config_path, _ = _resolve_active_config_path(args.config)
    scope = resolve_scope("auto")
    config = load_config(config_path, scan_dirs_default=default_scan_dirs_for_scope(scope))
    override_dirs = _validate_override_paths(args.path)
    skip_running = not args.force_running

    lock_path = scope_paths(scope)["lock_path"]
    if args.dry_run:
        result = _run_fix_pass(
            config,
            dry_run=True,
            include_peripherals=args.include_peripherals,
            include_mas=args.include_mas,
            override_scan_dirs=override_dirs,
            skip_running=skip_running,
            settle_seconds=0.0,
        )
        _print_fix_summary(result, dry_run=True)
        return 0

    try:
        with file_lock(lock_path):
            result = _run_fix_pass(
                config,
                dry_run=False,
                include_peripherals=args.include_peripherals,
                include_mas=args.include_mas,
                override_scan_dirs=override_dirs,
                skip_running=skip_running,
                settle_seconds=args.settle_seconds,
            )
    except BlockingIOError:
        print("Another electron_app_fixer run is already in progress; skipping.")
        return 0

    _print_fix_summary(result, dry_run=False)
    if result["counts"]["error"] or result["counts"]["permission_denied"]:
        return 1
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    config_path, _ = _resolve_active_config_path(args.config)
    scope = resolve_scope("auto")
    config = load_config(config_path, scan_dirs_default=default_scan_dirs_for_scope(scope))
    override_dirs = _validate_override_paths(args.path)
    skip_running = not args.force_running

    targets, _ = discover_electron_apps(
        config,
        include_peripherals=args.include_peripherals,
        include_mas=True,
        override_scan_dirs=override_dirs,
    )
    running_commands = get_running_commands()

    def _run_restore() -> tuple[dict[str, list[str]], list[str]]:
        counts: dict[str, list[str]] = {
            "restored": [],
            "cleaned_orphan_backup": [],
            "unchanged": [],
            "deferred_running": [],
            "permission_denied": [],
            "error": [],
        }
        warnings: list[str] = []
        for target in targets:
            res = restore_bundle(
                target,
                dry_run=args.dry_run,
                skip_running=skip_running,
                running_commands=running_commands,
            )
            counts[res["status"]].append(str(res["app_path"]))
            if res["warning"]:
                warnings.append(res["warning"])
        return counts, warnings

    if args.dry_run:
        counts, warnings = _run_restore()
    else:
        try:
            with file_lock(scope_paths(scope)["lock_path"]):
                counts, warnings = _run_restore()
        except BlockingIOError:
            print("Another electron_app_fixer run is already in progress; skipping.")
            return 0

    prefix = "[DRY-RUN] " if args.dry_run else ""
    print(
        f"{prefix}Restore summary: "
        f"{len(counts['restored'])} restored, "
        f"{len(counts['cleaned_orphan_backup'])} orphan backup(s) cleaned, "
        f"{len(counts['unchanged'])} unchanged, "
        f"{len(counts['deferred_running'])} deferred, "
        f"{len(counts['permission_denied'])} permission-denied, "
        f"{len(counts['error'])} error(s)"
    )
    for label, key in [
        ("RESTORED", "restored"),
        ("CLEANED", "cleaned_orphan_backup"),
        ("DEFERRED (running)", "deferred_running"),
        ("DENIED", "permission_denied"),
        ("ERROR", "error"),
    ]:
        for path in counts[key]:
            print(f"  [{label}] {path}")
    for warn in warnings:
        print(f"  ! Warning: {warn}", file=sys.stderr)

    return 1 if (counts["error"] or counts["permission_denied"]) else 0


def cmd_install(args: argparse.Namespace) -> int:
    scope = resolve_scope(args.scope)
    if sys.platform != "darwin" and not args.dry_run:
        print("Error: 'install' requires macOS (darwin). Use '--dry-run' to preview.", file=sys.stderr)
        return 1
    if scope == "system" and os.geteuid() != 0 and not args.dry_run:
        print("Error: system LaunchDaemon install requires sudo. Re-run with sudo or use '--scope user'.", file=sys.stderr)
        return 1
    if args.interval < 60:
        print("Error: --interval must be at least 60 seconds.", file=sys.stderr)
        return 1

    paths = scope_paths(scope)
    config_path = _expand_path(args.config) if args.config else paths["config_path"]
    scan_default = default_scan_dirs_for_scope(scope)
    nested_default = default_nested_app_globs_for_scope(scope)
    installed_script = paths["installed_script"]
    plist_path = paths["plist_path"]
    log_path = paths["log_path"]

    prefix = "[DRY-RUN] " if args.dry_run else ""
    if not args.dry_run:
        paths["support_dir"].mkdir(parents=True, exist_ok=True)
        src_script = Path(__file__).resolve()
        if src_script != installed_script.resolve():
            shutil.copy2(src_script, installed_script)
        os.chmod(installed_script, 0o755)
        created_cfg = ensure_default_config(
            config_path,
            scan_dirs=scan_default,
            nested_app_globs=nested_default,
        )
    else:
        created_cfg = not config_path.exists()

    config = load_config(
        config_path,
        scan_dirs_default=scan_default,
        nested_app_globs_default=nested_default,
    )

    if args.dry_run:
        fix_res = _run_fix_pass(config, dry_run=True, skip_running=True, settle_seconds=0.0)
    else:
        try:
            with file_lock(paths["lock_path"]):
                fix_res = _run_fix_pass(config, dry_run=False, skip_running=True, settle_seconds=0.0)
        except BlockingIOError:
            fix_res = None

    watch_paths: list[str] = []
    seen_watches: set[str] = set()
    for raw_dir in config["scan_dirs"]:
        expanded_dir = str(_expand_path(raw_dir))
        if expanded_dir not in seen_watches:
            seen_watches.add(expanded_dir)
            watch_paths.append(expanded_dir)
    for raw_pattern in config.get("nested_app_globs", []):
        parent = _glob_watch_parent(raw_pattern)
        if parent is not None and parent.is_dir():
            parent_str = str(parent)
            if parent_str not in seen_watches:
                seen_watches.add(parent_str)
                watch_paths.append(parent_str)

    plist_dict = build_launchd_plist(
        python_executable=sys.executable,
        installed_script=installed_script,
        config_path=config_path,
        watch_paths=watch_paths,
        log_path=log_path,
        start_interval=args.interval,
    )

    if not args.dry_run:
        plist_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with plist_path.open("wb") as fh:
            plistlib.dump(plist_dict, fh, sort_keys=True)
        os.chmod(plist_path, 0o644)

        domain = _launchd_domain(scope)
        subprocess.run(["/bin/launchctl", "bootout", domain, str(plist_path)], check=False, capture_output=True)
        subprocess.run(["/bin/launchctl", "bootout", f"{domain}/{LABEL}"], check=False, capture_output=True)
        boot = subprocess.run(
            ["/bin/launchctl", "bootstrap", domain, str(plist_path)],
            check=False,
            capture_output=True,
            text=True,
        )
        if boot.returncode != 0:
            err = (boot.stderr or boot.stdout or "").strip()
            print(f"Error loading launchd job ({plist_path}): {err}", file=sys.stderr)
            return 1

    kind_label = "LaunchDaemon (system)" if scope == "system" else "LaunchAgent (user)"
    print(f"{prefix}Scope           : {kind_label}")
    print(f"{prefix}Helper script   : {installed_script}")
    print(f"{prefix}Config ({'created' if created_cfg else 'existing'}): {config_path}")
    print(f"{prefix}WatchPaths      : {', '.join(plist_dict['WatchPaths'])}")
    print(f"{prefix}launchd plist   : {plist_path} (interval={args.interval}s)")
    if fix_res is not None:
        _print_fix_summary(fix_res, dry_run=args.dry_run)
        if fix_res["counts"]["deferred_running"]:
            print(
                "\nDeferred running apps will be patched automatically on the next sweep "
                "after you quit (Cmd+Q) them."
            )
    return 0


def cmd_uninstall(args: argparse.Namespace) -> int:
    scope = resolve_scope(args.scope)
    if scope == "system" and os.geteuid() != 0:
        print("Error: uninstalling the system LaunchDaemon requires sudo.", file=sys.stderr)
        return 1

    paths = scope_paths(scope)
    config_path = _expand_path(args.config) if args.config else paths["config_path"]
    plist_path = paths["plist_path"]
    installed_script = paths["installed_script"]
    config = load_config(config_path, scan_dirs_default=default_scan_dirs_for_scope(scope))

    if sys.platform == "darwin" and plist_path.exists():
        domain = _launchd_domain(scope)
        subprocess.run(["/bin/launchctl", "bootout", domain, str(plist_path)], check=False, capture_output=True)
        subprocess.run(["/bin/launchctl", "bootout", f"{domain}/{LABEL}"], check=False, capture_output=True)

    if plist_path.exists():
        plist_path.unlink()
        print(f"Removed launchd plist: {plist_path}")

    if installed_script.exists():
        installed_script.unlink()
        print(f"Removed helper script: {installed_script}")

    if args.restore_apps:
        targets, _ = discover_electron_apps(config, include_peripherals=True, include_mas=True)
        running_commands = get_running_commands()
        restored = 0
        cleaned = 0
        deferred = 0
        for target in targets:
            res = restore_bundle(target, dry_run=False, skip_running=True, running_commands=running_commands)
            if res["status"] == "restored":
                restored += 1
            elif res["status"] == "cleaned_orphan_backup":
                cleaned += 1
            elif res["status"] == "deferred_running":
                deferred += 1
                print(f"  [DEFERRED (running)] {res['app_path']}")
            if res["warning"]:
                print(f"  ! Warning: {res['warning']}", file=sys.stderr)
        print(f"Restored {restored} app(s), cleaned {cleaned} orphan backup(s), deferred {deferred} running app(s).")

    if not args.keep_config and config_path.exists():
        config_path.unlink()
        print(f"Removed config: {config_path}")

    if paths["lock_path"].exists():
        try:
            paths["lock_path"].unlink()
        except OSError:
            pass

    try:
        if paths["support_dir"].is_dir() and not any(paths["support_dir"].iterdir()):
            paths["support_dir"].rmdir()
    except OSError:
        pass

    print("Uninstall complete.")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    sys_paths = scope_paths("system")
    user_paths = scope_paths("user")
    config_path, _ = _resolve_active_config_path(args.config)
    config = load_config(config_path, scan_dirs_default=default_scan_dirs_for_scope(resolve_scope("auto")))

    print(f"System LaunchDaemon : {sys_paths['plist_path']} ({'present' if sys_paths['plist_path'].is_file() else 'not installed'})")
    if sys.platform == "darwin":
        print(f"  state             : {'loaded' if _is_launchd_loaded('system') else 'not loaded'}")
    print(f"User LaunchAgent    : {user_paths['plist_path']} ({'present' if user_paths['plist_path'].is_file() else 'not installed'})")
    if sys.platform == "darwin":
        print(f"  state             : {'loaded' if _is_launchd_loaded('user') else 'not loaded'}")
    print(f"Active config       : {config_path} ({'present' if config_path.is_file() else 'using defaults'})")
    print(f"Scan directories    : {', '.join(config['scan_dirs'])}")
    print(f"Flags               : {' '.join(config['flags'])}")

    targets, skipped = discover_electron_apps(config)
    running_commands = get_running_commands()
    print(f"\nDiscovered Electron apps ({len(targets)}):")
    if not targets:
        print("  (none)")
    for target in targets:
        expected = build_wrapper_script(target["exec_name"], config["flags"]) if target["exec_name"] else ""
        state = inspect_bundle_state(target["path"], target["exec_name"], expected)["state"]
        running_tag = " [running]" if is_app_running(target["path"], running_commands) else ""
        print(f"  - {target['path']} [{target['short_version']}] ({state}){running_tag}")

    if skipped:
        print(f"\nExcluded apps ({len(skipped)}):")
        for item in skipped:
            print(f"  - {item['path']} ({item['reason']})")

    managed_paths = {_safe_resolve(t["path"]) for t in targets}
    excluded_paths = {_safe_resolve(s["path"]) for s in skipped}
    gpu_procs = verify_running_gpu_processes(
        config["flags"],
        managed_app_paths=managed_paths,
        excluded_app_paths=excluded_paths,
    )
    print(f"\nRunning Chromium/Electron GPU processes ({len(gpu_procs)}):")
    if not gpu_procs:
        print("  (none running)")
    for proc in gpu_procs:
        if proc["category"] == "excluded":
            status_str = "skipped (excluded by config)"
        elif proc["category"] == "unmanaged":
            status_str = "skipped (unmanaged Chromium app)"
        elif proc["ok"]:
            inherited = any(flag not in proc["gpu_flags"] for flag in proc["present_flags"])
            parent_note = f" [main PID {proc['parent_pid']}]" if inherited and proc["parent_pid"] else ""
            status_str = f"OK (all flags active){parent_note}"
        else:
            status_str = f"MISSING: {' '.join(proc['missing_flags'])}"
        print(f"  - PID {proc['pid']} [{proc['app_name']}]: {status_str}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    config_path, _ = _resolve_active_config_path(args.config)
    config = load_config(config_path, scan_dirs_default=default_scan_dirs_for_scope(resolve_scope("auto")))
    flags = config["flags"]
    targets, skipped = discover_electron_apps(config)
    managed_paths = {_safe_resolve(t["path"]) for t in targets}
    excluded_paths = {_safe_resolve(s["path"]) for s in skipped}
    procs = verify_running_gpu_processes(
        flags,
        managed_app_paths=managed_paths,
        excluded_app_paths=excluded_paths,
    )

    if not procs:
        print("No running --type=gpu-process processes found.")
        return 0

    all_ok = True
    checked_count = 0
    for proc in procs:
        category = proc["category"]
        if not args.all and category != "managed":
            reason = (
                "excluded by config"
                if category == "excluded"
                else "unmanaged Chromium app (check chrome://flags)"
            )
            print(f"[SKIPPED] PID {proc['pid']} ({proc['app_name']}): {reason}")
            continue

        checked_count += 1
        if proc["ok"]:
            inherited = any(flag not in proc["gpu_flags"] for flag in proc["present_flags"])
            parent_note = f" (via main PID {proc['parent_pid']})" if inherited and proc["parent_pid"] else ""
            print(f"[OK]      PID {proc['pid']} ({proc['app_name']}): all {len(flags)} hybrid GPU flags active{parent_note}")
        else:
            all_ok = False
            print(
                f"[MISSING] PID {proc['pid']} ({proc['app_name']}): missing {' '.join(proc['missing_flags'])}",
                file=sys.stderr,
            )

    if not args.all and checked_count == 0:
        print("No running managed Electron --type=gpu-process processes found.")
    return 0 if all_ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="electron_app_fixer.py",
        description="Seamless in-place Hybrid GPU fixer & launchd watcher for Electron apps on MacPro6,1.",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="Path to JSON config file (default: auto-detect system/user config)",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    p_scan = subparsers.add_parser("scan", help="Preview detected Electron apps and their patch state")
    p_scan.add_argument("--include-peripherals", action="store_true", help="Include Jabra/Logi peripheral apps")
    p_scan.add_argument("--include-mas", action="store_true", help="Include Mac App Store (_MASReceipt) apps")
    p_scan.add_argument("--path", action="append", help="Custom scan folder (repeatable; replaces config scan_dirs)")
    p_scan.set_defaults(func=cmd_scan)

    p_fix = subparsers.add_parser("fix", help="Wrap detected Electron apps in-place with hybrid GPU flags")
    p_fix.add_argument("--dry-run", action="store_true", help="Show planned changes without modifying bundles")
    p_fix.add_argument("--include-peripherals", action="store_true", help="Include Jabra/Logi peripheral apps")
    p_fix.add_argument("--include-mas", action="store_true", help="Include Mac App Store (_MASReceipt) apps")
    p_fix.add_argument("--path", action="append", help="Custom scan folder (repeatable; replaces config scan_dirs)")
    run_group = p_fix.add_mutually_exclusive_group()
    run_group.add_argument(
        "--skip-running",
        action="store_true",
        default=True,
        help="Defer apps that are currently running (default)",
    )
    run_group.add_argument(
        "--force-running",
        action="store_true",
        help="Patch even if the app is currently running",
    )
    p_fix.add_argument(
        "--settle-seconds",
        type=float,
        default=0.0,
        help="Wait/defer if executable or Info.plist changed within this window (default: 0)",
    )
    p_fix.set_defaults(func=cmd_fix)

    p_restore = subparsers.add_parser("restore", help="Restore .real binaries and clean orphan backups")
    p_restore.add_argument("--dry-run", action="store_true", help="Show planned restores without modifying bundles")
    p_restore.add_argument("--include-peripherals", action="store_true", help="Include Jabra/Logi peripheral apps")
    p_restore.add_argument("--path", action="append", help="Custom scan folder (repeatable; replaces config scan_dirs)")
    p_restore.add_argument("--force-running", action="store_true", help="Restore even if the app is currently running")
    p_restore.set_defaults(func=cmd_restore)

    p_install = subparsers.add_parser(
        "install",
        help="Install LaunchDaemon (with sudo) or LaunchAgent, helper script, default config, and run initial fix",
    )
    p_install.add_argument(
        "--scope",
        choices=("auto", "system", "user"),
        default="auto",
        help="Install scope: system LaunchDaemon, user LaunchAgent, or auto (default: auto)",
    )
    p_install.add_argument(
        "--interval",
        type=int,
        default=900,
        help="launchd StartInterval in seconds (default: 900)",
    )
    p_install.add_argument("--dry-run", action="store_true", help="Preview installation without writing files")
    p_install.set_defaults(func=cmd_install)

    p_uninstall = subparsers.add_parser("uninstall", help="Unload launchd job and remove installed helper")
    p_uninstall.add_argument(
        "--scope",
        choices=("auto", "system", "user"),
        default="auto",
        help="Uninstall scope: system LaunchDaemon, user LaunchAgent, or auto (default: auto)",
    )
    p_uninstall.add_argument("--restore-apps", action="store_true", help="Also restore wrapped apps before exiting")
    p_uninstall.add_argument("--keep-config", action="store_true", help="Keep config.json")
    p_uninstall.set_defaults(func=cmd_uninstall)

    p_status = subparsers.add_parser("status", help="Show launchd status, app patch states, and active GPU processes")
    p_status.set_defaults(func=cmd_status)

    p_verify = subparsers.add_parser("verify", help="Verify running --type=gpu-process instances carry hybrid GPU flags")
    p_verify.add_argument(
        "--all",
        action="store_true",
        help="Also check excluded peripheral apps and unmanaged Chromium browsers",
    )
    p_verify.set_defaults(func=cmd_verify)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
