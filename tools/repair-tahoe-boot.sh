#!/usr/bin/env bash
# repair-tahoe-boot.sh
# Repairs MacPro6,1 macOS 26.x (Tahoe) post-upgrade normal-boot crash culprits:
#   1. Relocates legacy 2020 Intel Power Gadget EnergyDriver.kext out of /Library/Extensions
#      (works around upstream OCLP support.py precedence bug that silently skipped relocation)
#   2. Backs up and removes stale Sequoia (Darwin 24) AuxiliaryKernelExtensions.kc
#   3. Updates OCLP global settings: disables MacBook-only SimpleMSR (disable_fw_throttle=False)
#      and enables verbose boot (-v) for diagnostic visibility on next normal boot
#   4. Reports FileVault status (works cleanly with OCLP 3.0.0 once Preboot and
#      SMBIOS issues are resolved; disabling is opt-in via --disable-filevault)
#
# Usage:
#   ./tools/repair-tahoe-boot.sh --dry-run
#   sudo ./tools/repair-tahoe-boot.sh [--disable-filevault] [--no-verbose]
#   (Legacy flag --skip-filevault is accepted as a no-op for compatibility.)

set -euo pipefail

DRY_RUN=0
DISABLE_FILEVAULT=0
ENABLE_VERBOSE=1

for arg in "$@"; do
    case "$arg" in
        --dry-run)
            DRY_RUN=1
            ;;
        --disable-filevault)
            DISABLE_FILEVAULT=1
            ;;
        --skip-filevault)
            DISABLE_FILEVAULT=0
            ;;
        --no-verbose)
            ENABLE_VERBOSE=0
            ;;
        -h|--help)
            sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'
            exit 0
            ;;
        *)
            echo "Error: Unknown argument: $arg" >&2
            echo "Usage: sudo $0 [--dry-run] [--disable-filevault] [--no-verbose]" >&2
            exit 2
            ;;
    esac
done

if [[ "$DRY_RUN" -eq 0 && "$EUID" -ne 0 ]]; then
    echo "Error: This script must be run with sudo (or pass --dry-run to preview)." >&2
    echo "Run: sudo $0" >&2
    exit 1
fi

PREFIX=""
if [[ "$DRY_RUN" -eq 1 ]]; then
    PREFIX="[DRY-RUN] "
fi

RELOC_DIR="/Library/Relocated Extensions"
ENERGY_KEXT="/Library/Extensions/EnergyDriver.kext"
AUX_KC="/Library/KernelCollections/AuxiliaryKernelExtensions.kc"
OCLP_PLIST="/Users/Shared/.com.dortania.opencore-legacy-patcher.plist"

echo "================================================================"
echo "${PREFIX}MacPro6,1 macOS Tahoe (26.x) Boot Repair"
echo "================================================================"
echo "OS       : $(sw_vers -productName) $(sw_vers -productVersion) ($(sw_vers -buildVersion))"
echo "SafeBoot : $(sysctl -n kern.safeboot 2>/dev/null || echo unknown)"
echo ""

# ------------------------------------------------------------------
# Step 1: Relocate legacy 2020 EnergyDriver.kext (Intel Power Gadget)
# ------------------------------------------------------------------
echo "[1/4] Checking legacy /Library/Extensions/EnergyDriver.kext..."
if [[ -d "$ENERGY_KEXT" ]]; then
    if [[ "$DRY_RUN" -eq 1 ]]; then
        echo "  ${PREFIX}Would create $RELOC_DIR (if needed)"
        echo "  ${PREFIX}Would move $ENERGY_KEXT -> $RELOC_DIR/EnergyDriver.kext"
    else
        /bin/mkdir -p "$RELOC_DIR"
        if [[ -e "$RELOC_DIR/EnergyDriver.kext" ]]; then
            /bin/rm -rf "$RELOC_DIR/EnergyDriver.kext"
        fi
        /bin/mv "$ENERGY_KEXT" "$RELOC_DIR/"
        echo "  Moved $ENERGY_KEXT -> $RELOC_DIR/EnergyDriver.kext"
    fi
else
    echo "  Already absent (no action needed)."
fi

# ------------------------------------------------------------------
# Step 2: Back up & remove stale Sequoia AuxiliaryKernelExtensions.kc
# ------------------------------------------------------------------
echo ""
echo "[2/4] Checking stale AuxiliaryKernelExtensions.kc..."
if [[ -f "$AUX_KC" ]]; then
    AUX_BAK="$RELOC_DIR/AuxiliaryKernelExtensions.kc.sequoia.bak"
    if [[ "$DRY_RUN" -eq 1 ]]; then
        echo "  ${PREFIX}Would back up $AUX_KC -> $AUX_BAK"
        echo "  ${PREFIX}Would remove $AUX_KC"
    else
        /bin/mkdir -p "$RELOC_DIR"
        /bin/cp -p "$AUX_KC" "$AUX_BAK"
        /bin/rm -f "$AUX_KC"
        echo "  Backed up to $AUX_BAK and removed $AUX_KC"
    fi
else
    echo "  Already absent (no action needed)."
fi

