# ARCHITECTURE.md

Technical subsystem reference for **OpenCore Legacy Patcher (OCLP) — `MacPro6,1` D500 Edition** in `jcg31587/OCLP_MacPro_v1` (thinned at `3.0.0` dev, upstream `4eb141c`).

---

## 1. High-Level Architecture & Data Flows

OCLP separates configuration generation from post-install OS modification, streamlined here exclusively for the **Late 2013 Mac Pro (`MacPro6,1`) with Dual AMD FirePro D500 GPUs** running macOS Ventura (Darwin 22) through macOS Tahoe 26 (Darwin 25):
1. **Startup & Probing** detects the host OS (`OSProbe`) and hardware (`Computer.probe()`), mounts bundled disk images when frozen, and calculates baseline defaults (`GenerateDefaults`).
2. **EFI Builder** (`opencore_legacy_patcher/efi_builder/`) transforms `payloads/Config/config.plist` and static `payloads/` binaries (~56 MB) into a bootable `EFI/OC/` tree inside `Build-Folder/OpenCore-Build/`.
3. **Root Volume Patcher** (`opencore_legacy_patcher/sys_patch/`) detects `MacPro6,1` hardware needing OS-level patches (`AMDLegacyGCN`, `ModernWireless`, `ModernAudio`), mounts `Universal-Binaries.dmg` and the APFS root volume, merges a Kernel Debug Kit (KDK) when required, installs/merges binaries, rebuilds kernel caches, and seals a new APFS snapshot.

### 1.1 Application Startup & Mode Dispatch

```mermaid
flowchart TD
    Entry["OpenCore-Patcher-GUI.command -> opencore_legacy_patcher.main()"] --> AppInit["application_entry.OpenCoreLegacyPatcher.__init__()"]
    AppInit --> Logging["logging_handler.InitializeLoggingSupport"]
    AppInit --> OSProbe["os_probe.OSProbe (detected_os, minor, build, version)"]
    AppInit --> CompProbe["device_probe.Computer.probe() (IOKit + sysctl + NVRAM + plist)"]
    AppInit --> Unpack["Thread: reroute_payloads.RoutePayloadDiskImage (mounts payloads.dmg if frozen)"]
    AppInit --> Defaults["defaults.GenerateDefaults (MacPro6,1 D500/Wi-Fi/SMBIOS probe + /Users/Shared GUI:* overrides)"]
    Defaults --> ModeCheck{"utilities.check_cli_args() is None?"}
    ModeCheck -->|Yes| GUI["wx_gui/gui_entry.EntryPoint.start() -> MainFrame or --gui_patch / --gui_unpatch"]
    ModeCheck -->|No| WaitUnpack["Wait for unpack_thread (except --auto_patch)"]
    WaitUnpack --> CLI["support/arguments.arguments -> --build / --patch_sys_vol / --unpatch_sys_vol / --validate / --auto_patch / --cache_os / --prepare_for_update"]
```

### 1.2 EFI Builder Pipeline (`BuildOpenCore`)

```mermaid
flowchart TD
    Start["BuildOpenCore(model, constants)"] --> Base["_generate_base(): extract OpenCore-RELEASE/DEBUG.zip & copy payloads/Config/config.plist"]
    Base --> Rev["_set_revision(): set #Revision & 4D1FDA02 NVRAM OCLP-Version / OCLP-Model + Lilu.kext + -lilubetaall"]
    Rev --> Builders["Run 8 Builders in order: Firmware -> Wired -> Wireless -> GraphicsAudio -> Storage -> SMBIOS -> Security -> Miscellaneous"]
    Builders --> SMBIOSCheck{"allow_oc_everywhere False OR allow_native_spoofs True OR custom serials?"}
    SMBIOSCheck -->|Yes| SetSMBIOS["BuildSMBIOS.set_smbios(): Minimal/Moderate/Advanced/None + USB-Map, CPUFriendDataProvider, & AGPM-Override rewrites"]
    SMBIOSCheck -->|No| Cleanup
    SetSMBIOS --> Cleanup["BuildSupport.cleanup(): prune Enabled=False entries, unzip kexts/resources, strip unused plugins"]
    Cleanup --> Save["_save_config(): dump sorted EFI/OC/config.plist"]
    Save --> Sign["BuildSupport.sign_files(): run CreateVault sign.command if vault=True"]
    Validate["BuildSupport.validate_pathing(): verify all Kexts/Drivers/Tools + Info.plist executables"]
    Sign --> Validate
```

### 1.3 Root Volume Patching Pipeline (`PatchSysVolume`)

```mermaid
flowchart TD
    StartPatch["PatchSysVolume.start_patch()"] --> Detect["HardwarePatchsetDetection(constants): 3-pass hardware + validation checks"]
    Detect --> CanPatch{"can_patch == True?"}
    CanPatch -->|No| Err["Log detailed_errors() and abort"]
    CanPatch -->|Yes| MountDMG["PatcherSupportPkgMount.mount(): attach Universal-Binaries.dmg (+ DortaniaInternalResources.dmg if dev)"]
    MountDMG --> MountRoot["RootVolumeMount.mount(): mount APFS root at /System/Volumes/Update/mnt1"]
    MountRoot --> Sanity["_run_sanity_checks(): verify SystemVersion.plist ProductBuildVersion == detected_os_build"]
    Sanity --> Preflight["_preflight_checks(): resolve DynamicPatchset, disable WindowServer caching (AMD Legacy GCN), clean AuxKC, KernelDebugKitMerge"]
    Preflight --> Exec["_execute_patchset(): REMOVE_* -> OVERWRITE_*/MERGE_* (redirect to /Library/Extensions if AuxKC-only) -> EXECUTE"]
    Exec --> Receipt["_write_patchset(): write /System/Library/CoreServices/OpenCore-Legacy-Patcher.plist"]
    Receipt --> LaunchSvc["InstallAutomaticPatchingServices (frozen GUI app on Big Sur+ only)"]
    LaunchSvc --> Rebuild["RebuildKernelCache (BootSystemKernelCollections or AuxiliaryKernelCollection) + RSRRepair"]
    Rebuild --> Snap["APFSSnapshot.create_snapshot() (bless --create-snapshot) -> unmount root"]
```

---

## 2. Package & Module Reference

### 2.1 Entry Point & Core Constants

| Path | Key Classes / Symbols | Responsibility |
| :--- | :--- | :--- |
| `OpenCore-Patcher-GUI.command` | `__main__` -> `opencore_legacy_patcher.main()` | Unified launcher for GUI and CLI modes. |
| `opencore_legacy_patcher/__init__.py` | `main` | Re-exports `main` from `application_entry.py` (triggers eager GUI/macOS imports). |
| `opencore_legacy_patcher/application_entry.py` | `OpenCoreLegacyPatcher`, `main` | Initializes logging, OS/hardware probes, payload DMG mount thread, defaults, and GUI/CLI dispatch. |
| `opencore_legacy_patcher/constants.py` | `Constants` | Stores versions (`patcher_version="3.0.0"`, `opencore_version="1.0.6"`, `patcher_support_pkg_version="2.0.9"`), retained `MacPro6,1` payload/build paths, runtime flags, and `sbm_values`. |

