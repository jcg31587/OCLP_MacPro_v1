# AGENTS.md

Orientation and working guide for AI agents operating in this repository.
For subsystem internals, module inventories, `MacPro6,1` specifics, and step-by-step modification checklists, see [`ARCHITECTURE.md`](./ARCHITECTURE.md).

## 1. Project Overview & Current State

- **Project**: **OpenCore Legacy Patcher (OCLP) — `MacPro6,1` D500 Edition** — a Python 3 desktop GUI (`wxPython`) and CLI utility built around Acidanthera's `OpenCorePkg` and `Lilu` to generate tailored OpenCore EFI configurations and apply post-install macOS root-volume patches exclusively for the **Late 2013 Mac Pro (`MacPro6,1`) with Dual AMD FirePro D500 GPUs**.
- **Repository**: `jcg31587/OCLP_MacPro_v1` (thinned from upstream `dortania/OpenCore-Legacy-Patcher` `main` at commit `4eb141c`).
- **Active Versions** (defined in `opencore_legacy_patcher/constants.py`):
  - **Patcher**: `3.0.0` (development; adds macOS 26 Tahoe support alongside Ventura–Sequoia patching for `MacPro6,1`)
  - **OpenCorePkg**: `1.0.6` (`payloads/OpenCore/OpenCore-RELEASE.zip`, `payloads/OpenCore/OpenCore-DEBUG.zip`)
  - **PatcherSupportPkg**: `2.0.9` (external `Universal-Binaries.dmg`, downloaded at build/patch/validate time — not committed to git)
  - **Target Hardware & OS Range**: `MacPro6,1` (Ivy Bridge Xeon E5 v2, Dual AMD FirePro D500 / `Legacy_GCN_7000`, Broadcom BCM4360 `AirportBrcmNIC`, Broadcom BCM57762 Ethernet) running **macOS Ventura (Darwin 22) through macOS Tahoe 26 (Darwin 25)**
  - **Supported SMBIOS Count**: `1` host model (`"MacPro6,1"`) in `SupportedSMBIOS` (`opencore_legacy_patcher/datasets/model_array.py`); `opencore_legacy_patcher/datasets/smbios_data.py` retains `MacPro6,1` plus the `MacPro7,1` SMBIOS spoof target.
- **Retained Optional Capabilities**:
  - **3rd-Party NVMe & Stock Apple SSD**: `NVMeFix.kext`, `NvmExpressDxe.efi`, and `IOS3XeFamily.kext`
  - **Sonoma+ USB/Thunderbolt Ethernet**: `ECM-Override.kext` and `CatalinaIntelI210Ethernet.kext`
  - **DEBUG OpenCore & Kexts**: `OpenCore-DEBUG.zip`, `*-DEBUG.zip`, and `DebugEnhancer.kext`
  - **Optional `MacPro7,1` SMBIOS Spoofing & FeatureUnlock**: `SMC-Spoof.kext`, `CPUFriend.kext`, `CPUFriendDataProvider.kext` (`payloads/Kexts/Plists/PlatformPlugin/MacPro6,1`), `AGPM-Override.kext` (trimmed to `MacPro6,1`), `WhateverGreen.kext`, and `FeatureUnlock.kext`

## 2. Environment & Verification Constraints

- **macOS-Only Runtime**: OCLP requires macOS frameworks and utilities at runtime (`pyobjc`/IOKit via `opencore_legacy_patcher/detections/ioreg.py`, `wxpython`, `Cocoa`, `py_sip_xnu`, `sw_vers`, `diskutil`, `hdiutil`, `kmutil`, `bless`, `sysctl`, `system_profiler`, and Mach-O tools such as `payloads/OpenCore/ocvalidate`, `payloads/OpenCore/macserial`, and `payloads/OpenCore/disklabel`).
- **Import Trap on Linux**: `opencore_legacy_patcher/__init__.py` immediately executes `from .application_entry import main`, which eagerly imports `wx_gui/gui_entry.py` (`wx`, `Cocoa`), `detections/device_probe.py` (`objc`, `CoreFoundation`), and `constants.py` (`packaging`). **Even importing a leaf module such as `opencore_legacy_patcher.datasets.model_array` fails on Linux without stubbing.** Use `ast`, `plistlib`, `rg`, or `compileall` for static inspection on Linux (or stub `opencore_legacy_patcher.__path__` and macOS modules in `sys.modules` for dry-run simulations).
- **Verification on Linux**:
  - Byte-compile check: `python3 -m compileall -q opencore_legacy_patcher ci_tooling`
  - Master template plist check: `python3 -c 'import plistlib; plistlib.load(open("payloads/Config/config.plist", "rb"))'`
  - Static AST/cross-reference inspection (validating `Constants` attributes, relative imports, `model_array` attributes, and retained `payloads/` paths).
