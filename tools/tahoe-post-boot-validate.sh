#!/usr/bin/env bash
# tahoe-post-boot-validate.sh
# Read-only post-boot validation script for MacPro6,1 (Dual AMD FirePro D500)
# running macOS Tahoe (26.x) with OpenCore Legacy Patcher (3.0.0+).
# Requires no sudo and makes no changes to the system.
#
# Usage:
#   ./tools/tahoe-post-boot-validate.sh [--show-ip]

set -euo pipefail
shopt -s nullglob

SHOW_IP=0
for arg in "$@"; do
    case "$arg" in
        --show-ip)
            SHOW_IP=1
            ;;
        -h|--help)
            sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'
            exit 0
            ;;
        *)
            echo "Error: Unknown argument: $arg" >&2
            echo "Usage: $0 [--show-ip]" >&2
            exit 2
            ;;
    esac
done

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PASS_COUNT=0
WARN_COUNT=0

status_pass() {
    PASS_COUNT=$((PASS_COUNT + 1))
    printf "  [PASS] %s\n" "$1"
}

status_warn() {
    WARN_COUNT=$((WARN_COUNT + 1))
    printf "  [WARN] %s\n" "$1"
}

status_info() {
    printf "  [INFO] %s\n" "$1"
}

echo "================================================================"
echo "MacPro6,1 macOS Tahoe (26.x) Post-Boot Validation (Read-Only)"
echo "================================================================"

# ------------------------------------------------------------------
# 1. OS, Boot Mode & Security
# ------------------------------------------------------------------
echo ""
echo "[1/6] OS, Boot Mode & Security"

OS_NAME="$(sw_vers -productName 2>/dev/null || echo unknown)"
OS_VER="$(sw_vers -productVersion 2>/dev/null || echo unknown)"
OS_BUILD="$(sw_vers -buildVersion 2>/dev/null || echo unknown)"
KERNEL_REL="$(uname -r 2>/dev/null || echo unknown)"
HW_MODEL="$(sysctl -n hw.model 2>/dev/null || echo unknown)"
SAFE_BOOT="$(sysctl -n kern.safeboot 2>/dev/null || echo unknown)"
BOOT_ARGS="$(sysctl -n kern.bootargs 2>/dev/null || echo "")"
CSR_STATUS="$(csrutil status 2>/dev/null || echo unknown)"
FV_STATUS="$(fdesetup status 2>/dev/null || echo unknown)"

status_info "OS       : ${OS_NAME} ${OS_VER} (${OS_BUILD}) / Darwin ${KERNEL_REL}"
status_info "Model    : ${HW_MODEL}"
status_info "BootArgs : ${BOOT_ARGS}"

if [[ "$SAFE_BOOT" == "0" ]]; then
    status_pass "Boot mode: normal (kern.safeboot=0)"
else
    status_warn "Boot mode: NOT normal (kern.safeboot=${SAFE_BOOT})"
fi

if [[ "$HW_MODEL" == "MacPro6,1" ]]; then
    status_pass "SMBIOS model matches native MacPro6,1"
else
    status_info "SMBIOS model is spoofed/reported as ${HW_MODEL}"
fi

status_info "FileVault: ${FV_STATUS}"
status_info "SIP      : $(echo "$CSR_STATUS" | head -n 1)"

OCLP_ROOT_PLIST="/System/Library/CoreServices/OpenCore-Legacy-Patcher.plist"
if [[ -f "$OCLP_ROOT_PLIST" ]]; then
    OCLP_VER="$(/usr/libexec/PlistBuddy -c "Print ':OpenCore Legacy Patcher'" "$OCLP_ROOT_PLIST" 2>/dev/null || echo unknown)"
    PSP_VER="$(/usr/libexec/PlistBuddy -c "Print ':PatcherSupportPkg'" "$OCLP_ROOT_PLIST" 2>/dev/null || echo unknown)"
    KDK_USED="$(/usr/libexec/PlistBuddy -c "Print ':Kernel Debug Kit Used'" "$OCLP_ROOT_PLIST" 2>/dev/null || echo unknown)"
    status_pass "Root patch record present: OCLP ${OCLP_VER}, PatcherSupportPkg ${PSP_VER}"
    status_info "KDK used : ${KDK_USED}"
