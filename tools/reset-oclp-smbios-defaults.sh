#!/usr/bin/env bash
# reset-oclp-smbios-defaults.sh
# Resets OCLP global SMBIOS/power-management overrides back to native MacPro6,1
# defaults (while keeping -v verbose boot enabled and SimpleMSR disabled) and
# removes any stale AuxiliaryKernelExtensions.kc.* temp files left by a freeze:
#   1. Backs up /Users/Shared/.com.dortania.opencore-legacy-patcher.plist and sets:
#        GUI:serial_settings     = None
#        GUI:override_smbios     = Default
#        GUI:disallow_cpufriend  = false
#        GUI:allow_native_spoofs = false
#        GUI:disable_fw_throttle = false
#        GUI:verbose_debug       = true
#   2. Removes any stale /Library/KernelCollections/AuxiliaryKernelExtensions.kc.* files
#
# Usage:
#   ./tools/reset-oclp-smbios-defaults.sh --dry-run
#   sudo ./tools/reset-oclp-smbios-defaults.sh
#   sudo ./tools/reset-oclp-smbios-defaults.sh --restore

set -euo pipefail
shopt -s nullglob

DRY_RUN=0
RESTORE=0

for arg in "$@"; do
    case "$arg" in
        --dry-run)
            DRY_RUN=1
            ;;
        --restore)
            RESTORE=1
            ;;
        -h|--help)
            sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'
            exit 0
            ;;
        *)
            echo "Error: Unknown argument: $arg" >&2
            echo "Usage: sudo $0 [--dry-run] [--restore]" >&2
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

OCLP_PLIST="/Users/Shared/.com.dortania.opencore-legacy-patcher.plist"
BACKUP_DIR="/Library/Relocated Extensions/oclp-settings-backup"
BACKUP_PLIST="${BACKUP_DIR}/.com.dortania.opencore-legacy-patcher.plist.bak"
KC_DIR="/Library/KernelCollections"
PLIST_BUDDY="/usr/libexec/PlistBuddy"
PLUTIL="/usr/bin/plutil"

if [[ ! -f "$OCLP_PLIST" ]]; then
    echo "Error: OCLP settings plist not found: $OCLP_PLIST" >&2
    exit 1
fi

set_plist_key() {
    local key="$1"
    local ptype="$2"
    local value="$3"
    local pb_key="${key//:/\\:}"
    local current=""
    if current="$("$PLIST_BUDDY" -c "Print ':${pb_key}'" "$OCLP_PLIST" 2>/dev/null)"; then
        if [[ "$DRY_RUN" -eq 1 ]]; then
            echo "  ${PREFIX}${key}: '${current}' -> '${value}'"
        else
            "$PLIST_BUDDY" -c "Set ':${pb_key}' '${value}'" "$OCLP_PLIST"
            echo "  ${key}: '${current}' -> '${value}'"
        fi
    else
        if [[ "$DRY_RUN" -eq 1 ]]; then
            echo "  ${PREFIX}${key}: <missing> -> '${value}' (${ptype})"
        else
            "$PLIST_BUDDY" -c "Add ':${pb_key}' ${ptype} '${value}'" "$OCLP_PLIST"
            echo "  ${key}: <missing> -> '${value}' (${ptype})"
        fi
    fi
}

echo "================================================================"
echo "${PREFIX}MacPro6,1 OCLP SMBIOS Defaults Reset"
echo "================================================================"
echo "OS         : $(sw_vers -productName) $(sw_vers -productVersion) ($(sw_vers -buildVersion))"
echo "SafeBoot   : $(sysctl -n kern.safeboot 2>/dev/null || echo unknown)"
echo "OCLP Plist : ${OCLP_PLIST}"
echo "Backup Dir : ${BACKUP_DIR}"
echo ""

# ------------------------------------------------------------------
# Restore mode
# ------------------------------------------------------------------
if [[ "$RESTORE" -eq 1 ]]; then
    echo "[RESTORE] Restoring backed-up OCLP settings plist..."
    if [[ ! -f "$BACKUP_PLIST" ]]; then
        echo "Error: No backup found at $BACKUP_PLIST" >&2
        exit 1
    fi

    if [[ "$DRY_RUN" -eq 1 ]]; then
        echo "  ${PREFIX}Would restore $BACKUP_PLIST -> $OCLP_PLIST"
    else
        /bin/cp -p "$BACKUP_PLIST" "$OCLP_PLIST"
        "$PLUTIL" -lint "$OCLP_PLIST"
        echo "  Restored $BACKUP_PLIST -> $OCLP_PLIST"
    fi

    echo ""
    echo "================================================================"
    echo "Current State Verification"
    echo "================================================================"
    "$PLUTIL" -p "$OCLP_PLIST"
    exit 0