- **Verification on macOS** (also run by CI `.github/workflows/validate-external.yml` on `macos-latest` for non-`dortania` forks):
  - Full validation suite: `python3 OpenCore-Patcher-GUI.command --validate` (invokes `PatcherValidation` in `opencore_legacy_patcher/support/validation.py`: builds OpenCore EFIs for `SupportedSMBIOS` `MacPro6,1` and the 2 D500 `example_data` fixtures across default, flipped `DEBUG`+`Minimal`, and `Moderate` (`MacPro7,1`) passes, runs `ocvalidate`, downloads/mounts `Universal-Binaries.dmg`, and verifies root-patch payloads across Darwin 22–25).

## 3. Repository Layout

| Path | Purpose |
| :--- | :--- |
| `OpenCore-Patcher-GUI.command` | Main Python entry point (launches GUI when no core CLI action flag is passed; otherwise runs CLI). |
| `Build-Project.command` | Build/sign/notarize orchestrator generating `OpenCore-Patcher.app`, `OpenCore-Patcher.pkg`, `OpenCore-Patcher-Uninstaller.pkg`, and `AutoPkg-Assets.pkg`. |
| `OpenCore-Patcher-GUI.spec` | PyInstaller `universal2` bundle definition (`payloads.dmg`, `Universal-Binaries.dmg`, `credits.html`). |
| `MACPRO61_GUIDE.md` | Hardware-verified `MacPro6,1` Dual D500 setup notes (OCLP deployment, Chrome 159 GPU flags, and ToshLLM `-noavx2` local AI profile & benchmarks). |
| `opencore_legacy_patcher/` | Core Python package (~21.5k LOC across 103 `.py` files). |
| `opencore_legacy_patcher/application_entry.py` | `OpenCoreLegacyPatcher`: startup probe orchestration, background payload DMG mount, GUI/CLI dispatch. |
| `opencore_legacy_patcher/constants.py` | `Constants`: `MacPro6,1` versions, payload/build paths, runtime flags, and `sbm_values`. |
| `opencore_legacy_patcher/datasets/` | Hardware, OS, SMBIOS (`MacPro6,1`/`MacPro7,1`), PCI, USB, SIP, AMFI, CPU, CSS datasets + 2 D500 CI fixtures (`example_data.py`). |
| `opencore_legacy_patcher/detections/` | Live IOKit/sysctl hardware probing (`device_probe.py`, `ioreg.py`), OS probing (`os_probe.py`), AMFI detection (`amfi_detect.py`). |
| `opencore_legacy_patcher/efi_builder/` | Modular OpenCore EFI & `config.plist` generator (`build.py` + 10 domain/support modules). |
| `opencore_legacy_patcher/sys_patch/` | Root volume mounting, APFS snapshot management, kernelcache rebuilds, 3 hardware + 4 shared patchsets, KDK merging, auto-patcher. |
| `opencore_legacy_patcher/support/` | CLI parsing, defaults generation, global settings, ESP installer, KDK/Metallib/macOS installer handlers, validation, privileged subprocess wrapper. |
| `opencore_legacy_patcher/sucatalog/` | Apple Software Update Catalog URL builder/parser and AppleDB product lookup. |
| `opencore_legacy_patcher/volume/` | macOS `getattrlist` volume capability probing and `cp -c` (clonefile/CoW) helpers. |
| `opencore_legacy_patcher/wx_gui/` | wxPython desktop GUI frames, dialogs, threads, and `credits.html`. |
| `payloads/` | ~56 MB thinned EFI payloads: `Config/config.plist`, `OpenCore/`, `Kexts/` (`Acidanthera/`, `Ethernet/`, `Misc/`, `Plists/`, `Wifi/`), `Drivers/` (`apfs_aligned.efi`, `NvmExpressDxe.efi`), `Icon/`, `Launch Services/`, `Tools/`. Root-patch OS binaries live externally in `PatcherSupportPkg` (`Universal-Binaries.dmg`). |
| `ci_tooling/` | Packaging modules (`ci_tooling/build_modules/`), `ci_tooling/entitlements/entitlements.plist`, `ci_tooling/pkg_assets/`, Objective-C `ci_tooling/privileged_helper_tool/`. |
| `tools/electron-app-fixer/` | Standalone automated in-place Electron Hybrid GPU wrapper, `LaunchDaemon`/`LaunchAgent` watcher, and `unittest` suite for FirePro D500 systems (modeled on `ElectronAppFixer.sh`). |
| `.github/workflows/` | `.github/workflows/validate.yml` (`dortania`), `.github/workflows/validate-external.yml` (forks), `.github/workflows/build-app-wxpython.yml`. |

