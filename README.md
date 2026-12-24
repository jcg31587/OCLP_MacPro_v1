<div align="center">
             <h1>OpenCore Legacy Patcher (MacPro6,1 D500 Edition)</h1>
</div>

> [!CAUTION]
> **THIS REPOSITORY IS EXCLUSIVELY FOR THE LATE 2013 MAC PRO (`MacPro6,1`) WITH DUAL AMD FIREPRO D500 GPUs.**
>
> Support for every other Mac model, GPU family, wireless chipset, and legacy macOS release (prior to macOS Ventura) has been **intentionally removed**, and EFI builds enforce a runtime guard rejecting any model other than `MacPro6,1`. Running this fork on any other Mac can fail to build or render the machine unbootable.

> [!WARNING]
> **YOU ARE DOING THIS AT YOUR OWN RISK!**
>
> This is an **unofficial, personal community fork** provided **AS-IS with zero warranty and no official support from Dortania or Acidanthera**. Modifying your Mac's EFI partition, boot arguments, Preboot volume, or sealed APFS root snapshot can cause boot failures or data loss. **Always maintain a full backup (Time Machine / clone) and a verified, bootable fallback OpenCore EFI USB drive before making any changes.**

A Python-based OpenCore EFI builder and macOS root-volume patcher built around [Acidanthera's OpenCorePkg](https://github.com/acidanthera/OpenCorePkg) and [Lilu](https://github.com/acidanthera/Lilu), thinned from upstream `dortania/OpenCore-Legacy-Patcher` and pinned to the hardware-verified upstream nightly **`feef30bf`** exclusively for the **Late 2013 Mac Pro (`MacPro6,1`) with Dual AMD FirePro D500 GPUs (`0x1002:0x679E`, GCN 1.0)** running **macOS Ventura (Darwin 22) through macOS Tahoe 26 (Darwin 25)**.

----------

**Active Component Versions:** Patcher `3.0.0` · OpenCorePkg `1.0.6` · PatcherSupportPkg `2.0.11` · Base Upstream Nightly `dortania/OpenCore-Legacy-Patcher@feef30bf`

**Hardware-Verified OS:** macOS Sequoia `15.8.x` and **macOS Tahoe `26.7.4` (`25G429`, Darwin `25.6.0`)** with FileVault On, native `MacPro6,1` SMBIOS, Dual D500 Metal 2 acceleration, native `AGPM` (`GFX1` / `GFX2`), and `AppleHDA 600.2`.

----------

## Key Features in This `MacPro6,1` Edition

* Dedicated support for **macOS Ventura (13), Sonoma (14), Sequoia (15), and Tahoe (26)** on `MacPro6,1`
* Thinned `payloads/` (~55 MB) targeting `MacPro6,1` hardware (`AMDLegacyGCN`, `AMD Legacy GCN Extended`, `AMDOpenCL`, `ModernWireless` BCM4360, `ModernAudio` `AppleHDA` on Tahoe)
* Fixed macOS 26 (Tahoe / Darwin 25) version mapping (`os_conversion`), 32 GB+ USB installer sizing/progress clamping, and `macos-26-intel` GitHub Actions validation
* Automated Tahoe `26.7.4` boot-loop and kernel-collection safety fixes plus explicit `MacPro6,1`-only runtime guards
* Native Over the Air (OTA) System Updates, FileVault 2, Recovery OS, Safe Mode, and Vaulting support
* Retained optional capabilities for `MacPro6,1`:
  * **3rd-Party NVMe & Stock Apple SSD**: `NVMeFix.kext`, `NvmExpressDxe.efi`, and `IOS3XeFamily.kext`
  * **Sonoma+ USB/Thunderbolt Ethernet**: `ECM-Override.kext` and `CatalinaIntelI210Ethernet.kext`
  * **Optional `MacPro7,1` SMBIOS Spoofing & Power Management**: `SMC-Spoof.kext`, `CPUFriend.kext` + `CPUFriendDataProvider.kext` (`MacPro6,1`), `AGPM-Override.kext` (`GFX1`/`GFX2`), `WhateverGreen.kext`, and `FeatureUnlock.kext`
  * **DEBUG Builds**: `OpenCore-DEBUG.zip`, `*-DEBUG.zip` kexts, and `DebugEnhancer.kext`

----------

## Changes Made From Base Upstream Nightly (`feef30bf`) & Justifications

Every deviation from upstream `dortania/OpenCore-Legacy-Patcher@feef30bf` (`PatcherSupportPkg v2.0.11`) is listed below with the exact reason it exists.

### 1. Hardware Scope & Payload Thinning (`MacPro6,1` ONLY)

| Change | Where | Justification |
| :--- | :--- | :--- |
| Restricted `SupportedSMBIOS` to `["MacPro6,1"]` (retained `MacPro7,1` solely as SMBIOS spoof target) | `datasets/model_array.py`, `datasets/smbios_data.py` | Prevents unintended use on unsupported hardware and eliminates ~99% of non-applicable model logic. |
| Added strict `MacPro6,1`-only runtime guard raising `ValueError` for any other model | `efi_builder/build.py` (`_build_efi`) | Fail-fast safety net so this fork cannot silently generate an EFI for another Mac model. |
| Added `MacPro6,1 ONLY — USE AT YOUR OWN RISK` banners | `support/logging_handler.py`, `wx_gui/gui_main_menu.py` | Ensures anyone running the CLI, GUI, or reading a log file immediately sees the hardware restriction and risk disclaimer. |
| Thinned `payloads/` to ~55 MB (`27` `Kernel->Add`, `5` `UEFI->Drivers`, `6` `Kernel->Patch`, `1` `Kernel->Block`, `1` `Booter->Patch`, `3` `ACPI->Patch`, `2` `Misc->Tools`) | `payloads/`, `payloads/Config/config.plist` | Removes unused kexts, drivers, and patches for other Macs/GPUs while preserving all `MacPro6,1` + Dual D500 capabilities. |
| Removed `apfs_aligned.efi` (~718 KB) and enabled `UEFI->APFS->EnableJumpstart = True` | `payloads/Drivers/`, `efi_builder/firmware.py`, `payloads/Config/config.plist`, `constants.py` | Aligns with upstream `feef30bf` Tahoe APFS handling; removes the obsolete `sequoia_apfs_driver_path` workaround and drops payload size by ~718 KB. |

### 2. macOS Tahoe `26.7.4` Fixes Added (and Why)

| Addition / Change | Where | Root Cause & Justification |
| :--- | :--- | :--- |
| Added `clear_stale_preboot_migration_flags()` (invoked during `_preflight_checks()`, absolute paths for `run_as_root`) | `sys_patch/sys_patch_helpers.py`, `sys_patch/sys_patch.py` | **Fixes post-upgrade infinite reboot loop.** After upgrading to Tahoe `26.7.4`, macOS can leave `-bsdmgroot` in Preboot `com.apple.Boot.plist` and `.com.apple.templatemigration` behind. Safe Mode skips it, but on normal boot OCLP's `RSRHelper.kext` triggers `_PEHaltRestart` inside `BaseSystem.dmg` before `TemplateMigrator` can clear `-bsdmgroot`. This backs up `com.apple.Boot.plist`, strips `-bsdmgroot`, and relocates `.com.apple.templatemigration`. |
| Fixed `clean_auxiliary_kc()` operator-precedence `TypeError`, replaced silent `except: pass` with `logging.warning`, and added stale `AuxiliaryKernelExtensions.kc.*` cleanup | `sys_patch/kernelcache/kernel_collection/support.py` | `Path(relocation_path) / Path(file.name).exists()` evaluated `.exists()` before joining paths, causing a `TypeError` when relocating kexts. Also cleans leftover temp `AuxiliaryKernelExtensions.kc.*` files from `/Library/KernelCollections` that cause repeated `kmutil` failures. |
| Added build-time warning when cross-generation SMBIOS spoofing (`Moderate`/`Advanced` -> `MacPro7,1`) is combined with `disallow_cpufriend=True` | `efi_builder/smbios.py` (`_build`) | **Prevents Tahoe normal-boot freeze at `IOPPF: StartupPowerEvents: 0x0` → `mp_`.** Carrying over Sequoia's `MacPro7,1` spoof with `disallow_cpufriend=True` applied Cascade Lake power management without `CPUFriend` to an Ivy Bridge Xeon while loading `AGPM-Override.kext`. |
| Fixed macOS 26 (Tahoe / Darwin 25) version mapping and 32 GB+ USB installer sizing/progress clamping | `datasets/os_data.py`, `wx_gui/gui_macos_installer_flash.py` | Handles Apple's marketing version jump (`15` → `26` for Darwin `25`) and prevents Tahoe installer USBs from failing on undersized drives (32 GB+ required). |
| Ported upstream `feef30bf` Tahoe GPU stack | `sys_patch/patchsets/hardware/graphics/amd_legacy_gcn.py`, `sys_patch/sys_patch_helpers.py` | Brings in `PatcherSupportPkg v2.0.11`, the `12.7.6` Legacy GCN split + `AMD Legacy GCN Extended` (`_extended` non-AVX2, `_x4000_abi()`, `requires_unpatch()`), the Tahoe `26.7.4-GCN` `RenderBox` `default.metallib` Liquid Glass fix, and `clear_amd_shader_caches()` (replacing `disable_window_server_caching()`). |
| Relaxed `MERGE_*` validation rule (`410815b2`) & updated validation to Darwin `22`–`25` | `support/validation.py` | Matches upstream `feef30bf` patchset validation and verifies `MacPro6,1` EFIs and root-patch payloads across Ventura through Tahoe on `macos-26-intel` CI. |

### 3. Why We Pinned to Upstream `feef30bf` (Instead of Later Commits)

* Upstream commit **`feef30bf`** (`PatcherSupportPkg v2.0.11`) is the exact base **hardware-verified booting normally on macOS Tahoe `26.7.4` (`25G429`)** on this `MacPro6,1`.
* Later commits (e.g. the Dec 22 untested rootless wireless rewrite `567d4361` / `bc165017`) were **intentionally held back** until verified stable on `BCM4360`.

### 4. Codebase Optimizations & Hardening

* **Eliminated duplicate `BuildSMBIOS` execution**: `efi_builder/build.py` now instantiates `BuildSMBIOS` once and reuses it for `set_smbios()` instead of running it twice.
* **Fixed missing `.exists()` bug & sped up lookups**: `efi_builder/support.py` now properly checks `EFI/OC/config.plist` existence and replaces O(N²) list scans with O(1) `set` lookups.
* **Cached `BuildSupport` instances**: Reused single instances in `efi_builder/{build,graphics_audio,misc,smbios}.py` instead of re-instantiating repeatedly.
* **Closed leaked file handles**: Wrapped `plistlib` and `zipfile` opens in `with` context managers across `efi_builder/`, `support/`, and `sys_patch/`.
* **Removed dead/legacy modules & cleanup**: Deleted pre-Big-Sur and obsolete modules (`mkext/mkext.py`, `prelinked/prelinked.py`, `shared_patches/monterey_opencl.py`, `shared_patches/tahoe_graphics.py`, dead `_resolve_monterey_framebuffers()`), removed unused imports (`cpu_data`, `analytics_handler`, `global_settings`, `metal_31001_name`), converted `active_patchset_files` to a `set`, replaced bare `except:` blocks in `support/defaults.py` and `sys_patch/sys_patch.py` with `except Exception:`, and fixed a minor docstring typo in `efi_builder/misc.py`.

### 5. Standalone Companion Tools (`tools/` — Decoupled From Core OCLP)

None of the utilities below are imported by `opencore_legacy_patcher/`, `payloads/`, or `ci_tooling/`:

* **[`tools/electron-app-fixer/`](./tools/electron-app-fixer/README.md)** — Automated in-place Electron GPU flag wrapper (`--ignore-gpu-blocklist --disable-accelerated-2d-canvas --disable-gpu-rasterization`) and `LaunchDaemon`/`LaunchAgent` watcher for Dual FirePro D500s (covering `/Applications`, `~/Applications`, and nested updater bundles such as Discord `app-*`), plus `unittest` suite.
* **[`tools/clear-tahoe-migration-loop.sh`](./tools/clear-tahoe-migration-loop.sh)** — Safe Mode script that backs up Preboot `com.apple.Boot.plist`, removes stuck `-bsdmgroot`, and relocates `.com.apple.templatemigration`.
* **[`tools/reset-oclp-smbios-defaults.sh`](./tools/reset-oclp-smbios-defaults.sh)** — Safe Mode script that resets carried-over `MacPro7,1` SMBIOS / `disallow_cpufriend` overrides back to native `MacPro6,1` defaults.
* **[`tools/repair-tahoe-boot.sh`](./tools/repair-tahoe-boot.sh)** — Checks legacy `EnergyDriver.kext`, stale `AuxiliaryKernelExtensions.kc`, OCLP settings, and FileVault status.
* **[`tools/tahoe-post-boot-validate.sh`](./tools/tahoe-post-boot-validate.sh)** — Read-only post-boot health check verifying Dual D500 Metal 2, `AGPM`, `AppleHDA`, networking, FileVault, and Electron wrappers.

### 6. Note on Source Builds & Local Code Signing

Building a signed `.app` with a working privileged helper from source requires **your own Apple Developer Team ID** (configured in `Build-Project.command` and `ci_tooling/privileged_helper_tool/main.m`), or building the helper with `make debug` for local development. Always review `git diff` before running root-privileged commands.

----------

Note: Only clean-installs and supported macOS upgrades should be used with APFS snapshot root patching. Because Tahoe (macOS 26) installers exceed older USB thresholds, a **32 GB+ USB drive** is required when creating a macOS 26 USB installer.

## Documentation

* [**macOS Tahoe 26.7.4 Migration Journal & Wiki**](./TAHOE_26_MIGRATION_WIKI.md) — Step-by-step upgrade journal, exact log evidence for both boot blockers, recovery playbook, and links to all Tahoe scripts
* [**MacPro6,1 D500 Deployment, Chrome & Local AI Guide**](./MACPRO61_GUIDE.md) — Hardware-verified setup for `MacPro6,1`, `Moderate` `MacPro7,1` SMBIOS + Chrome 159 GPU flags, and ToshLLM (`-noavx2`) local LLM inference over OCLP Metal
* [**Electron Hybrid GPU App Fixer**](./tools/electron-app-fixer/README.md) — Seamless automated in-place wrapper and `LaunchDaemon`/`LaunchAgent` watcher for Electron apps on FirePro D500s
* [**Build and run from source**](./SOURCE.md) — Running OCLP from source on macOS
* [**Architecture**](./ARCHITECTURE.md) — Subsystem internals, module inventory, and `MacPro6,1` technical details
* [**Agent Orientation**](./AGENTS.md) — Working guide, verification workflows, and repository invariants

## Support

This fork is offered **AS-IS with no warranty or guarantee of support**. Do **not** file bugs against upstream Dortania for issues introduced by this community fork unless reproduced on an official Dortania build. For general OpenCore Legacy Patcher troubleshooting and upstream documentation:

* [OpenCore Legacy Patcher Guide](https://dortania.github.io/OpenCore-Legacy-Patcher/)
* [OpenCore Patcher Paradise Discord Server](https://discord.gg/rqdPgH8xSN)
  * Please review the upstream docs on [how to debug with OpenCore](https://dortania.github.io/OpenCore-Legacy-Patcher/DEBUG.html) to gather logs when troubleshooting.

## Credits

* [Acidanthera](https://github.com/Acidanthera)
  * OpenCorePkg, as well as many of the core kexts and tools
* [DhinakG](https://github.com/DhinakG)
  * Main co-author
* [Khronokernel](https://github.com/Khronokernel)
  * Main co-author
* [Ausdauersportler](https://github.com/Ausdauersportler)
  * iMacs Metal GPUs Upgrade Patch set and documentation
  * Great amounts of help with debugging, and code suggestions
* [vit9696](https://github.com/vit9696)
  * Endless amount of help troubleshooting, determining fixes and writing patches
* [EduCovas](https://github.com/covasedu)
  * macOS Tahoe patch set
  * [non-Metal patch set](https://github.com/moraea/non-metal-frameworks) for nVidia Tesla/Fermi/Maxwell/Pascal, AMD TeraScale 1/2, and Intel Core 1st/2nd Generation GPUs
  * [3802 Metal patch set](https://github.com/moraea/misc-patches/tree/main/3802-Metal-15) and [MetallibSupportPkg](https://github.com/dortania/MetallibSupportPkg) for nVidia Kepler and Intel Core 3rd/4th Generation GPUs
  * Metal bundle patches and shims for [nVidia Kepler](https://github.com/moraea/misc-patches/tree/main/Kepler%2013%2B), [AMD GCN 1 - 4](https://github.com/moraea/misc-patches/tree/main/GCN%2013%2B), and [AMD GCN 5 (Vega)](https://github.com/moraea/misc-patches/tree/main/vega%2013%2B)
  * [IOSurface offset patches](https://github.com/moraea/misc-patches/tree/main/Sonoma%2014.4%20IOSurface) for nVidia Kepler, AMD GCN 1 - 5, and Intel Core 3rd - 6th Generation GPUs
  * [legacy Wi-Fi patch set](https://github.com/moraea/unsupported-wifi-patches) restores functionality for Wi-Fi cards in all 2007 - 2017 models
  * [T1 patch set](https://github.com/moraea/misc-patches/tree/main/T1-Patch) restores Touch ID, Apple Pay, and other secure functionality in 2016 - 2017 models
  * AppleGVA downgrade for accelerated video decoding on 2012 - 2016 models
  * OpenCL and OpenGL downgrade for AMD GCN
  * [USB 1 patch](https://github.com/moraea/misc-patches/tree/main/IOUSBHostFamily-14.4)
* [ASentientHedgehog](https://github.com/moosethegoose2213)
  * [non-Metal patch set](https://github.com/moraea/non-metal-frameworks) for nVidia Tesla/Fermi/Maxwell/Pascal, AMD TeraScale 1/2, and Intel Core 1st/2nd Generation GPUs
* [ASentientBot](https://github.com/ASentientBot)
  * macOS Tahoe patch set
  * 3802 MTLCompiler, 31001 MTLCompiler, T1, WiFi patch sets
  * [dsce](https://github.com/moraea/dsce) and [shared code](https://github.com/moraea/moraea-common) used by some other patches
* [cdf](https://github.com/cdf)
  * Mac Pro on OpenCore Patch set and documentation
  * [Innie](https://github.com/cdf/Innie) and [NightShiftEnabler](https://github.com/cdf/NightShiftEnabler)
* [Syncretic](https://forums.macrumors.com/members/syncretic.1173816/)
  * [AAAMouSSE](https://forums.macrumors.com/threads/mp3-1-others-sse-4-2-emulation-to-enable-amd-metal-driver.2206682/), [telemetrap](https://forums.macrumors.com/threads/mp3-1-others-sse-4-2-emulation-to-enable-amd-metal-driver.2206682/post-28447707) and [SurPlus](https://github.com/reenigneorcim/SurPlus)
* [dosdude1](https://github.com/dosdude1)
  * Main author of the [original GUI](https://github.com/dortania/OCLP-GUI)
  * Development of previous patchers, laying out much of what needs to be patched
* [parrotgeek1](https://github.com/parrotgeek1)
  * [VMM Patch Set](https://github.com/dortania/OpenCore-Legacy-Patcher/blob/4a8f61a01da72b38a4b2250386cc4b497a31a839/payloads/Config/config.plist#L1222-L1281)
* [BarryKN](https://github.com/BarryKN)
  * Development of previous patchers, laying out much of what needs to be patched
* [mario_bros_tech](https://github.com/mariobrostech) and the rest of the Unsupported Mac Discord
  * Catalyst that started OpenCore Legacy Patcher
* [arter97](https://github.com/arter97/)
  * [SimpleMSR](https://github.com/arter97/SimpleMSR/) to disable firmware throttling in Nehalem+ MacBooks without batteries
* [Mr.Macintosh](https://mrmacintosh.com)
  * Endless hours helping architect and troubleshoot many portions of the project
* [flagers](https://github.com/flagersgit)
  * Aid with Nvidia Web Driver research and development
  * [non-Metal patch set](https://github.com/moraea/non-metal-frameworks) for nVidia Tesla/Fermi/Maxwell/Pascal, AMD TeraScale 1/2, and Intel Core 1st/2nd Generation GPUs
  * [Metal bundle interposer](https://github.com/moraea/misc-patches/tree/main/sequoia%2031001%20interposer) for AMD GCN 1 - 5 and Intel Core 5th/6th Generation GPUs
  * LegacyRVPL, SnapshotIsKill, etc. to aid in rapid testing and development
* [joevt](https://github.com/joevt)
  * [FixPCIeLinkrate](https://github.com/joevt/joevtApps)
* [Jazzzny](https://github.com/Jazzzny)
  * Research and various contributions to the project
  * UEFI Legacy XHCI research and development
  * NVIDIA OpenCL research and development
  * `MacBook5,2` research and development
    * LegacyKeyboardInjector
  * Pre-Ivy Bridge Aquantia Ethernet Patch
  * Non-Metal Photo Booth Patch for Monterey+
  * GUI and Backend Development
    * Updater UI
    * macOS Downloader UI
    * Downloader UI
    * USB Top Case probing
    * Developer root patching
  * Vaulting implementation
  * macOS 15 3802 Helios Research
  * UEFI bootx64.efi research
  * universal2 build research
  * Various documentation contributions
* [crystall1nedev](https://github.com/crystall1nedev)
  * Various patcher and PatcherSupportPkg contributions
* Amazing users who've graciously donate hardware:
  * [JohnD](https://forums.macrumors.com/members/johnd.53633/) - 2013 Mac Pro
  * [SpiGAndromeda](https://github.com/SpiGAndromeda) - AMD Vega 64
  * [turbomacs](https://github.com/turbomacs) - 2014 5k iMac
  * [vinaypundith](https://forums.macrumors.com/members/vinaypundith.1212357/) - MacBook7,1
   * [ThatStella7922](https://github.com/ThatStella7922) - 2017 13" MacBook Pro (A1708)
  * zephar - 2008 Mac Pro
  * jazo97 - 2011 15" MacBook Pro
  * And others (reach out if we forgot you!)
* MacRumors and Unsupported Mac Communities
  * Endless testing and reporting issues
* Apple
  * for macOS and many of the kexts, frameworks and other binaries we reimplemented into newer OSes