### 2.2 `opencore_legacy_patcher/datasets/` (12 modules)

| File | Key Symbols | Responsibility |
| :--- | :--- | :--- |
| `os_data.py` | `os_data` (`IntEnum`), `os_conversion` | Darwin XNU major versions (`cheetah=4` .. `sequoia=24`, `tahoe=25`, `max_os=99`) and build string comparison (`find_largest_build`). |
| `model_array.py` | `SupportedSMBIOS` (`["MacPro6,1"]`), `MacPro` (`["MacPro6,1"]`) | Thinned target model lists referencing `MacPro6,1` only. |
| `smbios_data.py` | `smbios_dictionary` | Hardware definitions exclusively for `"MacPro6,1"` (Ivy Bridge, Monterey max, `AirportBrcmNIC`, `Legacy_GCN_7000`, `NVMe`) and `"MacPro7,1"` (spoof target, `SecureBootModel: "j160"`). |
| `pci_data.py` | `nvidia_ids`, `amd_ids`, `intel_ids`, `broadcom_ids`, `aquantia_ids`, `marvell_ids`, `syskonnect_ids`, `atheros_ids` | PCI vendor/device ID tables used by `device_probe.py` for GPU, Wi-Fi (`0x14E4:0x43A0`), and Ethernet (`0x14E4:0x1686`) classification. |
| `cpu_data.py` | `CPUGen` (`IntEnum`) | Intel CPU generations (`ivy_bridge=6`, `coffee_lake=11`, etc.). |
| `sip_data.py` | `system_integrity_protection` | CSR bit definitions (`0x1`..`0x800`) and root-patch profiles (`root_patch_sip_mojave`..`root_patch_sip_ventura`). |
| `amfi_data.py` | `AppleMobileFileIntegrity` (`IntEnum`) | Reversed AMFI boot-arg bitmask (`0x1`..`0x80`). |
| `bluetooth_data.py` | `bluetooth_data` (`IntEnum`) | Bluetooth controller generation enum (`BRCM20702_v2`, `UART`, etc.) referenced by `smbios_data.py`. |
| `usb_data.py` | `AppleIDs` | USB product IDs referenced by `device_probe.py`. |
| `usb_map_data.py` | `Missing_USB_Map` | Marks `"MacPro6,1"` as missing native USB port map starting at `os_data.ventura.value` (`22`). |
| `css_data.py` | `updater_css` | Inline CSS used in the wxHTML2 update/release-notes modal. |
| `example_data.py` | `MacPro` (`MacPro61_D500_Stock`, `MacPro61_D500_3rdParty_NVMe`) | Synthetic `device_probe.Computer` dumps for `MacPro6,1` Dual D500 used by `PatcherValidation._build_dumps()`. |

### 2.3 `opencore_legacy_patcher/detections/` (4 modules)

| File | Key Classes / Functions | Responsibility |
| :--- | :--- | :--- |
| `ioreg.py` | `IORegistryEntryCreateCFProperties`, `IOServiceGetMatchingServices`, etc. | `ctypes`/PyObjC bridge bindings to Apple's `IOKit.framework`. |
| `device_probe.py` | `Computer`, `PCIDevice`, `GPU` (`AMD`, etc.), `WirelessCard` (`Broadcom`), `EthernetController`, `NVMeController`, `CPU` | Probes live Mac via IORegistry (`IOPlatformExpertDevice`, `IOPCIDevice`, `GFX1`/`GFX2`), NVRAM (`4D1FDA02-...`), `sysctl`, `system_profiler`, and `/System/Library/CoreServices/OpenCore-Legacy-Patcher.plist`. |
| `os_probe.py` | `OSProbe` | Reads Darwin major/minor (`platform.uname()`), marketing version (`sw_vers`), and OS build (`/System/Library/CoreServices/SystemVersion.plist`, or Preboot Cryptexes plist when `rsr=True`). |
| `amfi_detect.py` | `AmfiConfigDetectLevel`, `AmfiConfigurationDetection` | Parses `boot-args` (`amfi=`, `amfi_*`) and `OCLP-Settings` (`-allow_amfi`) to classify AMFI enforcement level (`NO_CHECK=0` .. `ALLOW_ALL=3`). |

### 2.4 `opencore_legacy_patcher/efi_builder/` (11 modules)

| File | Key Class | Responsibility |
| :--- | :--- | :--- |
| `build.py` | `BuildOpenCore` | Orchestrates OpenCore extraction, template copy, 8 builders, SMBIOS application, cleanup, Vault signing, and validation. |
| `support.py` | `BuildSupport` | Config lookup/mutation (`enable_kext`, `get_kext_by_bundle_path`, `get_efi_binary_by_path`, `get_item_by_kv`), cleanup/unzipping, plugin pruning (`known_unused_plugins`: `AirPortBrcm4360_Injector.kext`, `AirPortBrcmNIC_Injector.kext`), and on-disk path/executable verification. |
| `firmware.py` | `BuildFirmware` | Ivy Bridge power management (`AppleIntelCPUPowerManagement*`, `CryptexFixup`), macOS 26 APFS EFI driver (`apfs_aligned.efi`), optional NVMe driver (`NvmExpressDxe.efi`), `OpenLegacyBoot.efi` unlinking, `CaseySJ - Fix PCI bus enumeration` (Ventura/Sonoma), VMM CPUID emulation, `ConnectDrivers`, and `WriteFlash`. |
| `networking/wired.py` | `BuildWiredNetworking` | Enables `ECM-Override.kext` and `CatalinaIntelI210Ethernet.kext` (`MinKernel = "23.0.0"`) for Sonoma+ DriverKit USB/Thunderbolt Ethernet compatibility. |
| `networking/wireless.py` | `BuildWirelessNetworking` | Broadcom BCM4360 (`AirportBrcmNIC`) stack (`IOSkywalkFamily`, `IO80211FamilyLegacy`, `AirPortBrcmNIC-Tahoe`, `AirportBrcmFixup`, `com.apple.iokit.IOSkywalkFamily` block, `brcmfx-country`, optional `-brcmfxwowl`). |
| `graphics_audio.py` | `BuildGraphicsAudio` | Dual AMD D500 `DeviceProperties` / boot-arg DRM properties (`shikigva`, `unfairgva`, `agdpmod=pikera`, `rebuild-device-tree`, `enable-gva-support`), `WhateverGreen`, optional `force_output_support`, and `AGPM-Override.kext` staging when spoofing SMBIOS. |
| `storage.py` | `BuildStorage` | PCIe storage `built-in: 1` `DeviceProperties`, 3rd-party NVMe ASPM L1 (`pci-aspm-default` / `-nvmefaspm`) + `NVMeFix.kext`, stock Apple S1X/S3X `IOS3XeFamily.kext`, and APFS TRIM timeout (`SetApfsTrimTimeout = 0`). |
| `smbios.py` | `BuildSMBIOS` | Board ID exemption vs SMC exemption (`SMC-Spoof`), ACPI USB renames, `-no_compat_check`, `None`/`Minimal`/`Moderate`/`Advanced` (`MacPro7,1`) spoofing, DataHub UEFI 1.2 fix, and post-spoof rewrites for `USB-Map*`, `CPUFriendDataProvider`, and `AGPM-Override`. |
| `security.py` | `BuildSecurity` | Lowered SIP (`csr-active-config` `03080000`, `ipc_control_port_options=0`, `AutoPkgInstaller`, FileVault broken-seal patch + `-allow_fv`, `RSRHelper` + `-nokcmismatchpanic`), LV/AMFI disabling (`amfi=0x80`, `-allow_amfi`, `CSLVFixup`), `SecureBootModel`, and `AMFIPass` (`Max OS Supported < sonoma`). |
| `misc.py` | `BuildMiscellaneous` | `FeatureUnlock`, `RestrictEvents` (`revblock=pcie`, `revpatch=sbvmm,f16c`), `BuildUSBMap`, `CPUFriend` + `CPUFriendDataProvider` (`PlatformPlugin/MacPro6,1`), `DebugEnhancer` + DEBUG OpenCore/kext flags, OpenCanopy GUI/picker/Vault, and UEFI drivers (`OpenRuntime`, `OpenCanopy`, `OpenLinuxBoot`, `ResetNvramEntry`). |
| `usb_map.py` | `BuildUSBMap` | Builds `USB-Map.kext` (for `< tahoe`) and `USB-Map-Tahoe.kext` (`MinKernel >= 25.0.0`, translating `UsbConnector`/`port` to `usb-port-type`/`usb-port-number`) from `payloads/Kexts/Plists/USBMaps/MacPro6,1.plist`. |