else
    status_warn "Missing ${OCLP_ROOT_PLIST} (root patches may not be applied)"
fi

# ------------------------------------------------------------------
# 2. Key Loaded Kexts
# ------------------------------------------------------------------
echo ""
echo "[2/6] Key Loaded Kexts"

LOADED_KEXTS="$(kmutil showloaded --variant-suffix release 2>/dev/null || true)"
EXPECTED_KEXTS=(
    "as.vit9696.Lilu"
    "com.apple.kext.AMDRadeonX4000"
    "com.apple.kext.AMDRadeonX4000HWServices"
    "com.apple.kext.AMD7000Controller"
    "com.apple.kext.AMDFramebuffer"
    "com.apple.kext.AMDSupport"
    "com.apple.driver.AGPM"
    "com.apple.driver.AppleHDA"
    "com.apple.driver.AirPort.BrcmNIC"
    "com.apple.iokit.IOSkywalkFamily"
    "org.acidanthera.NVMeFix"
    "com.khronokernel.FeatureUnlock"
    "as.vit9696.RestrictEvents"
    "com.khronokernel.CryptexFixup"
    "com.khronokernel.RSRHelper"
    "com.dhinakg.AMFIPass"
)

for bid in "${EXPECTED_KEXTS[@]}"; do
    LINE="$(printf '%s\n' "$LOADED_KEXTS" | grep -F "$bid" | head -n 1 || true)"
    if [[ -n "$LINE" ]]; then
        VER="$(printf '%s\n' "$LINE" | sed -n 's/.*(\([^)]*\)).*/\1/p' | head -n 1 || true)"
        status_pass "${bid} (${VER:-loaded})"
    else
        status_warn "${bid} is NOT loaded"
    fi
done

# ------------------------------------------------------------------
# 3. Dual GPU Metal 2, AGPM & WindowServer
# ------------------------------------------------------------------
echo ""
echo "[3/6] Dual GPU Metal 2, AGPM & WindowServer"

DISPLAY_INFO="$(system_profiler SPDisplaysDataType 2>/dev/null || true)"
GPU_COUNT="$(printf '%s\n' "$DISPLAY_INFO" | grep -c "Chipset Model: AMD FirePro" || true)"
METAL2_COUNT="$(printf '%s\n' "$DISPLAY_INFO" | grep -c "Metal Support: Metal 2" || true)"
ONLINE_DISPLAYS="$(printf '%s\n' "$DISPLAY_INFO" | grep -c "Online: Yes" || true)"

if [[ "$GPU_COUNT" -ge 2 && "$METAL2_COUNT" -ge 2 ]]; then
    status_pass "Detected ${GPU_COUNT} AMD FirePro GPU(s) with Metal 2 (${METAL2_COUNT})"
elif [[ "$GPU_COUNT" -ge 1 ]]; then
    status_warn "Detected ${GPU_COUNT} AMD FirePro GPU(s), ${METAL2_COUNT} reporting Metal 2"
else
    status_warn "No AMD FirePro GPUs reported by SPDisplaysDataType"
fi
status_info "Online displays: ${ONLINE_DISPLAYS}"

WS_CPU="$(ps -Ao pcpu,comm 2>/dev/null | awk '$2 ~ /WindowServer$/ {print $1; exit}' || true)"
if [[ -n "$WS_CPU" ]]; then
    status_info "WindowServer CPU: ${WS_CPU}%"
fi

PERF_LINES="$(ioreg -l -w0 2>/dev/null | grep '"PerformanceStatistics" =' | grep 'HWChannel GFX' || true)"
if [[ -n "$PERF_LINES" ]]; then
    IDX=0
    while IFS= read -r line; do
        [[ -z "$line" ]] && continue
        IDX=$((IDX + 1))
        CORE="$(printf '%s\n' "$line" | sed -n 's/.*"Core Clock(MHz)"=\([0-9]*\).*/\1/p')"
        MEM="$(printf '%s\n' "$line" | sed -n 's/.*"Memory Clock(MHz)"=\([0-9]*\).*/\1/p')"
        TEMP="$(printf '%s\n' "$line" | sed -n 's/.*"Temperature(C)"=\([0-9]*\).*/\1/p')"
        RECOV="$(printf '%s\n' "$line" | sed -n 's/.*"recoveryCount"=\([0-9]*\).*/\1/p')"
        GFX_DONE="$(printf '%s\n' "$line" | sed -n 's/.*"HWChannel GFX | Commands Completed"=\([0-9]*\).*/\1/p')"
        status_info "GPU${IDX}: core=${CORE:-?}MHz mem=${MEM:-?}MHz temp=${TEMP:-?}C gfxDone=${GFX_DONE:-?} recoveryCount=${RECOV:-?}"
    done <<< "$PERF_LINES"