## 4. Core Execution Flows

- **Startup**: `OpenCore-Patcher-GUI.command` -> `opencore_legacy_patcher.main()` -> `OpenCoreLegacyPatcher` (`opencore_legacy_patcher/application_entry.py`): initializes logging (`logging_handler.py`), probes OS (`OSProbe`) and hardware (`Computer.probe()`), mounts `payloads.dmg` with a temp shadow overlay in a background thread when running as a compiled `.app` (`RoutePayloadDiskImage`), computes defaults (`GenerateDefaults`), and dispatches either `wx_gui/gui_entry.py` (GUI) or `support/arguments.py` (CLI).
- **EFI Build**: `BuildOpenCore` (`opencore_legacy_patcher/efi_builder/build.py`) extracts `OpenCore-{RELEASE,DEBUG}.zip` and `payloads/Config/config.plist` into `Build-Folder/OpenCore-Build/EFI/OC/`, adds `Lilu.kext` + `-lilubetaall`, runs 8 builders in order (`BuildFirmware` -> `BuildWiredNetworking` -> `BuildWirelessNetworking` -> `BuildGraphicsAudio` -> `BuildStorage` -> `BuildSMBIOS` -> `BuildSecurity` -> `BuildMiscellaneous`), calls `BuildSMBIOS.set_smbios()`, runs `BuildSupport.cleanup()` (removes `Enabled: False` entries, unzips kexts/resources, strips unused plugins), dumps `config.plist`, optionally signs Vault (`payloads/Tools/CreateVault/sign.command`), and runs `BuildSupport.validate_pathing()`.
- **Root Volume Patching**: `PatchSysVolume` (`opencore_legacy_patcher/sys_patch/sys_patch.py`) runs `HardwarePatchsetDetection`, mounts `Universal-Binaries.dmg` (`PatcherSupportPkgMount`), mounts APFS root volume at `/System/Volumes/Update/mnt1` (`RootVolumeMount`), verifies `SystemVersion.plist` matches booted OS build, runs preflight (resolves dynamic patchsets, disables WindowServer caching for `AMD Legacy GCN` if needed, cleans AuxKC, merges KDK via `KernelDebugKitMerge` when required), executes `PatchType` install/remove/execute operations, writes `/System/Library/CoreServices/OpenCore-Legacy-Patcher.plist`, installs LaunchAgents/Daemons (compiled `.app` only), rebuilds kernel caches (`RebuildKernelCache`), and seals a new APFS snapshot (`APFSSnapshot.create_snapshot()`).

## 5. Critical Invariants & Gotchas