### 2.5 `opencore_legacy_patcher/sys_patch/`

| Path | Key Classes / Functions | Responsibility |
| :--- | :--- | :--- |
| `sys_patch.py` | `PatchSysVolume` | End-to-end root volume patch/unpatch workflow, preflight (`AMD Legacy GCN` WindowServer caching disable), file ops, receipt generation, and rebuild orchestration. |
| `sys_patch_helpers.py` | `SysPatchHelpers` | `generate_patchset_plist()`, `disable_window_server_caching()` (`chflags uchg` for `AMD Legacy GCN`), `install_rsr_repair_binary()`. |
| `mount/mount.py` | `RootVolumeMount` | Resolves root device identifier and mounts `/System/Volumes/Update/mnt1`. |
| `mount/snapshot.py` | `APFSSnapshot` | Calls `bless --create-snapshot` (handling x86 vs arm64/Rosetta flags) and `bless --last-sealed-snapshot`. |
| `kernelcache/rebuild.py` | `RebuildKernelCache` | Dispatches to `MKext`, `PrelinkedKernel`, `BootSystemKernelCollections`, or `AuxiliaryKernelCollection`. |
| `kernelcache/base/cache.py` | `BaseKernelCache` | Abstract base class defining `rebuild()`. |
| `kernelcache/kernel_collection/boot_system.py` | `BootSystemKernelCollections` | Runs `kmutil install` (Big Sur/Monterey) or `kmutil create --allow-missing-kdk` (Ventura+). |
| `kernelcache/kernel_collection/auxiliary.py` | `AuxiliaryKernelCollection` | Rebuilds `aux` KC and deletes `/private/var/db/SystemPolicyConfiguration/KextPolicy*` after killing `syspolicyd` and `kernelmanagerd`. |
| `kernelcache/kernel_collection/support.py` | `KernelCacheSupport` | Checks AuxKC approval (`check_kexts_needs_authentication`), rewrites `/S*/L*/E*` kexts to `/Library/Extensions` with `OSBundleRequired = "Auxiliary"` (`add_auxkc_support`), cleans stale kexts (`clean_auxiliary_kc`). |
| `kernelcache/prelinked/prelinked.py` | `PrelinkedKernel` | Legacy prelinked kernel invalidation helper. |
| `kernelcache/mkext/mkext.py` | `MKext` | Legacy MKext invalidation helper. |
| `utilities/files.py` | `install_new_file`, `remove_file`, `fix_permissions` | Copies or `rsync`-merges files/bundles and enforces `chmod 755` / `chown root:wheel`. |
| `utilities/dmg_mount.py` | `PatcherSupportPkgMount` | Attaches `Universal-Binaries.dmg` (`-passphrase password`, shadow overlay) and optional `DortaniaInternalResources.dmg` when `~/.dortania_developer` exists. |
| `utilities/kdk_merge.py` | `KernelDebugKitMerge` | Ensures matching KDK is downloaded/installed and `rsync`s KDK `/System/Library/Extensions/` into mounted root. |
| `auto_patcher/install.py` | `InstallAutomaticPatchingServices` | Installs LaunchAgent/Daemons into `/Library/LaunchAgents` and `/Library/LaunchDaemons` (skipped when running from source). |
| `auto_patcher/start.py` | `StartAutomaticPatching` | Checks OCLP updates, intact APFS seal (`check_seal`), and required patches; prompts user to re-apply patches after macOS updates. |
| `patchsets/` | `PatchType`, `DynamicPatchset`, `BaseHardware`, `BaseSharedPatchSet`, `HardwarePatchsetDetection` | Patchset taxonomy, detection, and validation rules for `MacPro6,1` (see Section 4). |

### 2.6 `opencore_legacy_patcher/support/` (18 modules)

