# Electron Hybrid GPU App Fixer (`MacPro6,1` D500 Edition)

Seamless, automated in-place wrapper and `launchd` watcher for macOS Electron apps on the **Late 2013 Mac Pro (`MacPro6,1`)** with **Dual AMD FirePro D500 GPUs**.

Modeled directly on `ElectronAppFixer.sh`, it wraps detected Electron app executables in-place so your **normal Dock icons, Spotlight searches, Finder drag-and-drop, and URL schemes (`vscode://`, `slack://`, etc.)** transparently launch with the hardware-verified hybrid GPU flags:

```text
--ignore-gpu-blocklist --disable-accelerated-2d-canvas --disable-gpu-rasterization
```

No separate shim icons or duplicate app folders are needed.

---

## Quick Start (macOS)

From the root of `OCLP_MacPro_v1` (branch `thin-macpro61`):

```bash
# 1. Preview detected Electron apps and their current state (read-only)
python3 tools/electron-app-fixer/electron_app_fixer.py scan

# 2. Recommended: Install system LaunchDaemon (covers /Applications + ~/Applications seamlessly)
sudo python3 tools/electron-app-fixer/electron_app_fixer.py install

# Alternative (no sudo): Install user LaunchAgent (only wraps user-writable apps)
python3 tools/electron-app-fixer/electron_app_fixer.py install --scope user

# 3. Check launchd state, wrapped apps, and active GPU processes
python3 tools/electron-app-fixer/electron_app_fixer.py status

# 4. Verify running Chromium/Electron GPU processes carry all 3 flags
python3 tools/electron-app-fixer/electron_app_fixer.py verify
```

### Manual & Uninstall Commands

```bash
# Preview or run a one-off fix pass
python3 tools/electron-app-fixer/electron_app_fixer.py fix --dry-run
sudo python3 tools/electron-app-fixer/electron_app_fixer.py fix

# Restore original .real binaries (and clean orphan backups left by partial updates)
sudo python3 tools/electron-app-fixer/electron_app_fixer.py restore

# Remove launchd job + helper script (add --restore-apps to unwrap apps too)
sudo python3 tools/electron-app-fixer/electron_app_fixer.py uninstall --restore-apps
```

---

## How Seamless Automation Works

- **Normal macOS UX**: Moves `Contents/MacOS/<exec>` → `<exec>.real` and installs a symlink-safe `bash` wrapper at `<exec>` with literal `shlex`-quoted flags. Dock icons, Spotlight, Finder drag-and-drop, and protocol links all work transparently.
- **Automatic re-patching after app updates**:
  - Runs at **boot/login** (`RunAtLoad`)
  - Watches **`/Applications`** and **`~/Applications`** (`WatchPaths`)
  - Runs a lightweight **15-minute sweep** (`StartInterval: 900`, zero-write no-op when unchanged) to catch in-place self-updates that macOS `WatchPaths` doesn't recursively trigger on
- **Fixes partial-update & legacy wrapper hazards**:
  - Detects apps already wrapped by `ElectronAppFixer.sh` and upgrades them safely without overwriting `.real`
  - Detects partial in-place updates (fresh binary at `<exec>` alongside a stale `.real`) and moves the **new** binary to `.real` instead of falling back to the older copy
  - `restore` removes orphan `.real` backups without downgrading a newer vendor binary
- **Safe around live apps & updaters**:
  - Defers patching any app currently executing out of `/Contents/` (`--skip-running`) and guards against mid-update churn (`--settle-seconds 3`)
  - Uses an exclusive `flock` lock file so overlapping `launchd` triggers never collide
  - When running as `root` via `LaunchDaemon`, preserves non-root file ownership during `xattr -cr` and `codesign --force --deep --sign -` so Squirrel/ShipIt auto-updaters keep working
- **Broad Electron detection, safe defaults**:
  - Recursively scans `/Applications` and `~/Applications` (following symlinks with cycle protection, pruning inside `*.app`, skipping `/System/`)
  - Detects both `Contents/Frameworks/Electron Framework.framework` and `Contents/MacOS/Electron`
  - Excludes peripheral apps (`Jabra Direct.app`, `Logi Tune.app`, `logioptionsplus.app`, `Logi Options+.app`), `OpenCore-Patcher.app`, and Mac App Store apps (`_MASReceipt`) by default

---

## Configuration (`config.json`)

Default locations:
- **System `LaunchDaemon`**: `/Library/Application Support/MacPro61-Electron-App-Fixer/config.json` (plist: `/Library/LaunchDaemons/com.macpro61.electron-app-fixer.plist`, log: `/Library/Logs/MacPro61-Electron-App-Fixer.log`)
- **User `LaunchAgent`**: `~/Library/Application Support/MacPro61-Electron-App-Fixer/config.json` (plist: `~/Library/LaunchAgents/com.macpro61.electron-app-fixer.plist`, log: `~/Library/Logs/MacPro61-Electron-App-Fixer.log`)

```json
{
  "flags": [
    "--ignore-gpu-blocklist",
    "--disable-accelerated-2d-canvas",
    "--disable-gpu-rasterization"
  ],
  "scan_dirs": [
    "/Applications",
    "~/Applications"
  ],
  "exclude_apps": [
    "Jabra Direct.app",
    "Logi Tune.app",
    "logioptionsplus.app",
    "Logi Options+.app",
    "OpenCore-Patcher.app"
  ],
  "exclude_bundle_ids": [
    "com.dortania.opencore-legacy-patcher"
  ],
  "include_apps": [],
  "skip_mas_apps": true
}
```

- **`include_apps`**: Add full `.app` paths for Electron/CEF apps installed outside `scan_dirs` or lacking standard Electron markers.
- **`exclude_apps` / `exclude_bundle_ids`**: Skip apps you prefer untouched (override peripherals temporarily with `--include-peripherals`).
- **`skip_mas_apps`**: Kept `true` by default to protect Mac App Store receipts (`_MASReceipt`); override with `--include-mas` or set `false`.

*(Note: when `install` runs under `sudo`, `scan_dirs` resolves `~/Applications` to the invoking user's real home directory automatically.)*

---

## macOS Caveats

- **Ad-hoc re-signing prompts**: Because wrapping replaces `Contents/MacOS/<exec>` and re-signs with `codesign --force --deep --sign -`, macOS may re-prompt TCC privacy permissions or Keychain access once per newly wrapped app or after an app update.
- **Currently running apps**: Quit (`Cmd+Q`) any running Electron app so the next sweep (or manual `fix`) wraps it and activates the flags on next launch.
- **Full vendor signature recovery**: Reinstalling an app from its original DMG/installer restores its unmodified Apple developer signature.