else
    status_warn "No AMD PerformanceStatistics found in IORegistry"
fi

AGPM_LINES="$(/usr/bin/log show --last 20m --predicate 'process == "kernel" AND eventMessage CONTAINS "AGPM"' --style compact 2>/dev/null \
    | grep -E 'createAGPMClass.*modelName|Initialized, Control ID|unknownPlatform' | tail -n 8 || true)"
if [[ -n "$AGPM_LINES" ]]; then
    if printf '%s\n' "$AGPM_LINES" | grep -q "unknownPlatform"; then
        status_warn "AGPM logged unknownPlatform (check SMBIOS / AGPM-Override)"
    else
        status_pass "AGPM initialized cleanly without unknownPlatform warnings"
    fi
    printf '%s\n' "$AGPM_LINES" | sed 's/^/    /'
else
    status_info "No AGPM init lines within the last 20 minutes (re-run shortly after boot if needed)"
fi

# ------------------------------------------------------------------
# 4. Audio, Network, Bluetooth & NVMe
# ------------------------------------------------------------------
echo ""
echo "[4/6] Audio, Network, Bluetooth & NVMe"

AUDIO_INFO="$(system_profiler SPAudioDataType 2>/dev/null || true)"
if printf '%s\n' "$AUDIO_INFO" | grep -q "Built-in Output"; then
    status_pass "Audio: Built-in Output present"
else
    status_warn "Audio: Built-in Output missing"
fi
if printf '%s\n' "$AUDIO_INFO" | grep -q "Transport: DisplayPort"; then
    status_pass "Audio: DisplayPort audio present"
else
    status_info "Audio: No DisplayPort audio device currently reported"
fi

WIFI_IFACE="$(networksetup -listallhardwareports 2>/dev/null | awk '/Hardware Port: Wi-Fi/{f=1;next} f && /Device:/{print $2; exit}' || true)"
if [[ -n "$WIFI_IFACE" ]]; then
    WIFI_PWR="$(networksetup -getairportpower "$WIFI_IFACE" 2>/dev/null || echo unknown)"
    status_info "Wi-Fi (${WIFI_IFACE}): ${WIFI_PWR}"
else
    status_warn "Wi-Fi hardware port not found"
fi

ETH_ACTIVE=0
for iface in en0 en1; do
    if ifconfig "$iface" 2>/dev/null | grep -q "status: active"; then
        ETH_ACTIVE=1
        if [[ "$SHOW_IP" -eq 1 ]]; then
            IP_ADDR="$(ifconfig "$iface" 2>/dev/null | awk '/inet /{print $2; exit}' || echo none)"
            status_pass "Ethernet ${iface}: active (${IP_ADDR})"
        else
            status_pass "Ethernet ${iface}: active (IP hidden; pass --show-ip to display)"
        fi
    fi
done
if [[ "$ETH_ACTIVE" -eq 0 ]]; then
    status_info "No wired Ethernet (en0/en1) link active"
fi

BT_STATE="$(system_profiler SPBluetoothDataType 2>/dev/null | awk '/State:/{print $2; exit}' || echo unknown)"
BT_CHIP="$(system_profiler SPBluetoothDataType 2>/dev/null | awk '/Chipset:/{print $2; exit}' || echo unknown)"
if [[ "$BT_STATE" == "On" ]]; then
    status_pass "Bluetooth: On (${BT_CHIP})"
else
    status_info "Bluetooth: ${BT_STATE} (${BT_CHIP})"
fi