# ------------------------------------------------------------------
# Step 3: Update OCLP global settings plist
# ------------------------------------------------------------------
echo ""
echo "[3/4] Updating OCLP global settings ($OCLP_PLIST)..."
if [[ -f "$OCLP_PLIST" ]]; then
    if [[ "$DRY_RUN" -eq 1 ]]; then
        echo "  ${PREFIX}Would back up $OCLP_PLIST -> ${OCLP_PLIST}.bak"
        echo "  ${PREFIX}Would set GUI:disable_fw_throttle = False (removes SimpleMSR.kext)"
        if [[ "$ENABLE_VERBOSE" -eq 1 ]]; then
            echo "  ${PREFIX}Would set GUI:verbose_debug = True (enables -v boot-arg)"
        else
            echo "  ${PREFIX}Would leave GUI:verbose_debug unchanged (--no-verbose)"
        fi
    else
        /bin/cp -p "$OCLP_PLIST" "${OCLP_PLIST}.bak"
        /usr/bin/python3 - "$OCLP_PLIST" "$ENABLE_VERBOSE" <<'PYEOF'
import plistlib
import sys
from pathlib import Path

plist_path = Path(sys.argv[1])
enable_verbose = sys.argv[2] == "1"

with plist_path.open("rb") as fh:
    data = plistlib.load(fh)

old_fw = data.get("GUI:disable_fw_throttle")
old_vb = data.get("GUI:verbose_debug")

data["GUI:disable_fw_throttle"] = False
if enable_verbose:
    data["GUI:verbose_debug"] = True

with plist_path.open("wb") as fh:
    plistlib.dump(data, fh)

print(f"  GUI:disable_fw_throttle : {old_fw!r} -> {data['GUI:disable_fw_throttle']!r}")
if enable_verbose:
    print(f"  GUI:verbose_debug       : {old_vb!r} -> {data['GUI:verbose_debug']!r}")
PYEOF
        /bin/chmod 0777 "$OCLP_PLIST"
    fi
else
    echo "  Warning: $OCLP_PLIST not found (skipping)."
fi

# ------------------------------------------------------------------
# Step 4: Report FileVault status (disable only if --disable-filevault)
# ------------------------------------------------------------------
echo ""
echo "[4/4] Checking FileVault status..."
FV_STATUS="$(/usr/bin/fdesetup status 2>&1 || true)"
echo "$FV_STATUS" | sed 's/^/  /'

if [[ "$DISABLE_FILEVAULT" -eq 0 ]]; then
    echo "  Keeping FileVault unchanged (verified working on Tahoe 26.7.4 with OCLP 3.0.0)."
    if echo "$FV_STATUS" | grep -qi "Encryption in progress"; then
        echo "  NOTE: Encryption is actively running. Do NOT interrupt it or force power-off."
        echo "        macOS blocks 'fdesetup disable' (-69573) until encryption reaches 100%."
    fi
    echo "  (Pass --disable-filevault only if you explicitly want to turn FileVault off.)"
elif echo "$FV_STATUS" | grep -q "FileVault is Off"; then
    echo "  FileVault is already Off."
elif echo "$FV_STATUS" | grep -qi "Encryption in progress"; then
    echo "  Skipping disable: FileVault encryption is still in progress."
    echo "  macOS returns error -69573 if you attempt to disable during encryption."
    echo "  Wait until 'fdesetup status' prints 'FileVault is On.' (100%) before disabling."
elif echo "$FV_STATUS" | grep -qi "Decryption in progress"; then
    echo "  FileVault decryption is already in progress. Wait until 'fdesetup status' shows Off."
else
    if [[ "$DRY_RUN" -eq 1 ]]; then
        echo "  ${PREFIX}Would run '/usr/bin/fdesetup disable' (interactive password prompt)"
    else
        echo "  Disabling FileVault (enter your macOS login password when prompted)..."
        if /usr/bin/fdesetup disable; then
            echo "  FileVault disable initiated:"
            /usr/bin/fdesetup status | sed 's/^/    /'
        else
            echo "  Warning: 'fdesetup disable' did not complete. You can disable it manually in"
            echo "           System Settings -> Privacy & Security -> FileVault, or re-run 'sudo fdesetup disable'."
        fi
    fi
fi

# ------------------------------------------------------------------
# Summary & Next Steps
# ------------------------------------------------------------------
echo ""
echo "================================================================"
echo "${PREFIX}Current State Verification"
echo "================================================================"
echo "/Library/Extensions:"
/bin/ls -la /Library/Extensions/ | sed 's/^/  /'
echo ""
echo "/Library/Relocated Extensions:"
/bin/ls -la "$RELOC_DIR/" 2>/dev/null | sed 's/^/  /' || echo "  (does not exist yet)"
echo ""
echo "/Library/KernelCollections:"
/bin/ls -la /Library/KernelCollections/ | sed 's/^/  /'
echo ""
echo "================================================================"
echo "REQUIRED NEXT STEPS BEFORE REBOOTING"
echo "================================================================"
echo "1. Open /Applications/OpenCore-Patcher.app"
echo "   -> Click 'Build and Install OpenCore' -> install to disk0s1"
echo "   (This removes SimpleMSR.kext and activates -v verbose boot.)"
echo ""
echo "2. If FileVault encryption/decryption is in progress, wait until it completes"
echo "   before making changes (do NOT force power-off while FDE is converting)."
echo ""
echo "3. Reboot normally (do NOT hold Shift)."
echo "   - If it still loops into BaseSystem.dmg (RSRHelper), run:"
echo "       sudo ./tools/clear-tahoe-migration-loop.sh"
echo "   - If it freezes at IOPPF / mp_ with MacPro7,1 SMBIOS spoofing, run:"
echo "       sudo ./tools/reset-oclp-smbios-defaults.sh"
echo "     then rebuild & install OpenCore to disk0s1."
echo "   - Once cleanly on the desktop, you can optionally keep -v enabled for"
echo "     diagnostics or disable Verbose in OCLP Settings and rebuild EFI."
