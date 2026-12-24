# MacPro6,1 (Late 2013, Dual FirePro D500) — macOS Tahoe 26.7.4 Migration Journal & Wiki

> [!CAUTION]
> **ONLY FOR THE LATE 2013 MAC PRO (`MacPro6,1`) WITH DUAL AMD FIREPRO D500 GPUs — YOU ARE DOING THIS AT YOUR OWN RISK!**
>
> This is an unofficial community guide and recovery playbook. Modifying your EFI partition, Preboot volume, or root snapshot can cause boot failures or data loss. Always maintain a full backup and a verified, bootable fallback EFI USB drive before making any system changes.

A shareable field journal, root-cause analysis, and recovery playbook documenting how a **Late 2013 Mac Pro (`MacPro6,1`, Dual AMD FirePro D500)** was upgraded from **macOS Sequoia `15.8.4` (`24H326`)** to **macOS Tahoe `26.7.4` (`25G429`)** using **OpenCore Legacy Patcher `3.0.0`**, including every error encountered, the exact log evidence behind each fix, and standalone helper scripts you can reuse.

> **TL;DR — The Two Real Blockers After Upgrading**
> 1. **Infinite reboot loop right after FileVault unlock** → Tahoe's updater left `-bsdmgroot` in Preboot `com.apple.Boot.plist`, and Safe Mode (`-x`) skipped it. On normal boot, OCLP's `RSRHelper.kext` forced a shutdown inside `BaseSystem.dmg` *before* `TemplateMigrator` could clear `-bsdmgroot`. Fix: [`tools/clear-tahoe-migration-loop.sh`](./tools/clear-tahoe-migration-loop.sh).
> 2. **Freeze at `IOPPF: StartupPowerEvents: 0x0` → `mp_` (~46s into boot)** → Carried-over Sequoia overrides (`MacPro7,1` SMBIOS spoofing + `disallow_cpufriend = true`) applied Cascade Lake power management without `CPUFriend` to an Ivy Bridge Xeon while loading `AGPM-Override.kext`. Fix: [`tools/reset-oclp-smbios-defaults.sh`](./tools/reset-oclp-smbios-defaults.sh) + rebuild OpenCore EFI.
>
> **FileVault (`fdesetup`) was NOT the crash culprit** — it works cleanly on Tahoe `26.7.4` with OCLP `3.0.0` once the two issues above are resolved.

---

## 1. Overview & Verified Configuration

| Component | Details |
| :--- | :--- |
| **Model** | Late 2013 Mac Pro (`MacPro6,1`, native SMBIOS) |
| **CPU** | 2.7 GHz 12-Core Intel Xeon E5-2697 v2 (Ivy Bridge-EP, no AVX2) |
| **Memory** | 64 GB 1866 MHz DDR3 ECC |
| **GPUs** | Dual AMD FirePro D500 3 GB (`0x1002:0x679E`, GCN 1.0 / `Legacy_GCN_7000`, Metal 2) |
| **Storage** | 1 TB 3rd-party NVMe SSD (PCIe x4 5.0 GT/s, TRIM enabled) |
| **Networking** | Broadcom BCM4360 Wi-Fi (`AirportBrcmNIC`), Dual Broadcom BCM57762 Gigabit Ethernet |
| **Bluetooth** | Apple Broadcom `BCM_20702B0` (`v150 c9317`) |
| **Source OS** | macOS Sequoia `15.8.4` (`24H326`) with OCLP `2.5.1` (`Moderate` → `MacPro7,1` spoof) |
| **Target OS** | macOS Tahoe `26.7.4` (`25G429`, Darwin `25.6.0 x86_64`) |
| **OCLP Build** | Official Dortania `main` nightly **`3.0.0`** (`feef30bf`, signed) |
| **Support Packages** | `PatcherSupportPkg v2.0.11` (`26.7.4-GCN` `RenderBox` `default.metallib` Liquid Glass fix) + `KDK_26.7.4_25G429.kdk` |
| **FileVault** | **On** (100% encrypted, unlocks normally) |
| **Verbose Boot (`-v`)** | **Kept enabled** intentionally for ongoing visibility |