- **Master `config.plist` Contract**: `BuildSupport.enable_kext()`, `get_kext_by_bundle_path()`, `get_efi_binary_by_path()`, and `get_item_by_kv()` (`opencore_legacy_patcher/efi_builder/support.py`) mutate pre-declared entries in `payloads/Config/config.plist` and raise `IndexError` if missing. Currently pruned counts are **27** `Kernel->Add`, **6** `Kernel->Patch`, **1** `Kernel->Block`, **1** `Booter->Patch`, **0** `ACPI->Add`, **3** `ACPI->Patch`, **6** `UEFI->Drivers`, and **2** `Misc->Tools`. Every retained or newly added kext, plugin, driver, or kernel/booter/ACPI patch must exist in `payloads/Config/config.plist`. Unused `.kext/Contents/PlugIns/*.kext` raise an exception during `BuildSupport.cleanup()` unless listed in `known_unused_plugins` (`AirPortBrcm4360_Injector.kext`, `AirPortBrcmNIC_Injector.kext`).
- **`OpenLegacyBoot.efi` Cleanup**: Both `OpenCore-RELEASE.zip` and `OpenCore-DEBUG.zip` still ship `OpenLegacyBoot.efi` under `Drivers/`; `BuildFirmware._firmware_driver_handling()` (`opencore_legacy_patcher/efi_builder/firmware.py`) unlinks it so `validate_pathing()` does not fail with extra driver errors.
- **`constants.py` <-> `payloads/` Coupling**: Zip filenames in `payloads/Kexts/` and `payloads/OpenCore/` must match version strings and `RELEASE`/`DEBUG` suffixes in `opencore_legacy_patcher/constants.py` (`AMFIPass` is `RELEASE`-only).
- **Dual On-Model vs Prebuilt Logic**: `efi_builder/` modules (`wireless.py`, `graphics_audio.py`, `storage.py`) branch on `if not self.constants.custom_model:` (live `self.constants.computer`) vs `else:` (`smbios_data.smbios_dictionary[self.model]` fallback). Hardware behavior edits usually require updating both branches.
- **`PatchType` Validation Rules** (`opencore_legacy_patcher/support/validation.py`): `OVERWRITE_*` must **not** target `.framework` bundles (use `MERGE_*`, which uses `rsync`); `MERGE_*` **must** target `.framework` bundles unless listed in `patch_type_merge_exempt` (`["MechanismPlugins", "ModulePlugins"]`).
- **Darwin vs Marketing Version Pitfall (Tahoe)**: `os_data` (`opencore_legacy_patcher/datasets/os_data.py`) uses Darwin kernel majors (`big_sur=20`..`sequoia=24`, `tahoe=25`). Because Apple jumped marketing version `15` -> `26` for Tahoe (Darwin 25), `os_conversion.os_to_kernel()` (`>= 26` -> `major - 1`) and `os_conversion.kernel_to_os()` (`>= os_data.tahoe` -> `str(kernel + 1)`) explicitly handle the jump (`"26.x"` <-> `25`). Prefer comparing directly against `os_data.<name>` (Darwin major) when checking OS versions.
- **3.0.0 Transition Notes**:
  - `PatcherValidation._validate_sys_patch()` (`opencore_legacy_patcher/support/validation.py`) validates Darwin `22` (`ventura`) through `25` (`tahoe`) for `MacPro6,1`.
  - No active hardware patchset returns `True` from `requires_metallib_support_pkg()`, though `opencore_legacy_patcher/support/metallib_handler.py` and UI hooks remain intact.
- **Privileged Helper (`subprocess_wrapper.run_as_root`)**: Executes via `/Library/PrivilegedHelperTools/com.dortania.opencore-legacy-patcher.privileged-helper`. `argv[0]` **must be an absolute path** (the helper does not resolve `PATH`). Production builds enforce Dortania's Team ID (`S74BDJXQMD`) and matching certificates (`ci_tooling/privileged_helper_tool/main.m`); running root actions from source requires building the helper with `make debug` or signing with your own Team ID.
- **Settings Lifecycle**: `GenerateDefaults` (`opencore_legacy_patcher/support/defaults.py`) resets `Constants` flags before hardware probing and overlays `GUI:*` properties from `/Users/Shared/.com.dortania.opencore-legacy-patcher.plist` (`GlobalEnviromentSettings`, enforcing strict type matching against `Constants` attributes). Adding a persistent setting spans `constants.py`, `support/defaults.py`, `wx_gui/gui_settings.py`, and optionally CLI flags in `support/utilities.py` + `support/arguments.py`.
- **Developer Mode**: Creating `~/.dortania_developer` bypasses unsupported host OS blocks (`detect.py`), exposes the Settings `Developer` tab (`wx_gui/gui_settings.py`), and enables encrypted `DortaniaInternalResources.dmg` overlay mounting (`dmg_mount.py`).
- **Repo Hygiene & Lint Configs**: Upstream VuePress user documentation and its workflow were removed when thinning for `MacPro6,1`; keep agent/developer docs at repo root. `.gitignore` ignores `*.kext` except `payloads/Kexts/Plists/USB-Map.kext/`. Lint configs are `.flake8` (`extend-ignore = E501, E203`) and `.pylintrc`. Note `ci_tooling/build_modules/application.py` temporarily mutates `opencore_legacy_patcher/support/analytics_handler.py` during CI builds when analytics keys are passed.