| File | Key Symbols | Responsibility |
| :--- | :--- | :--- |
| `arguments.py` | `arguments` | Dispatches CLI flags (`--build`, `--patch_sys_vol`, `--unpatch_sys_vol`, `--auto_patch`, `--prepare_for_update`, `--cache_os`, `--validate`). |
| `defaults.py` | `GenerateDefaults` | Resets `Constants`, probes NVRAM, D500 GPU (`Legacy_GCN_7000`), BCM4360 Wi-Fi (`AirportBrcmNIC`), SMBIOS (`MacPro6,1` -> `MacPro7,1`), and AMFIPass; applies type-checked `GUI:*` overrides from global settings. |
| `global_settings.py` | `GlobalEnviromentSettings` | Reads/writes `/Users/Shared/.com.dortania.opencore-legacy-patcher.plist` (migrates legacy `~/Library/Preferences` plist). |
| `utilities.py` | `check_cli_args`, `csr_decode`, `get_nvram`, `check_kext_loaded`, `check_seal`, `fetch_staged_update`, `block_os_updaters`, `string_to_hex`, etc. | Shared macOS CLI/system utilities and trimmed `argparse` definition. |
| `subprocess_wrapper.py` | `PrivilegedHelperErrorCodes`, `run`, `run_as_root`, `verify`, `run_and_verify`, `run_as_root_and_verify`, `log` | Subprocess helpers and wrapper around `com.dortania.opencore-legacy-patcher.privileged-helper`. |
| `reroute_payloads.py` | `RoutePayloadDiskImage` | When running as a frozen binary, mounts `payloads.dmg` with a temporary shadow file and redirects `constants.current_path` and `constants.payload_path`. |
| `install.py` | `disk_installation` | Enumerates disks with FAT32/EFI partitions (`diskutil`), mounts ESP, copies built `EFI/`, adds drive `.VolumeIcon.icns`, writes `.contentDetails` / `.disk_label` bootpicker labels, and blesses EFI. |
| `generate_smbios.py` | `set_smbios_model_spoof`, `generate_fw_features`, `find_model_off_board`, `find_board_off_model` | Maps `MacPro*` to `"MacPro7,1"`, updates `FirmwareFeatures` APFS/LargeBaseSystem bits, resolves Board IDs. |
| `validation.py` | `PatcherValidation` | CI validation harness (`--validate`) running `BuildOpenCore` + `ocvalidate` on `MacPro6,1` & 2 D500 fixtures across default, flipped `DEBUG`+`Minimal`, and `Moderate` passes, plus `Universal-Binaries.dmg` root-patch checks for Darwin 22–25. |
| `kdk_handler.py` | `KernelDebugKitObject`, `KernelDebugKitUtilities` | Queries `dortania.github.io/KdkSupportPkg/manifest.json`, matches build/closest KDK, validates checksum, installs/cleans `/Library/Developer/KDKs`. |
| `metallib_handler.py` | `MetalLibraryObject` | Queries `dortania.github.io/MetallibSupportPkg/manifest.json` and installs/resolves `/Library/Application Support/Dortania/MetallibSupportPkg`. |
| `macos_installer_handler.py` | `InstallerCreation`, `LocalInstallerCatalog` | Discovers local `/Applications/Install macOS*.app`, runs `InstallAssistant.pkg`, generates `Installer.sh` (`diskutil` + `createinstallmedia` + icon). |
| `network_handler.py` | `DownloadStatus`, `NetworkUtilities`, `DownloadObject` | HTTP client and threaded/resume-capable downloader with bandwidth/ETA tracking. |
| `integrity_verification.py` | `ChunklistStatus`, `ChunklistVerification` | Verifies Apple `InstallAssistant.pkg` via `.chunklist` / `.integrityDataV1`. |
| `updates.py` | `CheckBinaryUpdates` | Checks GitHub Releases API for newer OCLP versions (skipped for `special_build` / prereleases). |
| `commit_info.py` | `ParseCommitInfo` | Extracts `Github` branch/commit URL/date from `Info.plist` when compiled, or `"Running from source"` otherwise. |
| `logging_handler.py` | `InitializeLoggingSupport` | Configures dual stream + rolling file logging under `~/Library/Logs/Dortania/`. |
| `analytics_handler.py` | `Analytics` | Optional anonymous crash/analytics client (`SITE_KEY` / `ANALYTICS_SERVER` populated only during CI builds). |

### 2.7 `sucatalog/`, `volume/`, `wx_gui/`, `ci_tooling/`, & `payloads/`

- **`opencore_legacy_patcher/sucatalog/`**:
  - `constants.py`: `SeedType` (`DeveloperSeed`, `PublicSeed`, `CustomerSeed`, `PublicRelease`), `CatalogVersion` (`TAHOE="26"` down to `TIGER=""`), `CatalogExtension`.
  - `url.py` (`CatalogURL`), `products.py` (`CatalogProducts`), `products_appledb.py` (`AppleDBProducts`).
- **`opencore_legacy_patcher/volume/`**:
  - `properties.py` (`PathAttributes`): `ctypes` calls to `/usr/lib/libc.dylib` `getattrlist` to query mount points and `VOL_CAP_INT_CLONE`.
  - `copy.py`: `can_copy_on_write()`, `generate_copy_arguments()` (prepends `-c` and/or `-R` for `/bin/cp`).
- **`opencore_legacy_patcher/wx_gui/`**:
  - `gui_entry.py`: `SupportedEntryPoints` (`MAIN_MENU`, `BUILD_OC`, `INSTALL_OC`, `SYS_PATCH`, `UPDATE_APP`, `OS_CACHE`) and `EntryPoint`.
  - Frames & helpers: `gui_main_menu.py` (`MainFrame`), `gui_build.py` (`BuildFrame`), `gui_install_oc.py` (`InstallOCFrame`), `gui_sys_patch_display.py` (`SysPatchDisplayFrame`), `gui_sys_patch_start.py` (`SysPatchStartFrame`), `gui_macos_installer_download.py` (`macOSInstallerDownloadFrame`), `gui_macos_installer_flash.py` (`macOSInstallerFlashFrame`), `gui_settings.py` (`SettingsFrame` — thinned to `MacPro6,1`-relevant toggles, removing non-applicable FireWire/XHCI/Thunderbolt/GMUX/AppleALC/SATA/iMac-GPU/TeraScale options), `gui_download.py` (`DownloadFrame`), `gui_update.py` (`UpdateFrame`), `gui_cache_os_update.py` (`OSUpdateFrame`), `gui_about.py` (`AboutFrame`), `gui_help.py` (`HelpFrame`), `gui_support.py` (`GenerateMenubar`, `PayloadMount`, `CheckProperties`, `ThreadHandler`, `RestartHost`, font helpers), and `credits.html`.
- **`ci_tooling/`**:
  - `build_modules/`: `disk_images.py` (`GenerateDiskImages`), `application.py` (`GenerateApplication`), `package.py` (`GeneratePackage`), `package_scripts.py` (`ZSHFunctions`, `GenerateScripts`), `sign_notarize.py` (`SignAndNotarize`).
  - `ci_tooling/entitlements/entitlements.plist`, `ci_tooling/pkg_assets/`, `ci_tooling/installer_backups/macOS_Installer_Backup.command`, `ci_tooling/privileged_helper_tool/` (`main.m`, `Makefile`, `install.sh`, `README.md`, binary `com.dortania.opencore-legacy-patcher.privileged-helper`).
- **`payloads/`** (~56 MB):
  - `Config/config.plist` (master template: **27** `Kernel->Add`, **6** `Kernel->Patch`, **1** `Kernel->Block`, **1** `Booter->Patch`, **0** `ACPI->Add`, **3** `ACPI->Patch`, **6** `UEFI->Drivers`, **2** `Misc->Tools`).
  - `OpenCore/`: `OpenCore-{RELEASE,DEBUG}.zip`, `Update-OpenCore.command`, Mach-O tools (`ocvalidate`, `macserial`, `disklabel`).
  - `Kexts/`:
    - `Acidanthera/`: `AirportBrcmFixup`, `AMFIPass` (`RELEASE`-only), `AutoPkgInstaller`, `CPUFriend`, `CryptexFixup`, `CSLVFixup`, `DebugEnhancer`, `FeatureUnlock`, `Lilu`, `NVMeFix`, `RestrictEvents`, `RSRHelper`, `WhateverGreen` (all Acidanthera kexts except `AMFIPass`/`CSLVFixup` include `-RELEASE` and `-DEBUG` zips).
    - `Ethernet/`: `CatalinaIntelI210Ethernet-v1.0.0.zip`.
    - `Misc/`: `AppleIntelCPUPowerManagement-v1.0.0.zip`, `AppleIntelCPUPowerManagementClient-v1.0.0.zip`, `ECM-Override-v1.0.0.zip`, `IOS3XeFamily-v1.0.0.zip`, `SMC-Spoof-v1.0.0.zip`.
    - `Plists/`: `AppleGraphicsPowerManagement/Info.plist` (trimmed to `"MacPro6,1"` only), `PlatformPlugin/MacPro6,1/`, `USBMaps/MacPro6,1.plist`, `USB-Map.kext/`.
    - `Wifi/`: `AirPortBrcmNIC-Tahoe-v1.0.0.zip`, `IO80211FamilyLegacy-v1.0.0.zip`, `IOSkywalkFamily-v1.2.0.zip`.
    - `Update-Kexts.command` (trimmed of unused `BlueToolFixup` and `WhateverGreen-Navi` logic).
  - `Drivers/`: `apfs_aligned.efi`, `NvmExpressDxe.efi`.
  - `Icon/`: `AppIcons/*.icns`, `AppIcons/Assets.car`, `DriveIcons/`, `Resources.zip` (OpenCanopy).
  - `Launch Services/`: 4 `.plist` templates (`auto-patch`, `macos-update`, `os-caching`, `rsr-monitor`).
  - `Tools/`: `CreateVault/` (`create_vault.sh`, `sign.command`, `RsaTool`, `openssl`, `strings`), `RSRRepair`.