> **Why Dortania's `feef30bf` nightly was used for the live Tahoe upgrade:** It includes `PatcherSupportPkg v2.0.11`, the `12.7.6` Legacy GCN split + `AMD Legacy GCN Extended`, the `26.7.4-GCN` `RenderBox` `default.metallib` Liquid Glass fix, `clear_amd_shader_caches()`, and updated `boot.efi`/APFS handling.

---

## 2. Pre-Upgrade Safety Checklist

Do these steps **while still on Sequoia** before starting the macOS 26 Tahoe upgrade:

### A. Build & Verify a Bootable Fallback EFI USB
Keep a known-working Sequoia EFI on a spare GPT USB stick (8 GB+ is plenty for EFI backup; macOS Tahoe *installer* USBs require **32 GB+**).

1. Format a USB stick as GPT with a FAT32 EFI partition (say `diskXs1`).
2. Copy your working `EFI/OC` folder from your internal EFI partition onto it.
3. Ensure `EFI/BOOT/BOOTx64.efi` exists (copy from `System/Library/CoreServices/boot.efi` if missing so Apple's Option-key boot picker recognizes the stick):
   ```bash
   sudo diskutil mount diskXs1
   DST_EFI=$(diskutil info diskXs1 | awk -F': *' '/Mount Point/{print $2}')
   sudo mkdir -p "$DST_EFI/EFI/BOOT"
   sudo cp "$DST_EFI/System/Library/CoreServices/boot.efi" "$DST_EFI/EFI/BOOT/BOOTx64.efi"
   ls -la "$DST_EFI/EFI/BOOT/BOOTx64.efi" "$DST_EFI/EFI/OC/config.plist"
   diskutil eject diskX
   ```

### B. Stage OCLP `3.0.0` Before Upgrading macOS
1. Install official signed **OpenCore Legacy Patcher `3.0.0`** (matching Tahoe `26.7.4` / `PatcherSupportPkg v2.0.11`).
2. Before building the EFI, proactively clean up the common upgrade traps:
   - Run `sudo ./tools/repair-tahoe-boot.sh` (removes legacy `EnergyDriver.kext`, clears stale Sequoia `AuxiliaryKernelExtensions.kc`, turns off MacBook-only `SimpleMSR`, keeps `-v` verbose ON).
   - Run `sudo ./tools/reset-oclp-smbios-defaults.sh` (resets `MacPro7,1` / `disallow_cpufriend` overrides back to native `MacPro6,1` defaults).
3. Open **OpenCore-Patcher.app** → **Build and Install OpenCore** → install to your internal EFI (`disk0s1`).
4. Reboot cleanly once into Sequoia to confirm the new EFI boots before running the Tahoe `26.7.4` installer.
5. After Tahoe finishes installing and you log in (use Safe Mode / `-x` if needed), apply **Post-Install Root Patches** (`PatcherSupportPkg v2.0.11` + `KDK_26.7.4_25G429.kdk`).

---

## 3. Complete Troubleshooting Journal (Errors, Root Causes & Fixes)

This is the exact chronological log of every issue hit during our live `MacPro6,1` Sequoia → Tahoe `26.7.4` migration.

---

### Issue 1 — Legacy `EnergyDriver.kext`, Stale Sequoia `AuxKC`, and `SimpleMSR.kext`

- **Symptom:** Normal boot failed immediately after the Tahoe upgrade and root patching.
- **Root Cause:**
  1. An upstream OCLP `support.py` operator-precedence bug (`if Path(relocation_path) / Path(file.name).exists():`) silently threw `TypeError` and skipped relocating:
     - `/Library/Extensions/EnergyDriver.kext` (Jan 2020 Intel Power Gadget kext)
     - Stale Sequoia (Darwin 24) `/Library/KernelCollections/AuxiliaryKernelExtensions.kc`
  2. `GUI:disable_fw_throttle = true` was enabled from an earlier config, injecting MacBook-only `SimpleMSR.kext` and `ASPP-Override.kext` into the EFI.
- **Fix:** Created and ran [`tools/repair-tahoe-boot.sh`](./tools/repair-tahoe-boot.sh):
  - Moved `/Library/Extensions/EnergyDriver.kext` → `/Library/Relocated Extensions/EnergyDriver.kext`
  - Backed up & removed stale `/Library/KernelCollections/AuxiliaryKernelExtensions.kc`
  - Set `GUI:disable_fw_throttle = false` (removes `SimpleMSR.kext` / `ASPP-Override.kext`) and `GUI:verbose_debug = true` (`-v` boot-arg) in `/Users/Shared/.com.dortania.opencore-legacy-patcher.plist`
  - Rebuilt and installed OpenCore EFI to `disk0s1`
- **Outcome:** System stayed cleaner and `-v` gave us visibility into the remaining crashes, but normal boot still forced a reboot.

---

### Issue 2 — FileVault `fdesetup disable` Error `-69573` During Active Encryption

- **Symptom:** Tahoe had FileVault active and initially still converting (`Encryption in progress: Percent completed = 67%`). Running `sudo fdesetup disable` failed:
  ```text
  FileVault was not disabled (-69573).
  ```
- **Root Cause:** macOS refuses to disable FileVault while initial encryption is still in progress.
- **Fix / Important Lesson:**
  - **Do NOT force power-off while encryption/decryption is active.** Wait until `fdesetup status` reaches `100%` (`FileVault is On.`).
  - Once encryption reached 100%, we discovered from unified kernel logs that **FileVault unlock was already succeeding on every normal boot** (`apfs_extract_booter_key: copied into apfs blob size 128`). **FileVault did not need to be disabled.**
  - `tools/repair-tahoe-boot.sh` has been updated so disabling FileVault is strictly opt-in (`--disable-filevault`).

---

### Issue 3 — Infinite Reboot Loop Right After FileVault Unlock (`-bsdmgroot` + `RSRHelper.kext` vs `TemplateMigrator`)

- **Symptom:** Every normal boot unlocked FileVault and then forced an instant reboot ~15–20 seconds later (`Previous shutdown cause: 3`, zero `.panic` reports). **Safe Mode (`-x`) booted cleanly every time.**
- **Root Cause (Verified in Unified Logs + Verbose Screen Photo):**
  1. When Tahoe `26.7.4` (`25G429`) finished upgrading, Apple's `patchd` wrote two one-time post-upgrade migration markers onto the APFS Preboot volume:
     - `/System/Volumes/Preboot/<PREBOOT_UUID>/System/Library/CoreServices/com.apple.Boot.plist`:
       ```xml
       <key>Kernel Flags</key>
       <string>-bsdmgroot</string>
       ```
     - `/System/Volumes/Preboot/<PREBOOT_UUID>/var/db/.com.apple.templatemigration` (`TemplateMigrationRequireBuildKey = 25G429`)
  2. Booting into Tahoe via **Safe Mode (`-x`)** overrode `Kernel Flags` in `boot.efi` (dropping `-bsdmgroot`), so Safe Mode skipped migration and left `-bsdmgroot` stuck on Preboot.
  3. On every normal boot, `apfs` mounted `disk1s4` cleanly, and **2 milliseconds later** `-bsdmgroot` hijacked boot into Recovery `BaseSystem.dmg`:
     ```text
     (apfs) disk1s4 mount-complete volume MacOS
     trying to find and mount BaseSystem dmg as root volume
     imageboot_pivot_image: attached disk image /System/Volumes/Recovery/<PREBOOT_UUID>/BaseSystem.dmg as disk2s1
     BS-DMG failed to authenticate intra-FS
     vfs_switch_root : shuffling mount points : /System/Volumes/BaseSystem <-> / <-> System/Volumes/macOS
     ACMTRM: _onBaseSystemBooted: BaseSystem booted (bootMode='migration')
     ```
  4. On the `-v` verbose screen, OCLP's own `RSRHelper.kext` (`com.Khronokernel.RSRHelper`) fired **before** `TemplateMigrator` could clean up `-bsdmgroot`:
     ```text
     RSRHelper rsr_help: @ restarting now
     IOReturn IONVMeBlockStorageDevice::PowerDownHandler(...)
     virtual void IONVMeController::systemWillShutdown(...)
     ...
     com.apple.xpc.launchd | ... (pid/89 [TemplateMigrato]) <Notice>: uncorking exec source upfront
     disk1s3: device is offline.
     ```
     Confirmed in `patchd` logs that there were **no pending boot-time install packages** (`/mnt5/softwareupdate/boot-install.plist doesn't exist`).
- **Fix:** Created and ran [`tools/clear-tahoe-migration-loop.sh`](./tools/clear-tahoe-migration-loop.sh):
  - Dynamically resolved `<PREBOOT_UUID>` from `ioreg` (`apfs-preboot-uuid`)
  - Backed up both files to `/Library/Relocated Extensions/preboot-migration-backup/`
  - Cleared `-bsdmgroot` from `'Kernel Flags'` in Preboot `com.apple.Boot.plist` (leaving `'Kernel Cache'` untouched) and validated with `plutil -lint`
  - Moved `.com.apple.templatemigration` into the backup folder
- **Outcome:** The `BaseSystem.dmg` / `RSRHelper` reboot loop was **100% eliminated**. Normal boot immediately progressed ~46 seconds into real macOS Tahoe (past root mount, Wi-Fi handshake, and `SystemKernelExtensions.kc`).

---

### Issue 4 — Normal Boot Freeze at `IOPPF: StartupPowerEvents: 0x0` → `mp_`

- **Symptom:** After clearing `-bsdmgroot`, normal boot loaded `SystemKernelExtensions.kc`, brought up Wi-Fi, and then froze on the `-v` console right after:
  ```text
  IOG flags 0x3 (0x51)
  ...
  IOPPF: IODeviceTree:/efi/platform/StartupPowerEvents: 0x0
  ...
  mp_
  ```
  *(where `mp_` is the start of `mp_kdp_enter()` halting the console)*
- **Root Cause:** Four carried-over non-default settings from Sequoia were still in `/Users/Shared/.com.dortania.opencore-legacy-patcher.plist`:
  - `GUI:serial_settings = Moderate`
  - `GUI:override_smbios = MacPro7,1` (injecting `SMC-Spoof.kext` and `AGPM-Override.kext`)
  - `GUI:disallow_cpufriend = true` (**disabling `CPUFriend`** while spoofed as Cascade Lake `MacPro7,1`, so `IOPPF`/`X86PlatformPlugin` applied `MacPro7,1` power management directly to an Ivy Bridge Xeon E5-2697 v2)
  - `GUI:allow_native_spoofs = true`
  - Safe Mode (`-x`) skipped `AGPM-Override.kext`, `AppleIntelCPUPowerManagement.kext`, `AMDRadeonX4000.kext`, and `AppleHDA.kext`, which is why Safe Mode still booted cleanly.
- **Fix:** Created and ran [`tools/reset-oclp-smbios-defaults.sh`](./tools/reset-oclp-smbios-defaults.sh):
  - Backed up `/Users/Shared/.com.dortania.opencore-legacy-patcher.plist` to `/Library/Relocated Extensions/oclp-settings-backup/`
  - Reset `GUI:serial_settings = None`, `GUI:override_smbios = Default`, `GUI:disallow_cpufriend = false`, `GUI:allow_native_spoofs = false` (keeping `GUI:disable_fw_throttle = false` and `GUI:verbose_debug = true`)
  - Removed the stale 0-byte `/Library/KernelCollections/AuxiliaryKernelExtensions.kc.*` temp file left by the freeze
  - Rebuilt and installed OpenCore EFI to `disk0s1` (confirming `Using Model ID: MacPro6,1`, without `SMC-Spoof.kext` or `AGPM-Override.kext`)
  - *Implementation note:* `PlistBuddy` treats `:` as a key-path separator, so keys like `GUI:serial_settings` must be escaped as `GUI\:serial_settings`.
- **Outcome:** **Clean normal boot directly to the Tahoe `26.7.4` desktop!** Stock Tahoe `AppleGraphicsPowerManagement.kext` natively recognized `MacPro6,1` (`GFX1 Control ID 16`, `GFX2 Control ID 17`) with zero `unknownPlatform` warnings.

---

### Issue 5 — Electron Hybrid GPU Fixer (`LaunchAgent` Unloaded + Legacy Root `_CodeSignature`)

- **Symptom / Check After Upgrade:**
  - All 7 patched Electron apps (`Antigravity`, `Antigravity IDE`, `balenaEtcher`, `Discord`, `Notion`, `Obsidian`, `Slack`) survived the Tahoe upgrade intact, passed `codesign --verify --deep --strict`, and active Chromium GPU processes still received all 3 required hybrid GPU flags (`--ignore-gpu-blocklist --disable-accelerated-2d-canvas --disable-gpu-rasterization`).
  - However, immediately after the first normal boot, the user `LaunchAgent` (`com.macpro61.electron-app-fixer`) briefly showed `state: not loaded` (it later showed `loaded` on the second validation pass; still good practice to confirm with `status` after any major OS upgrade so auto-updates stay covered).
  - Earlier, running the legacy `sudo ElectronAppFixer.sh` had also left `root:admin` ownership on some `Contents/_CodeSignature/*` files, blocking a non-`sudo` user `LaunchAgent` from re-signing.
- **Fix:**
  - Re-register the user `LaunchAgent` (no `sudo` required):
    ```bash
    python3 tools/electron-app-fixer/electron_app_fixer.py install --scope user
    ```
    *(Approve any macOS Tahoe "Background Items Added" prompt under **System Settings → General → Login Items & Extensions**.)*
  - If a non-`sudo` `LaunchAgent` hits `Permission denied` on `Contents/_CodeSignature` from an older `sudo` wrapper script, either reclaim user ownership (`sudo chown -R "$(id -un):admin" "/Applications/AppName.app"`) or switch to the system `LaunchDaemon` (`sudo python3 tools/electron-app-fixer/electron_app_fixer.py install`).

---

### Issue 6 — Discord Self-Updater Nested Bundle (`app-*`) Triggering `WindowServer` Watchdog Panic

- **Symptom:** After 35+ hours of clean Tahoe `26.7.4` uptime, launching Discord after an auto-update (`app-0.0.429`, Electron `44.13.2`) caused two `WindowServer` watchdog timeouts (`40s`, `80s`) followed by a `120s` kernel panic (`userspace watchdog timeout: no successful checkins from WindowServer`) within ~2 minutes (`2026-12-23 16:14–16:18`).
- **Root Cause:** `/Applications/Discord.app` is a small launcher stub; Discord's self-updater extracts and executes the real Electron app from `~/Library/Application Support/discord/app-0.0.429/Discord.app`. Because `electron_app_fixer.py` previously scanned only `/Applications` and `~/Applications`, the nested bundle launched without the 3 required FirePro D500 hybrid GPU flags.
- **Fix:**
  - Added `nested_app_globs` (`~/Library/Application Support/discord/app-*/*.app`, `discordptb`, `discordcanary`) and non-wildcard parent-directory `WatchPaths` support to `tools/electron-app-fixer/electron_app_fixer.py` (`9/9` unit tests passing).
  - Re-ran `python3 tools/electron-app-fixer/electron_app_fixer.py install --scope user`.
  - Verified `~/Library/Application Support/discord/app-0.0.429/Discord.app` is patched and running cleanly with all 3 hybrid GPU flags active (`verify` = `OK`).
- **Related Post-Install Notes:**
  - **Electron `_cornerMask` Tahoe bug:** Keep Electron apps updated to `>= 36.9.2`, `>= 37.6.0`, or `>= 38.2.0+` to avoid `WindowServer` shadow-redraw bloat (older installs like `Obsidian 1.8.10` on Electron `34.2.0` or `balenaEtcher 2.1.4` on Electron `37.2.4` should be updated before heavy use).
  - **Discord `phoenix-*` (CEF) staged bundle:** Discord also stages `~/Library/Application Support/discord/phoenix-*/Discord.app` using `Chromium Embedded Framework.framework` (`CEF`). It is not currently matched by `app-*/*.app` or `Electron Framework.framework` detection; if Discord switches to `phoenix-*`, add its `.app` path to `include_apps` (or extend CEF detection).
  - **Initial `mediaanalysisd` crashes:** Post-upgrade `mediaanalysisd` `SIGSEGV` crashes inside `libcldcpuengine.dylib` (`OpenCL.framework` non-AVX2 CPU path) self-resolved once initial Photos/media indexing finished (`0` crashes across 35h+ continuous uptime, idling at `27 MB` physical RAM / `0%` CPU).

---

### Bonus Note — `OCLP_PHT_ERROR_INVALID_TEAM_ID` (Exit Code `166`) When Running From Source

- **Symptom:** Running OCLP from a forked source checkout failed to mount the EFI partition:
  ```text
  Command: ['/Library/PrivilegedHelperTools/com.dortania.opencore-legacy-patcher.privileged-helper', '/usr/sbin/diskutil', 'mount', 'disk0s1']
  Return Code: 166
  Likely Enum: OCLP_PHT_ERROR_INVALID_TEAM_ID
  ```
- **Root Cause:** Dortania's signed privileged helper rejects callers that aren't signed with Team ID `S74BDJXQMD`.
- **Fix:** Either use an official signed Dortania `.app` build (recommended for Tahoe `26.7.4`) or rebuild/sign the helper tool with your own Team ID (`ci_tooling/privileged_helper_tool/`).

---

## 4. Quick-Recovery Playbook (Safe Mode Cheat Sheet)

If your `MacPro6,1` is currently stuck in **Safe Mode (`-x`)** after upgrading to macOS Tahoe `26.x`, run these in order (each repair script supports `--dry-run` first and backs up what it touches):

```bash
# 1. Remove legacy EnergyDriver.kext, clear stale Sequoia AuxKC, disable SimpleMSR, enable -v
./tools/repair-tahoe-boot.sh --dry-run
sudo ./tools/repair-tahoe-boot.sh

# 2. If normal boot unlocks FileVault and instantly reboots (BaseSystem.dmg / RSRHelper loop)
./tools/clear-tahoe-migration-loop.sh --dry-run
sudo ./tools/clear-tahoe-migration-loop.sh

# 3. If normal boot freezes at IOPPF / mp_ with MacPro7,1 SMBIOS spoofing
./tools/reset-oclp-smbios-defaults.sh --dry-run
sudo ./tools/reset-oclp-smbios-defaults.sh

# 4. Open /Applications/OpenCore-Patcher.app -> Build and Install OpenCore -> disk0s1
#    Confirm the build log shows: "Using Model ID: MacPro6,1"

# 5. Reboot normally (do NOT hold Shift)

# 6. Once on the desktop, run read-only validation
./tools/tahoe-post-boot-validate.sh
```

> **Unified Log Tip (`zsh`):** `log` is a built-in command in `zsh` — always invoke `/usr/bin/log show ...` when inspecting boot logs.

---

## 5. Helper Scripts Reference

All scripts under `tools/` are **100% standalone** and do not modify `opencore_legacy_patcher/`, `payloads/`, or `ci_tooling/`.

| Script | Purpose | Requires `sudo`? | Dry-Run / Rollback |
| :--- | :--- | :---: | :--- |
| [`tools/repair-tahoe-boot.sh`](./tools/repair-tahoe-boot.sh) | Relocates legacy `EnergyDriver.kext`, removes stale Sequoia `AuxKC`, disables `SimpleMSR`, enables `-v`, reports FileVault status | Yes (`--dry-run` no) | `--dry-run` · opt-in `--disable-filevault` · `--no-verbose` |
| [`tools/clear-tahoe-migration-loop.sh`](./tools/clear-tahoe-migration-loop.sh) | Dynamically finds Preboot UUID, strips `-bsdmgroot` from `com.apple.Boot.plist`, moves `.com.apple.templatemigration` to backup | Yes (`--dry-run` no) | `--dry-run` · `--restore` |
| [`tools/reset-oclp-smbios-defaults.sh`](./tools/reset-oclp-smbios-defaults.sh) | Resets `MacPro7,1` / `disallow_cpufriend` overrides to native `MacPro6,1` defaults and cleans stale `AuxiliaryKernelExtensions.kc.*` temp files | Yes (`--dry-run` no) | `--dry-run` · `--restore` |
| [`tools/tahoe-post-boot-validate.sh`](./tools/tahoe-post-boot-validate.sh) | Read-only verification of OS, safeboot, kexts, Dual D500 Metal 2, AGPM, WindowServer CPU, audio, Wi-Fi/Ethernet, BT, NVMe, Preboot health, and Electron fixer | **No** | Read-only (`--show-ip` optional) |
| [`tools/electron-app-fixer/electron_app_fixer.py`](./tools/electron-app-fixer/README.md) | Automated in-place hybrid GPU wrapper & watcher for Electron apps on FirePro D500 | Optional (`--scope user` vs system) | `scan` · `verify` · `status` · `restore` · `uninstall --restore-apps` |

---

## 6. Final Verified Post-Boot Validation Snapshot

Measured on the first clean normal boot into **macOS Tahoe `26.7.4` (`25G429`)** with `-v` verbose mode left enabled:

| Subsystem | Result | Verified Evidence |
| :--- | :---: | :--- |
| **OS / Kernel / Boot** | PASS | `macOS 26.7.4 (25G429)` / `Darwin 25.6.0`, `kern.safeboot=0`, `Previous shutdown cause: 5`, `0` panics |
| **FileVault & SIP** | PASS | `FileVault is On.` (unlocks cleanly); custom SIP `0x803` (OCLP root-patch config) |
| **OCLP Core Kexts** | PASS | `Lilu 1.7.2`, `RestrictEvents 1.1.7`, `FeatureUnlock 1.1.8`, `CryptexFixup 1.0.5`, `RSRHelper 1.0.2`, `AMFIPass 1.4.1`, `NVMeFix 1.1.3` |
| **Dual FirePro D500 (Metal 2)** | PASS | Both GPUs (`0x1002:0x679E`, Slot-1 & Slot-2, PCIe x16) report `Metal 2`; `AMDRadeonX4000 4.0.8` + `AMD7000Controller 4.0.8` + `AMDFramebuffer 4.0.8` + `AMDSupport 4.0.8` loaded |
| **Hardware Acceleration** | PASS | `17,415` GFX commands completed, `recoveryCount=0`, clocks scaling (`300/150 MHz` idle, `450/1270 MHz` active), temps `55°C / 59°C` |
| **`WindowServer` CPU** | PASS | Dropped from **`158.3%`** (Safe Mode software rendering) → **`10.9%`** (Metal 2 accelerated) |
| **AGPM (Native `MacPro6,1`)** | PASS | `AGPMController` matched `MacPro6,1` natively (`GFX1 Control ID 16`, `GFX2 Control ID 17`), zero `unknownPlatform` warnings |
| **Audio (`AppleHDA 600.2`)** | PASS | Built-in Output (Internal Speakers) and DisplayPort Audio both active |
| **Network & Bluetooth** | PASS | Wired Ethernet active; BCM4360 Wi-Fi (`AirPort.BrcmNIC 1400.1.1` + `AirportBrcmFixup 2.2.1`) powered On; Bluetooth `BCM_20702B0` On |
| **NVMe SSD** | PASS | PCIe x4 `5.0 GT/s`, `TRIM: Yes` |
| **Electron Hybrid GPU Fixer** | PASS | 7/7 Electron apps patched & `codesign --verify --deep --strict` = `OK` (including nested Discord `app-0.0.429` bundle); live GPU processes verified all 3 flags active; user `LaunchAgent` `loaded`; 9/9 unit tests pass |
| **Display Check Note** | INFO | 1 display (`1920x1080 @ 60 Hz`, 30-bit color) connected during initial post-boot validation; 3-display check recorded below |

### Extended Soak Test & Multi-Monitor Verification (Dec 23, 2026)

- **3-Display Multi-Monitor:** `24E2QA` (Main, `1920×1080 @ 60 Hz`) + 2× `DELL U2412M` (`1920×1200 @ 60 Hz`), all 30-bit color online on `Slot-2` (`GFX2`).
- **35-Hour Continuous Soak (macOS 26 Memory Leak Check):** `90%` RAM free (64 GB ECC), `0 B` swap, `0` pages compressed, `WindowServer` steady at `559 MB` physical RAM with full default Liquid Glass (no Reduce Transparency needed), `0 B` leaked/non-reusable VRAM on both D500s, `Plash` + WebKit flat (`160–169 MB` per WebContent worker), and `0` crashes/panics during the 35h window.
- **Post-Discord-Fix Re-Validation (`2h 43m` uptime):** `30 PASS, 0 WARN` on `./tools/tahoe-post-boot-validate.sh`; `91%` RAM free / `0 B` swap / `0` compressed; `WindowServer` `11.0%` CPU / `294 MB` physical RAM; GPU 1 `65°C` / `2,684 MB` free / `recoveryCount=0`; GPU 2 `69°C` / `906 MB` free (`1,140 MB` reusable, `0 B` non-reusable) / `recoveryCount=0`; Discord `0.0.429` + Antigravity both verified with all 3 hybrid GPU flags active; Chrome `159` `--gpu-recent-crash-count=0`; `0` crashes/panics since reboot.