## 6. Common Commands & Workflows

- **Launch GUI from source (macOS)**: `python3 OpenCore-Patcher-GUI.command`
- **Build OpenCore EFI via CLI (macOS)**: `python3 OpenCore-Patcher-GUI.command --build --model MacPro6,1 --verbose`
- **Root patch / unpatch via CLI (macOS)**: `python3 OpenCore-Patcher-GUI.command --patch_sys_vol` / `--unpatch_sys_vol`
- **Run full CI validation suite (macOS)**: `python3 OpenCore-Patcher-GUI.command --validate`
- **Build `.app` + `.pkg` suite (macOS)**: `python3 Build-Project.command`
- **Update Acidanthera kexts / OpenCorePkg**: `python3 payloads/Kexts/Update-Kexts.command` / `python3 payloads/OpenCore/Update-OpenCore.command`
- **Linux static syntax check**: `python3 -m compileall -q opencore_legacy_patcher ci_tooling tools`
- **Electron fixer unit tests (Linux/macOS)**: `python3 -m unittest discover -s tools/electron-app-fixer -v`
- **Electron fixer preview / install / verify (macOS)**: `python3 tools/electron-app-fixer/electron_app_fixer.py scan` · `sudo python3 tools/electron-app-fixer/electron_app_fixer.py install` · `python3 tools/electron-app-fixer/electron_app_fixer.py status` · `python3 tools/electron-app-fixer/electron_app_fixer.py verify`

## 7. Local `MacPro6,1` Handoff, Decisions & Context

- **Live Host Machine & Branch**:
  - Active branch: `thin-macpro61` (do not push to `main` unless explicitly requested).
  - Target host: Late 2013 Mac Pro (`MacPro6,1`), 2.7 GHz 12-Core Intel Xeon E5-2697 v2 (Ivy Bridge-EP, **no AVX2**), 64 GB 1866 MHz DDR3 ECC, Dual AMD FirePro D500 3 GB (`0x1002:0x679E`, GCN 1.0 / Tahiti LE / `amdgpu_gfx600`, **32 KB LDS** hardware limit), 3 external displays normalized to 60 Hz, Broadcom BCM4360 Wi-Fi, Dual BCM57762 Ethernet.
  - Live OS state: running OCLP on **macOS Sequoia 15.8.3** with **`Moderate` SMBIOS spoofing (`MacPro7,1`)**. Staying on Sequoia for now (macOS 26 Tahoe validation is green on `macos-26-intel` CI, upgrade intentionally deferred).