NVME_INFO="$(system_profiler SPNVMeDataType 2>/dev/null || true)"
if [[ -n "$NVME_INFO" ]]; then
    TRIM_VAL="$(printf '%s\n' "$NVME_INFO" | awk -F': *' '/TRIM Support:/{print $2; exit}' || echo unknown)"
    LINK_W="$(printf '%s\n' "$NVME_INFO" | awk -F': *' '/Link Width:/{print $2; exit}' || echo unknown)"
    LINK_S="$(printf '%s\n' "$NVME_INFO" | awk -F': *' '/Link Speed:/{print $2; exit}' || echo unknown)"
    status_info "NVMe: Link ${LINK_W} @ ${LINK_S}, TRIM=${TRIM_VAL}"
fi

# ------------------------------------------------------------------
# 5. Preboot & KernelCollections Health
# ------------------------------------------------------------------
echo ""
echo "[5/6] Preboot & KernelCollections Health"

PREBOOT_UUID="$(ioreg -p IODeviceTree -n chosen -r 2>/dev/null \
    | sed -n 's/.*"apfs-preboot-uuid" = <"\([^"]*\)">.*/\1/p' \
    | head -n 1 || true)"

if [[ -n "$PREBOOT_UUID" ]]; then
    PREBOOT_DIR="/System/Volumes/Preboot/${PREBOOT_UUID}"
    BOOT_PLIST="${PREBOOT_DIR}/System/Library/CoreServices/com.apple.Boot.plist"
    MIG_COOKIE="${PREBOOT_DIR}/var/db/.com.apple.templatemigration"

    if [[ -f "$BOOT_PLIST" ]]; then
        KFLAGS="$(/usr/libexec/PlistBuddy -c "Print ':Kernel Flags'" "$BOOT_PLIST" 2>/dev/null || echo "")"
        if [[ " $KFLAGS " == *" -bsdmgroot "* ]]; then
            status_warn "Preboot com.apple.Boot.plist still contains -bsdmgroot (run clear-tahoe-migration-loop.sh)"
        else
            status_pass "Preboot com.apple.Boot.plist has no -bsdmgroot flag"
        fi
    else
        status_warn "Preboot Boot.plist not found at expected path"
    fi

    if [[ -e "$MIG_COOKIE" ]]; then
        status_warn "Stale Preboot .com.apple.templatemigration cookie still exists"
    else
        status_pass "Preboot .com.apple.templatemigration cookie absent"
    fi
else
    status_info "Could not resolve apfs-preboot-uuid from IODeviceTree"
fi

if [[ -d "/Library/Extensions/EnergyDriver.kext" ]]; then
    status_warn "Legacy /Library/Extensions/EnergyDriver.kext is still present (run repair-tahoe-boot.sh)"
else
    status_pass "Legacy /Library/Extensions/EnergyDriver.kext absent"
fi

STALE_KC=(/Library/KernelCollections/AuxiliaryKernelExtensions.kc.*)
if [[ "${#STALE_KC[@]}" -gt 0 ]]; then
    status_warn "Found stale temp file(s) in /Library/KernelCollections/: ${STALE_KC[*]}"
else
    status_pass "No stale AuxiliaryKernelExtensions.kc.* temp files"
fi

# ------------------------------------------------------------------
# 6. Electron App Fixer (Optional)
# ------------------------------------------------------------------
echo ""
echo "[6/6] Electron Hybrid GPU Fixer"

ELECTRON_FIXER="${SCRIPT_DIR}/electron-app-fixer/electron_app_fixer.py"
if [[ -f "$ELECTRON_FIXER" ]]; then
    if python3 "$ELECTRON_FIXER" status 2>&1 | sed 's/^/    /'; then
        status_pass "electron_app_fixer.py status completed"
    else
        status_warn "electron_app_fixer.py status returned non-zero"
    fi
    if python3 "$ELECTRON_FIXER" verify 2>&1 | sed 's/^/    /'; then
        status_pass "electron_app_fixer.py verify completed"
    else
        status_warn "electron_app_fixer.py verify reported an issue"
    fi
else
    status_info "electron_app_fixer.py not found under ${SCRIPT_DIR}/electron-app-fixer (skipping)"
fi

echo ""
echo "================================================================"
echo "Summary: ${PASS_COUNT} PASS, ${WARN_COUNT} WARN"
echo "================================================================"