---

## 3. EFI Builder Deep Dive

### 3.1 Master `config.plist` Contract & `BuildSupport`
`BuildOpenCore._generate_base()` copies `payloads/Config/config.plist` and extracts `OpenCore-{RELEASE,DEBUG}.zip` into `Build-Folder/OpenCore-Build/`. Builders **do not synthesize** top-level `Kernel->Add`, `Kernel->Patch`, `Kernel->Block`, `Booter->Patch`, `ACPI->Patch`, or `UEFI->Drivers` schema dicts from scratch; they call:
- `BuildSupport.enable_kext(kext_name, version, kext_path)` — copies zip/kext into `EFI/OC/Kexts` and flips `Enabled = True` on the matching `Kernel->Add` dict. Raises `IndexError` if missing from `payloads/Config/config.plist`.
- `BuildSupport.get_kext_by_bundle_path(...)` / `get_efi_binary_by_path(...)` / `get_item_by_kv(...)` — mutates nested plugins (`IO80211FamilyLegacy.kext/Contents/PlugIns/AirPortBrcmNIC.kext`), `MinKernel`/`MaxKernel`, or kernel/booter/ACPI patches in place.
- `BuildSupport.cleanup()`:
  1. Removes every entry with `Enabled == False` across `ACPI` (`Add`/`Delete`/`Patch`), `Booter` (`Patch`), `Kernel` (`Add`/`Block`/`Force`/`Patch`), `Misc` (`Tools`), and `UEFI` (`Drivers`).
  2. Extracts all `.zip` kexts under `EFI/OC/Kexts` and `Resources.zip` under `EFI/OC`, removing `.zip` and `__MACOSX`.
  3. Strips any `.kext/Contents/PlugIns/*.kext` bundle not enabled in `Kernel->Add`. **Raises an exception if an unknown disabled plugin is found** unless it is listed in `known_unused_plugins` (`AirPortBrcm4360_Injector.kext`, `AirPortBrcmNIC_Injector.kext`).
- `BuildSupport.validate_pathing()` verifies every referenced Kext bundle + `ExecutablePath` + `PlistPath`, Tool, and Driver exists on disk, no extra `.efi` tools/drivers remain on disk, and every `.kext` `Info.plist` `CFBundleExecutable` exists (`_validate_malformed_kexts`). Note that `OpenCore-RELEASE.zip` and `OpenCore-DEBUG.zip` still contain `OpenLegacyBoot.efi`; `BuildFirmware._firmware_driver_handling()` unlinks it to satisfy `validate_pathing()`.

### 3.2 Key NVRAM GUIDs

| GUID | Variables Set by OCLP | Variables Read by OCLP / OpenCore |
| :--- | :--- | :--- |
| `7C436110-AB2A-4BBB-A880-FE41995C9F82` (`APPLE_BOOT_VARIABLE_GUID`) | `boot-args` (`-lilubetaall`, `-no_compat_check`, `-v`, `-liludbgall liludump=90`, `ipc_control_port_options=0`, `-nokcmismatchpanic`, `amfi=0x80`, `-brcmfxwowl`, `shikigva=128 unfairgva=1 -wegtree`, `-nvmefaspm`, plus optional `fu_arguments`), `csr-active-config` (`03080000` when SIP lowered), `run-efi-updater="No"`. | `boot-args`, `csr-active-config`. |
| `4D1FDA02-38C7-4A6A-9CC6-4BCCA8B30102` (`OC_VENDOR_VARIABLE_GUID`) | `OCLP-Version`, `OCLP-Model`, `OCLP-Settings` (`-allow_fv`, `-allow_amfi`), `OCLP-Spoofed-SN`, `OCLP-Spoofed-MLB`, `revblock` (`pcie`), `revpatch` (`sbvmm`, `f16c`, `none`). | `oem-product` (`real_model`), `oem-board` (`real_board_id`), `OCLP-Model`, `OCLP-Version`, `opencore-version`, `boot-path`, `OCLP-Settings`, `OCLP-Spoofed-SN`, `OCLP-Spoofed-MLB`. |

### 3.3 SMBIOS Spoofing, USB Maps, Security & Boot Drivers

- **SMBIOS Levels** (`BuildSMBIOS` in `opencore_legacy_patcher/efi_builder/smbios.py`):
  - `None` (default on `MacPro6,1`): enables Booter `Skip Board ID check` (`HW_BID` -> `OC_BID`) and `RestrictEvents` `revpatch=sbvmm,f16c`. Sets `DataHub -> BoardProduct = Mac-F60DEB81FF30ACF6` + `UpdateDataHub = True` to prevent a Monterey Lilu Board ID race without breaking hibernation (`UEFI -> ProtocolOverrides -> DataHub` stays `False`).
  - `Minimal`, `Moderate`, `Advanced`: enable `AppleSMC` kernel patch + `SMC-Spoof.kext` instead of Board ID exemption, inject `FirmwareFeatures` (APFS + `FW_FEATURE_SUPPORTS_LARGE_BASESYSTEM` bits) or spoof to `MacPro7,1` (`Moderate` keeps stock serials; `Advanced` invokes `payloads/OpenCore/macserial`), and enable `AGPM-Override.kext` (mapping `MacPro6,1` -> target Board ID) + `CPUFriendDataProvider.kext` (`PlatformPlugin/MacPro6,1`). `Moderate` and `Advanced` also enable ACPI USB controller renames (`XHC1->SHC1`, `EHC1->EH01`, `EHC2->EH02`) and update `USB-Map*.kext` personalities to `MacPro7,1`.
