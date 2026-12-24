# MacPro6,1 (Late 2013 Mac Pro, Dual FirePro D500) Guide

> [!CAUTION]
> **ONLY FOR THE LATE 2013 MAC PRO (`MacPro6,1`) WITH DUAL AMD FIREPRO D500 GPUs — YOU ARE DOING THIS AT YOUR OWN RISK!**
>
> This is an unofficial community fork and guide with no warranty or official Dortania support. Always maintain a full backup and a verified, bootable fallback EFI USB drive before modifying your EFI or root volume.

Hardware-verified notes, configurations, and troubleshooting for **OpenCore Legacy Patcher (`thin-macpro61`)** on the **Late 2013 Mac Pro (`MacPro6,1`)** with **Dual AMD FirePro D500 GPUs**.

---

## 1. Verified Hardware & OCLP Setup

- **Model**: Late 2013 Mac Pro (`MacPro6,1`)
- **CPU**: 2.7 GHz 12-Core Intel Xeon E5-2697 v2 (Ivy Bridge-EP, **no AVX2**)
- **Memory**: 64 GB 1866 MHz DDR3 ECC
- **GPUs**: Dual AMD FirePro D500 3 GB (`0x1002:0x679E`, GCN 1.0 / Tahiti LE / `amdgpu_gfx600`, `Legacy_GCN_7000`, `MTLGPUFamilyMac1`)
- **Networking**: Broadcom BCM4360 Wi-Fi (`AirportBrcmNIC`), Dual Broadcom BCM57762 Gigabit Ethernet
- **Verified OS**: macOS Sequoia 15.8.x and **macOS Tahoe `26.7.4` (`25G429`)** (see [`TAHOE_26_MIGRATION_WIKI.md`](./TAHOE_26_MIGRATION_WIKI.md) for the full Tahoe migration journal, troubleshooting playbook, and helper scripts)

### Running & Building from Source (macOS)

```bash
git checkout thin-macpro61
python3 OpenCore-Patcher-GUI.command            # Launch GUI
python3 OpenCore-Patcher-GUI.command --validate # Full EFI + ocvalidate + root-patch validation
python3 Build-Project.command                   # Build .app and .pkg installers
```

### SMBIOS Spoofing (`Moderate` -> `MacPro7,1`) & Root Patching