- **Settled Design Decisions & Rejected Approaches (Do Not Re-Open Unless Asked)**:
  - **Electron GPU Fix (`tools/electron-app-fixer/`)**:
    - User explicitly chose **seamless in-place executable wrapping** modeled on `ElectronAppFixer.sh` (replacing an earlier external-shim design) so stock Dock icons, Spotlight, drag-and-drop, and URL schemes (`vscode://`, `slack://`, etc.) work transparently.
    - Keep `tools/electron-app-fixer/` **100% standalone** — do not couple it into `opencore_legacy_patcher/`, `payloads/`, or `ci_tooling/`.
    - Required flags: `--ignore-gpu-blocklist --disable-accelerated-2d-canvas --disable-gpu-rasterization`. Do **not** pass `--use-angle=gl` (rejected by Chrome 159+ on macOS) and do **not** rely on VS Code `~/.vscode/argv.json` (`microsoft/vscode/src/mainImpl.ts` ignores `ignore-gpu-blocklist` and `disable-gpu-rasterization`).
    - Built-in safety invariants in `tools/electron-app-fixer/electron_app_fixer.py`: recognizes existing `ElectronAppFixer.sh` wrappers (`legacy_wrapper`) and upgrades without overwriting `.real`; detects partial updates (fresh `orig_bin` + stale `.real`) and moves the fresh binary to `.real` (`repatched`); defers running apps (`--skip-running`) so `codesign --force --deep --sign -` never crashes live Electron helpers; preserves non-root `(uid, gid)` under `LaunchDaemon` so Squirrel/ShipIt auto-updaters keep working; skips `/System/*`, Mac App Store `_MASReceipt` bundles (avoids exit-173 receipt crashes), `OpenCore-Patcher.app`, and peripherals (`Jabra Direct`, `Logi Tune`, `logioptionsplus`, `Logi Options+`) by default.
  - **Local AI / ToshLLM Layer Boundary**:
    - Do **not** inject Vulkan/MoltenVK or GPL-3.0 `llama.cpp`/ToshLLM shaders into BSD-3-Clause OCLP. OCLP handles the OS Metal driver layer (`AMDLegacyGCN`); userspace LLM inference runs via `engeldlgado/toshllm` (`-noavx2`).
    - Verified Dual D500 ToshLLM 0.89.0 profile (benchmarks in `MACPRO61_GUIDE.md`): `--split-mode layer`, `ngl=99`, AMD Flash Attention ON (`TOSH_FA_AMD=1`), `q8_0/q8_0` KV, Extra args `TOSH_FA_AMD_LDS32=1 TOSH_FA_PF_DISABLE=1`, disable unused built-in Chat tools. Never set `TOSH_MV_ALIGN=0` on `amdgpu_gfx600` (corrupted reads) and never combine `q8_0` KV with AMD FA OFF (forces CPU FA fallback).
    - Upstream GCN 1.0 LDS bug tracked in `engeldlgado/toshllm#229` (never post public GitHub comments/PRs without explicit user confirmation).
  - **OCLP Guardrails**: Keep fork strictly scoped to `MacPro6,1` + Dual D500; do not inject `ATY,Henbury` in `graphics_audio.py`; macOS 26 Tahoe USB installers require 32 GB+ USB drives.
- **Immediate Next Steps for the Local `MacPro6,1` Agent**:
  1. Run `python3 -m unittest discover -s tools/electron-app-fixer -v` to confirm clean checkout.
  2. Run `python3 tools/electron-app-fixer/electron_app_fixer.py scan` (read-only) to inspect live apps (`unpatched`, `needs_upgrade` for existing `ElectronAppFixer.sh` wrappers, `partial_update`, `[running]`, excluded).
  3. Preview install: `python3 tools/electron-app-fixer/electron_app_fixer.py install --dry-run`.
  4. Have user quit (`Cmd+Q`) running Electron apps so they wrap immediately, then install:
     - System `LaunchDaemon` (recommended; covers root- and user-owned `/Applications` + invoking user's `~/Applications`): `sudo python3 tools/electron-app-fixer/electron_app_fixer.py install`
     - Or no-`sudo` user `LaunchAgent` (user-writable apps only): `python3 tools/electron-app-fixer/electron_app_fixer.py install --scope user`
  5. Relaunch Electron apps normally and verify: `python3 tools/electron-app-fixer/electron_app_fixer.py status` and `python3 tools/electron-app-fixer/electron_app_fixer.py verify`.
  6. Troubleshoot via `/Library/Logs/MacPro61-Electron-App-Fixer.log` (system) or `~/Library/Logs/MacPro61-Electron-App-Fixer.log` (user); rollback with `sudo python3 tools/electron-app-fixer/electron_app_fixer.py restore` or `uninstall --restore-apps`.
  7. Only when requested by user: run `python3 OpenCore-Patcher-GUI.command --validate` on macOS, merge `thin-macpro61` into `main`, or post follow-ups on `engeldlgado/toshllm#229`.