- **Dual USB Maps (`opencore_legacy_patcher/efi_builder/usb_map.py`)**: For `MacPro6,1` (`os_data.ventura.value` in `usb_map_data.Missing_USB_Map`, or earlier when `Moderate`/`Advanced` spoofing is active), `BuildUSBMap` builds `USB-Map.kext` (`< tahoe`) and `USB-Map-Tahoe.kext` (`MinKernel >= 25.0.0`, mapping `UsbConnector` -> `usb-port-type` and `port` -> `usb-port-number`) from `payloads/Kexts/Plists/USBMaps/MacPro6,1.plist`.
- **Security & macOS 26 Drivers (`opencore_legacy_patcher/efi_builder/security.py`, `opencore_legacy_patcher/efi_builder/firmware.py`)**:
  - `AMFIPass.kext` is enabled (`MacPro6,1` `Max OS Supported < sonoma`); `AutoPkgInstaller.kext` (in GUI builds) + `RSRHelper.kext` + `-nokcmismatchpanic` + broken-seal FileVault patch (`-allow_fv`) are added when SIP is lowered; `CSLVFixup.kext` + Library Validation kernel patches are added when `disable_cs_lv=True`.
  - `BuildFirmware._firmware_driver_handling()` always enables `apfs_aligned.efi` (with `EnableJumpstart = False`) to replace macOS 26's broken FileVault 2 APFS EFI driver, and optionally enables `NvmExpressDxe.efi` when `nvme_boot=True`.

---

## 4. Root Volume Patching & Patchset Architecture

### 4.1 Patchset Class Hierarchy & `PatchType`
All patchsets derive from `BasePatchset` (`opencore_legacy_patcher/sys_patch/patchsets/base.py`):
- **`BaseHardware`** (`opencore_legacy_patcher/sys_patch/patchsets/hardware/base.py`): hardware detection (`present()`, `native_os()`), metadata (`name()`, `hardware_variant()`, `hardware_variant_graphics_subclass()`, `required_amfi_level()`, `required_system_integrity_protection_configurations()`, `requires_kernel_debug_kit()`, `requires_metallib_support_pkg()`, `requires_unpatch()`), and `patches()`.
- **`BaseSharedPatchSet`** (`opencore_legacy_patcher/sys_patch/patchsets/shared_patches/base.py`): OS-version-gated shared bundles composed by hardware patchsets.

`PatchType` operations (`sys_patch/patchsets/base.py`):
- `OVERWRITE_SYSTEM_VOLUME` / `OVERWRITE_DATA_VOLUME`: removes existing file/bundle and copies replacement (`generate_copy_arguments`). Must **not** target `.framework` bundles (enforced by `PatcherValidation`).
- `MERGE_SYSTEM_VOLUME` / `MERGE_DATA_VOLUME`: merges via `rsync -r -i -a`. Must target `.framework` bundles unless exempted in `patch_type_merge_exempt` (`["MechanismPlugins", "ModulePlugins"]` in `support/validation.py`).
- `REMOVE_SYSTEM_VOLUME` / `REMOVE_DATA_VOLUME`: deletes target files/dirs.
- `EXECUTE`: runs post-install commands (`True` = `run_as_root_and_verify`, `False` = `run_and_verify`).

### 4.2 Registered Hardware Patchsets (`HardwarePatchsetDetection._hardware_variants` — 3 total)

| Patchset Class | Module (`opencore_legacy_patcher/sys_patch/patchsets/hardware/...`) | Variant | Graphics Subclass | KDK Required | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `AMDLegacyGCN` | `graphics/amd_legacy_gcn.py` | Graphics | `METAL_31001_GRAPHICS` | `>= ventura` | Covers Dual FirePro D500 (`Legacy_GCN_7000`, `0x1002:0x679E`); skipped when `rosetta_active=True`. Uses `12.5` / `12.5-24` / `12.5-25` bronze bundles + `AMDOpenCL`, `MontereyGVA`, `MontereyOpenCL`, and `TahoeGraphics`. |
| `ModernWireless` | `networking/modern_wireless.py` | Networking | `N/A` | `False` | Covers Broadcom BCM4360 (`AirportBrcmNIC`) on Sonoma+; implements `requires_unpatch()` across OS/OCLP changes. |
| `ModernAudio` | `misc/modern_audio.py` | Misc | `N/A` | `>= tahoe` | Restores `AppleHDA.kext` (`26.0 Beta 1`) on macOS 26 Tahoe when `SecureBootModel is None`. |

### 4.3 Shared Patchsets (`opencore_legacy_patcher/sys_patch/patchsets/shared_patches/` — 4 total)
- `AMDOpenCL` (`amd_opencl.py`): AMD OpenCL/compiler compatibility on non-AVX2 CPUs (`MacPro6,1` Ivy Bridge Xeon E5 v2).
- `MontereyGVA` (`monterey_gva.py`): AppleGVA video decode framework shims/downgrades (includes `revert_patches()`).
- `MontereyOpenCL` (`monterey_opencl.py`): OpenCL framework/extension compatibility.
- `TahoeGraphics` (`tahoe_graphics.py`): Replaces `RenderBox.framework` `default.metallib` on Darwin 25+.

### 4.4 Detection, Validation, KernelCache & Snapshot Mechanics
1. **3-Pass Detection** (`HardwarePatchsetDetection._detect()` in `opencore_legacy_patcher/sys_patch/patchsets/detect.py`):
   - **Pass 1**: Instantiates `AMDLegacyGCN`, `ModernWireless`, and `ModernAudio`, filters `present()` and `not native_os()` (bypassed when `validation=True`), then runs `_strip_incompatible_hardware()`.
   - **Pass 2**: Aggregates SIP flags, KDK flags, and highest AMFI requirement (overridden to `NO_CHECK` if `com.dhinakg.AMFIPass >= 1.2.1` is loaded). Checks blockers (`HardwarePatchsetValidation`: unsupported OS, network missing, FileVault without `-allow_fv`, SIP enabled, SecureBootModel enabled, AMFI enabled, repatching needing snapshot revert). If offline and `ModernWireless` can be applied (`_handle_missing_network_connection()`), non-networking patches are stripped so Wi-Fi can still be restored offline.
   - **Pass 3**: Merges `item.patches()` for surviving items.
2. **KernelCache & KDK Strategy** (`opencore_legacy_patcher/sys_patch/kernelcache/rebuild.py` & `opencore_legacy_patcher/sys_patch/utilities/kdk_merge.py`):
   - **Darwin 22+ (Ventura–Tahoe)**:
     - If `KERNEL_DEBUG_KIT_REQUIRED == True` (always true for `AMDLegacyGCN` and `ModernAudio`): `KernelDebugKitMerge` installs/merges KDK `System/Library/Extensions` into `/System/Volumes/Update/mnt1`, rebuilds `BootSystemKernelCollections` via `kmutil create --allow-missing-kdk`, and installs `RSRRepair`.
     - If `skip_root_kmutil_requirement == True` (`ModernWireless`-only fallback): `KernelCacheSupport.add_auxkc_support()` redirects `/System/Library/Extensions/*.kext` to `/Library/Extensions` with `OSBundleRequired = "Auxiliary"`, and `AuxiliaryKernelCollection` runs `kmutil create --allow-missing-kdk --new aux`, kills `syspolicyd`/`kernelmanagerd`, and deletes `/private/var/db/SystemPolicyConfiguration/KextPolicy*`.