- **`Moderate` SMBIOS spoofing (`MacPro7,1`)** works cleanly alongside `thin-macpro61` root patches:
  - [`AGPM-Override.kext`](./payloads/Kexts/Plists/AppleGraphicsPowerManagement/Info.plist) maps `GFX1`/`GFX2` power states (`0..15`) across both D500 GPUs ([`smbios.py`](./opencore_legacy_patcher/efi_builder/smbios.py#L162-L171)).
  - `RestrictEvents.kext` suppresses `MacPro7,1` PCIe/memory error prompts (`revblock=pcie`) and applies the Ivy Bridge CoreGraphics `f16c` patch (`revpatch=sbvmm,f16c`) ([`misc.py`](./opencore_legacy_patcher/efi_builder/misc.py#L96-L137)).
  - `ModernAudio.present()` checks `real_model` (`oem-product` NVRAM = `MacPro6,1`), so `AppleHDA.kext` patching on macOS 26 Tahoe still activates under `MacPro7,1` spoofing.
- **macOS 26 (Tahoe) USB Installer**: Requires a **32 GB+ USB drive** (20 GiB minimum size enforced in `gui_macos_installer_flash.py`).
- **macOS 26 (Tahoe) Upgrade Note**: On **macOS Tahoe `26.7.4` (`25G429`)**, carrying over `Moderate` (`MacPro7,1`) + `disallow_cpufriend = true` caused a normal-boot freeze at `IOPPF: StartupPowerEvents: 0x0` → `mp_`. Switching back to native `MacPro6,1` defaults resolved it cleanly (stock Tahoe `AGPM` supports `MacPro6,1` `GFX1`/`GFX2` natively). Full journal and recovery scripts (`repair-tahoe-boot.sh`, `clear-tahoe-migration-loop.sh`, `reset-oclp-smbios-defaults.sh`, `tahoe-post-boot-validate.sh`) are in [`TAHOE_26_MIGRATION_WIKI.md`](./TAHOE_26_MIGRATION_WIKI.md).

---

## 2. Chrome / Electron GPU Acceleration on Dual D500s

Tested on **macOS Sequoia 15.8.3** (`Moderate` `MacPro7,1` SMBIOS) and **macOS Tahoe `26.7.4` (`25G429`)** (native `MacPro6,1` SMBIOS) with **Chrome 159** and **3× external displays normalized to 60 Hz** (`24E2QA` + 2× `DELL U2412M`):

1. **SMBIOS Spoofing**: `Moderate` (`MacPro7,1`) bypasses Chromium/ANGLE's pre-2016 SMBIOS GPU blocklist on `MacPro6,1`.
2. **Display Refresh Rate**: Normalize external monitors to **60 Hz** to avoid stutter across mixed-panel setups.
3. **Chrome Flags (`chrome://flags`)**:
   - `#ignore-gpu-blocklist`: **Enabled**
   - `#disable-accelerated-2d-canvas`: **Disabled**
   - `#enable-gpu-rasterization`: **Disabled**
4. **Video Playback**: Use **Enhanced h264ify** so H.264 hardware decode runs via `VTDecoderXPCService` (cleanly sharing load across the Dual D500s alongside WindowServer, achieving 0 dropped frames).
5. **Do not pass `--use-angle=gl`**: Chrome 159+ rejects `--use-angle=gl` on macOS.

### Automated Electron Hybrid GPU Fixer (`tools/electron-app-fixer/`)

Modeled directly on `ElectronAppFixer.sh`, [`tools/electron-app-fixer/`](./tools/electron-app-fixer/README.md) wraps detected Electron apps in-place (preserving normal Dock icons, Spotlight searches, Finder drag-and-drop, and URL schemes) and keeps them patched automatically across app updates via a macOS `LaunchDaemon` (or no-`sudo` `LaunchAgent`):

```bash
python3 tools/electron-app-fixer/electron_app_fixer.py scan                     # Read-only preview
sudo python3 tools/electron-app-fixer/electron_app_fixer.py install             # Install LaunchDaemon + patch apps
python3 tools/electron-app-fixer/electron_app_fixer.py status                   # Check launchd state & apps
python3 tools/electron-app-fixer/electron_app_fixer.py verify                   # Confirm active GPU flags
sudo python3 tools/electron-app-fixer/electron_app_fixer.py restore             # Restore original .real binaries
sudo python3 tools/electron-app-fixer/electron_app_fixer.py uninstall --restore-apps
```

- Recursively scans `/Applications` and `~/Applications` (detecting `Electron Framework.framework` and `Contents/MacOS/Electron`), plus `nested_app_globs` for Discord's self-updating nested bundles (`~/Library/Application Support/discord/app-*/*.app`, `discordptb`, `discordcanary`). Excludes peripheral daemons (`Jabra Direct`, `Logi Tune`, `logioptionsplus`, `Logi Options+`), `OpenCore-Patcher.app`, and Mac App Store apps (`_MASReceipt`) by default.
  - *Why `nested_app_globs` matters:* `/Applications/Discord.app` is only a launcher stub. On macOS Tahoe `26.7.4`, running the unpatched nested `app-0.0.429/Discord.app` on Dual D500s triggered a `WindowServer` watchdog panic within ~2 minutes until wrapped with the 3 hybrid GPU flags.
- Watches both scan folders and non-wildcard `nested_app_globs` parent directories (such as `~/Library/Application Support/discord`) via `WatchPaths`, runs at login/boot (`RunAtLoad`), and runs a 15-minute zero-write sweep (`StartInterval`) so self-updates stay patched automatically; safely upgrades legacy `ElectronAppFixer.sh` wrappers, detects partial updates without overwriting newer binaries with stale `.real` copies, defers running apps until quit, and preserves non-root ownership when re-signing.
- **macOS 26 Tahoe Electron `_cornerMask` compatibility**: Keep Electron apps updated to Electron `>= 36.9.2`, `>= 37.6.0`, or `>= 38.2.0+` to avoid Tahoe `WindowServer` shadow-redraw bloat (check older installs such as `Obsidian 1.8.10` on Electron `34.2.0` or `balenaEtcher 2.1.4` on Electron `37.2.4`).
- Note: VS Code's `~/.vscode/argv.json` only honors `disable-hardware-acceleration` (full CPU fallback) and ignores `ignore-gpu-blocklist` and `disable-gpu-rasterization`, so wrapping the app executable ensures the GPU process receives all 3 flags.

---

## 3. Local AI / LLM Inference on Dual D500s (ToshLLM over OCLP Metal)

### Architecture Boundary (Why OCLP Doesn't Need Vulkan/Shader Edits)

- **macOS Kernel/Driver Layer (OCLP)**: [`AMDLegacyGCN`](./opencore_legacy_patcher/sys_patch/patchsets/hardware/graphics/amd_legacy_gcn.py#L74-L104) restores Apple's closed-source macOS 12.5 Metal driver stack (`AMDMTLBronzeDriver.bundle`, `AMDRadeonX4000.kext`, `AMD7000Controller.kext`, `AMDShared.bundle`) onto Sequoia/Tahoe. [`BuildGraphicsAudio`](./opencore_legacy_patcher/efi_builder/graphics_audio.py#L64-L88) avoids injecting `ATY,Henbury` and configures `AGPM-Override.kext` for both D500s.
- **Compute Shader Layer (Userspace)**: macOS has no native AMD Vulkan kernel driver (Vulkan on macOS runs via MoltenVK over Metal), and stock Ollama does not ship Metal support for GCN 1.0 or macOS Vulkan. High-speed local inference on `MacPro6,1` instead relies on [`engeldlgado/toshllm`](https://github.com/engeldlgado/toshllm) (**GPL-3.0**), which patches `llama.cpp`'s userspace Metal kernels for wave64 AMD GPUs and `no-AVX2` CPUs on top of OCLP's Metal driver.

### Hardware-Verified ToshLLM 0.89.0 (`-noavx2`) Profile for Dual D500s

Because `MacPro6,1` uses **Ivy Bridge Xeons (no AVX2)**, install the **`-noavx2`** release of ToshLLM. Because **GCN 1.0 (`amdgpu_gfx600`) has a 32 KB threadgroup local data storage (LDS) hardware limit**, default `0.89.0` Flash Attention prefill shaders (`_w64_lg16`, requesting 42–54.5 KB) fail compilation repeatedly and can trigger `kIOAccelCommandBufferCallbackErrorTimeout` unless configured as below:

- **GPUs**: Dual D500 (`Split · layer`, `ngl=99`)
- **AMD Flash Attention**: **ON** (`TOSH_FA_AMD=1`)
- **KV Cache**: **`q8_0` / `q8_0`** (stays on GPU when AMD FA is active, halving KV VRAM; *avoid quantized KV with AMD FA OFF, as it forces Flash Attention onto the CPU*)
- **Context**: `8k` (or `16k` for Gemma 3 4B)
  - *UI note*: The **Server** page Context dropdown starts at `8k`. To select `4k`, go to **Settings → Inference & context → Context** (make sure the Server page is not set to Automatic), or pass `-c 4096` / `-c 2048` in **Extra arguments**.
- **Extra arguments** (**Settings → Services & engine**):
  ```text
  TOSH_FA_AMD_LDS32=1 TOSH_FA_PF_DISABLE=1
  ```
  - `TOSH_FA_PF_DISABLE=1`: Skips the >32 KB `pf_amd` (`_w64_lg16`) prefill shader and uses the 16 KB `tile_amd_w64` kernel cleanly.
  - `TOSH_FA_AMD_LDS32=1`: Forces the 32 KB-safe `_w64_lds32` / `_w64_wg32_lds32` decode kernels.
  - *Optional `dk128` test*: For `dk128` models (`Llama 3.2 3B`, `Qwen3 4B`), per-model Extra arguments `TOSH_FA_PF_BQ=16 TOSH_FA_AMD_LDS32=1` also fits prefill under 32 KB (`~23.25 KB`), whereas `dk256` models (`Gemma 3 4B`) exceed 32 KB even at `BQ=16` (`~34.8 KB`) and require `TOSH_FA_PF_DISABLE=1`.
  - **Safety warning**: Never set `TOSH_MV_ALIGN=0` on `amdgpu_gfx600` (causes corrupted matrix-vector reads).
- **Built-in Chat Tools**: If you only want direct chat/coding responses, open the **Tools (wrench + screwdriver)** button on a new chat and click **Disable all** (or turn unused built-in tools off in Chat Settings). Leaving all built-in tools enabled injects ~1.1K–1.5K hidden schema tokens on turn 1 (~20 s prefill) and causes small models like `Llama-3.2-3B` to emit spurious tool calls.

### Measured Benchmarks (macOS 15.8.3, Dual FirePro D500, `Q4_K_M`, ToshLLM 0.89.0 `-noavx2`)

| Model (`Q4_K_M`) | `head_dim` | Baseline (FA Off / Non-FA) | Tuned (GPU FA ON + `LDS32` + `PF_DISABLE`, `q8_0/q8_0` KV) | Notes |
| :--- | :---: | :--- | :--- | :--- |
| **`Llama-3.2-3B-Instruct`** | `128` | `5.44–6.83 t/s` (`1.4K–2.4K` ctx) | **`10.01–11.30 t/s`** (flat out to `2,803` tokens) | `0.92 s` first token with Chat tools off; avoid with tools enabled |
| **`gemma-3-4b-it`** | `256` | `6.75 t/s` (`q8_0` CPU FA) / `7.64 t/s` (`8.60 → 6.87 t/s`, `f16` non-FA) | **`8.63 t/s`** (flat out to `2,013` tokens, `101.7 t/s` prefill) | Tested cleanly at `8k` & `16k` ctx; 5:1 SWA keeps deep-context cost low |
| **`Qwen3-4B`** / **`Qwen3-4B-Instruct-2507`** | `128` | Crash (`kIOAccel` timeout, FA ON default) / `5.08 t/s` (`f16` non-FA) | **`8.01 t/s`** (at `1,202` tokens, zero crashes) | Matches `8.1 t/s` `d0` ceiling; `Instruct-2507` avoids `<think>` token overhead |

---

## 4. Upstream Tracking

- ToshLLM uses **GPL-3.0** and OpenCore Legacy Patcher uses **BSD 3-Clause**, so Metal compute shader changes stay upstream in [`engeldlgado/toshllm`](https://github.com/engeldlgado/toshllm) rather than inside OCLP.
- GCN 1.0 (`amdgpu_gfx600`) 32 KB LDS Flash Attention tracking upstream:
  - [`engeldlgado/toshllm#12`](https://github.com/engeldlgado/toshllm/issues/12) — FirePro D500/D700 (GCN 1.0, Mac Pro 6,1): FA-AMD kernels exceed local storage limit
  - [`engeldlgado/toshllm#229`](https://github.com/engeldlgado/toshllm/issues/229) — 2013 Mac Pro D500 `kernel_flash_attn_ext_pf_amd` >32 KB LDS & retry loop on `amdgpu_gfx600`