fi

# ------------------------------------------------------------------
# Step 1: Back up & reset OCLP global settings plist
# ------------------------------------------------------------------
echo "[1/2] Resetting OCLP SMBIOS/PM settings in ${OCLP_PLIST}..."
if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "  ${PREFIX}Would create $BACKUP_DIR (if needed)"
    if [[ -f "$BACKUP_PLIST" ]]; then
        echo "  ${PREFIX}Existing backup found at $BACKUP_PLIST (would preserve it)"
    else
        echo "  ${PREFIX}Would back up $OCLP_PLIST -> $BACKUP_PLIST"
    fi
else
    /bin/mkdir -p "$BACKUP_DIR"
    if [[ ! -f "$BACKUP_PLIST" ]]; then
        /bin/cp -p "$OCLP_PLIST" "$BACKUP_PLIST"
        echo "  Backed up to $BACKUP_PLIST"
    else
        echo "  Existing backup preserved at $BACKUP_PLIST"
    fi
fi

set_plist_key "GUI:serial_settings"     "string" "None"
set_plist_key "GUI:override_smbios"     "string" "Default"
set_plist_key "GUI:disallow_cpufriend"  "bool"   "false"
set_plist_key "GUI:allow_native_spoofs" "bool"   "false"
set_plist_key "GUI:disable_fw_throttle" "bool"   "false"
set_plist_key "GUI:verbose_debug"       "bool"   "true"

if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "  ${PREFIX}Would validate $OCLP_PLIST with plutil -lint"
else
    "$PLUTIL" -lint "$OCLP_PLIST"
fi

# ------------------------------------------------------------------
# Step 2: Remove stale AuxiliaryKernelExtensions.kc.* temp files
# ------------------------------------------------------------------
echo ""
echo "[2/2] Checking stale ${KC_DIR}/AuxiliaryKernelExtensions.kc.* temp files..."
STALE_FILES=("${KC_DIR}"/AuxiliaryKernelExtensions.kc.*)
if [[ "${#STALE_FILES[@]}" -eq 0 ]]; then
    echo "  None found (no action needed)."
else
    for f in "${STALE_FILES[@]}"; do
        if [[ "$DRY_RUN" -eq 1 ]]; then
            echo "  ${PREFIX}Would remove: $f"
        else
            /bin/rm -f "$f"
            echo "  Removed: $f"
        fi
    done
fi

# ------------------------------------------------------------------
# Verification & Next Steps
# ------------------------------------------------------------------
echo ""
echo "================================================================"
echo "${PREFIX}Current State Verification"
echo "================================================================"
echo "--- ${OCLP_PLIST} ---"
"$PLUTIL" -p "$OCLP_PLIST"
echo "--- ${KC_DIR} ---"
/bin/ls -la "$KC_DIR"

echo ""
echo "================================================================"
echo "REQUIRED NEXT STEPS"
echo "================================================================"
if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "1. Run the real reset:"
    echo "   sudo $0"
    echo "2. Open /Applications/OpenCore-Patcher.app"
    echo "   -> Click 'Build and Install OpenCore' -> install to disk0s1"
    echo "   (Confirm the build log shows 'Using Model ID: MacPro6,1'"
    echo "   without SMC-Spoof.kext or AGPM-Override.kext.)"
    echo "3. Reboot normally (do NOT hold Shift)."
else
    echo "1. Open /Applications/OpenCore-Patcher.app"
    echo "   -> Click 'Build and Install OpenCore' -> install to disk0s1"
    echo "   (Confirm the build log shows 'Using Model ID: MacPro6,1'"
    echo "   without SMC-Spoof.kext or AGPM-Override.kext.)"
    echo "2. Reboot normally (do NOT hold Shift)."
    echo "3. To undo the settings change if ever needed:"
    echo "   sudo $0 --restore"
fi