3. **Launch Services**: Frozen GUI builds on Big Sur+ install up to 4 plists from `payloads/Launch Services/`: `auto-patch` (`/Library/LaunchAgents`), `macos-update` (`/Library/LaunchDaemons`, watches `Update.plist`), `os-caching` (watches `Preflight.plist`), and `rsr-monitor` (watches Preboot Cryptex `OS.dmg` when `/Library/Extensions` holds `GPUCompanionBundles` kexts).

---

## 5. `MacPro6,1` Hardware & Subsystem Map

### 5.1 SMBIOS Matrix (`opencore_legacy_patcher/datasets/smbios_data.py` & `model_array.py`)

| Model | Board ID | CPU Gen (`CPUGen`) | Max Native OS | `SupportedSMBIOS` | `model_array.MacPro` | Key Traits |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `MacPro6,1` | `Mac-F60DEB81FF30ACF6` | `ivy_bridge` (6) | Monterey (21) | **Yes** | **Yes** | Late 2013 cylinder; Dual FirePro D500 (`0x1002:0x679E`, `Legacy_GCN_7000`), Broadcom BCM4360 (`AirportBrcmNIC`), Dual Broadcom BCM57762 (`0x14E4:0x1686`), PCIe NVMe (`IOS3XeFamily` stock or 3rd-party NVMe). |
| `MacPro7,1` | `Mac-27AD2F918AE68F61` | `coffee_lake` (11) | `max_os` (99) | No (spoof target) | No | Used when `serial_settings` is `Minimal` / `Moderate` / `Advanced`; provides `Board ID` target for `AGPM-Override.kext`, `USB-Map*.kext`, and `PlatformInfo`. |

### 5.2 Exact `MacPro6,1` Code Paths Across Subsystems
- **GPU & AGPM (`opencore_legacy_patcher/efi_builder/graphics_audio.py`)**:
  - Injects `WhateverGreen.kext` + per-D500 `DeviceProperties` (`shikigva=128`, `unfairgva=1`, `rebuild-device-tree=1`, `agdpmod=pikera`, `enable-gva-support=1`) on live builds or boot-args on prebuilts.
  - Copies `payloads/Kexts/Plists/AppleGraphicsPowerManagement/Info.plist` (`MacPro6,1` only) to `AGPM-Override.kext` whenever `serial_settings != "None"`; `smbios.py` rewrites key `MacPro6,1` -> `self.spoofed_board`.
- **CPU, Firmware & PCIe (`opencore_legacy_patcher/efi_builder/firmware.py`)**:
  - Injects `AppleIntelCPUPowerManagement.kext` + `AppleIntelCPUPowerManagementClient.kext` and `CryptexFixup.kext` (`ivy_bridge`).
  - Always enables `apfs_aligned.efi` (`EnableJumpstart = False`) for Tahoe FileVault 2 and optionally `NvmExpressDxe.efi` when `nvme_boot=True`.
  - Enables `CaseySJ - Fix PCI bus enumeration (Ventura)` and `Fix PCI bus enumeration (Sonoma)` kernel patches for `MacPro6,1`.
  - Unlinks `OpenLegacyBoot.efi` after unzipping `OpenCore-{RELEASE,DEBUG}.zip`.
- **Storage (`opencore_legacy_patcher/efi_builder/storage.py`)**:
  - On-model builds inject `{"built-in": 1}` on every probed storage controller `pci_path`.
  - On-model builds add `NVMeFix.kext` + `pci-aspm-default` (L1, or `-nvmefaspm` fallback) for 3rd-party NVMe SSDs (`allow_nvme_fixing=True`), and `IOS3XeFamily.kext` when Apple S1X/S3X (`0x106B:0x2001`/`0x2003`) is present; prebuilt builds enable `IOS3XeFamily.kext`.
- **Networking (`opencore_legacy_patcher/efi_builder/networking/wired.py` & `wireless.py`)**:
  - Wired unconditionally enables `ECM-Override.kext` and `CatalinaIntelI210Ethernet.kext` (`MinKernel = "23.0.0"`) for Sonoma+ USB/Thunderbolt Ethernet compatibility.
  - Wireless enables `IOSkywalkFamily.kext`, `IO80211FamilyLegacy.kext`, `AirPortBrcmNIC.kext` plugin, `AirPortBrcmNIC-Tahoe.kext`, `IOSkywalkFamily` kernel block, `AirportBrcmFixup.kext` (+ `brcmfx-country` / `-brcmfxwowl`), matching BCM4360 (`AirportBrcmNIC`).
- **Misc (`opencore_legacy_patcher/efi_builder/misc.py`)**:
  - Enables `RestrictEvents.kext` (`revblock=pcie` for `MacPro6,1`; `revpatch=sbvmm,f16c`), optional `FeatureUnlock.kext`, optional `CPUFriend.kext` + `CPUFriendDataProvider.kext` (`payloads/Kexts/Plists/PlatformPlugin/MacPro6,1`), dual `USB-Map*.kext`, and `DebugEnhancer.kext` / `-v` / OpenCore DEBUG flags.
- **Root Graphics, Wi-Fi & Audio (`opencore_legacy_patcher/sys_patch/patchsets/hardware/`)**:
  - Ventura–Tahoe: `AMDLegacyGCN` (D500 `Legacy_GCN_7000`, requires KDK and `chflags uchg` WindowServer caching disable).
  - Sonoma–Tahoe: `ModernWireless` (BCM4360 `AirportBrcmNIC`).
  - Tahoe (Darwin 25): `ModernAudio` (`AppleHDA.kext` 26.0 Beta 1, requires KDK).
- **CI Hardware Dumps (`opencore_legacy_patcher/datasets/example_data.py` & `opencore_legacy_patcher/support/validation.py`)**:
  - 2 fixtures validated on every run: `MacPro61_D500_Stock` (Dual D500 + Apple NVMe + BCM4360 + BCM57762) and `MacPro61_D500_3rdParty_NVMe` (Dual D500 + WD Black NVMe + BCM4360 + BCM57762).

---

## 6. Build, Packaging, Privileged Helper & CI/CD

### 6.1 Build Suite (`Build-Project.command` & `ci_tooling/build_modules/`)
Running `Build-Project.command` executes three stages (controllable individually via `--run-as-individual-steps`):
1. **`--prepare-assets` (`disk_images.py`)**: cleans non-whitelisted folders in `payloads/` (`Config`, `Drivers`, `Icon`, `Kexts`, `OpenCore`, `Tools`, `Launch Services`), packages `payloads/` into a UDZO encrypted DMG (`payloads.dmg`, passphrase `"password"`), and downloads `Universal-Binaries.dmg` for `patcher_support_pkg_version` (`2.0.9`). *Why encrypted DMGs?* Apple's notarization rejects `.app` bundles containing raw unsigned `.kext` binaries; encrypting them inside DMGs avoids notarization failures and allows shadow-file mounting at runtime.
2. **`--prepare-application` (`application.py` & `sign_notarize.py`)**: signs/notarizes the privileged helper, optionally injects `SITE_KEY`/`ANALYTICS_SERVER` into `support/analytics_handler.py` (and restores them right after), runs PyInstaller on `OpenCore-Patcher-GUI.spec` (`universal2`, `LSMinimumSystemVersion=10.10.0`), binary-patches Mach-O `LC_VERSION_MIN_MACOSX` (`10.13` -> `10.10`), binary-patches `LC_BUILD_VERSION` to macOS 26 SDK (`\x00\x00\x1A\x00`) on non-tag builds to enable Liquid Glass UI, embeds `Github` metadata in `Info.plist`, copies `AppIcons/*.icns` + `Assets.car`, and signs/notarizes `dist/OpenCore-Patcher.app` with `ci_tooling/entitlements/entitlements.plist`.
3. **`--prepare-package` (`package.py`, `package_scripts.py`)**: builds and signs/notarizes three distribution PKGs:
   - `OpenCore-Patcher.pkg` (installs `.app` to `/Library/Application Support/Dortania/`, privileged helper to `/Library/PrivilegedHelperTools/`, creates `/Applications` alias, enables SetUID bit).
   - `OpenCore-Patcher-Uninstaller.pkg`.
   - `AutoPkg-Assets.pkg` (includes `com.dortania.opencore-legacy-patcher.auto-patch.plist` LaunchAgent for automated updates).

### 6.2 Privileged Helper Tool (`ci_tooling/privileged_helper_tool/main.m`)
- SetUID root wrapper used by `subprocess_wrapper.run_as_root()`.
- Verifies SUID bit (`161`/`162`), locates parent process via `proc_pidpath()`, reads code signatures via `SecCodeCopySigningInformation`, and in non-`DEBUG` builds rejects callers unless both binary and parent share Team ID `S74BDJXQMD` (`166`) and identical certificate arrays (`167`).
- Error codes `160`–`170` map directly to `PrivilegedHelperErrorCodes` in `opencore_legacy_patcher/support/subprocess_wrapper.py`.
- Invokes `NSTask` directly at `argv[1]` (`fileExistsAtPath:`), so commands **must** use absolute paths (no shell or `PATH` resolution).

### 6.3 GitHub Actions Workflows (`.github/workflows/`)
- `.github/workflows/validate.yml`: runs `OpenCore-Patcher-GUI.command --validate` on `dortania` self-hosted `x86_64_monterey` runner (Python 3.11).
- `.github/workflows/validate-external.yml`: runs `--validate` on `macos-latest` (Python 3.10 + `requirements.txt`) for forks (`github.repository_owner != 'dortania'`).
- `.github/workflows/build-app-wxpython.yml`: runs the 3 `Build-Project.command` stages on `dortania`'s runner, uploads artifacts, and attaches PKGs to GitHub Releases.

---

## 7. Modification Playbooks (Checklists for Future Agents)

### 7.1 Adding or Updating an EFI Kext / Driver
1. Add the `.zip` (for kexts) or `.efi` (for drivers) under `payloads/Kexts/...` or `payloads/Drivers/...`.
2. Add or update the version string and `@property` path in `opencore_legacy_patcher/constants.py` (keep `-RELEASE`/`-DEBUG` naming consistent unless release-only).
3. Register the bundle/driver entry in `payloads/Config/config.plist` (`Kernel->Add` or `UEFI->Drivers`, usually `Enabled: False` unless always active) including any nested `Contents/PlugIns/*.kext` entries.
4. Enable it conditionally in the appropriate `opencore_legacy_patcher/efi_builder/*.py` module (updating **both** on-model and prebuilt fallback paths if applicable).
5. If the kext archive ships nested plugins that are only conditionally enabled, add any intentionally unused plugins to `known_unused_plugins` in `opencore_legacy_patcher/efi_builder/support.py`.
6. Verify with `python3 OpenCore-Patcher-GUI.command --validate` on macOS (or compile/plist/mock checks on Linux).

### 7.2 Adding or Updating a Root-Volume Patchset
1. Create or edit a `BaseHardware` subclass in `opencore_legacy_patcher/sys_patch/patchsets/hardware/` (or a `BaseSharedPatchSet` in `opencore_legacy_patcher/sys_patch/patchsets/shared_patches/`).
2. If adding a new hardware class, import and register it in `HardwarePatchsetDetection._hardware_variants` in `opencore_legacy_patcher/sys_patch/patchsets/detect.py`.
3. Double-check `PatchType` compliance: use `MERGE_SYSTEM_VOLUME` (not `OVERWRITE_*`) for `.framework` directories, and `OVERWRITE_SYSTEM_VOLUME` for `.kext`/`.bundle`/files.
4. Verify `requires_kernel_debug_kit()` and `required_system_integrity_protection_configurations()` accurately reflect whether `/System/Library/Extensions` or `kmutil` needs a KDK vs AuxKC-only.
5. Confirm all referenced payload paths exist inside the corresponding `PatcherSupportPkg` (`Universal-Binaries.dmg`) release via `--validate` on macOS.

### 7.3 Adding a Configuration Setting
1. Declare the attribute with its default value and exact Python type annotation in `opencore_legacy_patcher/constants.py`.
2. Reset it cleanly in `GenerateDefaults.__init__()` (`opencore_legacy_patcher/support/defaults.py`) and set any `MacPro6,1` auto-detection defaults in the appropriate `_probe()` method (note `_load_gui_defaults()` validates types strictly against `Constants`).
3. Expose the toggle/choice in `opencore_legacy_patcher/wx_gui/gui_settings.py` (persisted via `GlobalEnviromentSettings().write_property("GUI:<attr>", ...)`).
4. If CLI support is desired, add the flag in `utilities.check_cli_args()` (`support/utilities.py`) and wire it in `arguments._build_handler()` (`support/arguments.py`).
5. Consume `self.constants.<attr>` in `efi_builder/` or `sys_patch/`.

### 7.4 Updating OpenCorePkg, Acidanthera Kexts, or `PatcherSupportPkg`
1. Run `python3 payloads/OpenCore/Update-OpenCore.command` or `python3 payloads/Kexts/Update-Kexts.command` (or stage updated zips/binaries manually) and update the corresponding version attributes in `opencore_legacy_patcher/constants.py`.
2. Sync any `payloads/Config/config.plist` schema changes required by new `OpenCorePkg` versions (`ocvalidate` in `--validate` catches config schema mismatches).
3. If `PatcherSupportPkg` (`patcher_support_pkg_version`) bumps, ensure `Universal-Binaries.dmg` is available on GitHub Releases before running `--validate` or `Build-Project.command`.
4. Document notable binary bumps in `CHANGELOG.md`.

### 7.5 Adding a CI Validation Hardware Fixture
1. Capture or define a `device_probe.Computer(...)` snapshot inside `opencore_legacy_patcher/datasets/example_data.py` (under `class MacPro`).
2. Append the fixture to `self.valid_dumps` in `opencore_legacy_patcher/support/validation.py` (`PatcherValidation.__init__`).
3. Run `python3 OpenCore-Patcher-GUI.command --validate` on macOS to verify default, flipped `DEBUG`+`Minimal`, and `Moderate` `BuildOpenCore` runs pass `ocvalidate`.
