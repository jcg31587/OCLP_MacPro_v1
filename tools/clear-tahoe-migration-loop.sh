#!/usr/bin/env bash
# clear-tahoe-migration-loop.sh
# Clears the stuck macOS Tahoe (26.x) post-upgrade Preboot migration loop on
# OCLP-patched MacPro6,1 systems where RSRHelper.kext forces a restart inside
# BaseSystem.dmg before TemplateMigrator can clear -bsdmgroot:
#   1. Backs up Preboot com.apple.Boot.plist and strips -bsdmgroot from
#      'Kernel Flags' (leaving 'Kernel Cache' untouched)
#   2. Backs up and removes the stale Preboot .com.apple.templatemigration cookie
#
# Usage:
#   ./tools/clear-tahoe-migration-loop.sh --dry-run
#   sudo ./tools/clear-tahoe-migration-loop.sh
#   sudo ./tools/clear-tahoe-migration-loop.sh --restore

set -euo pipefail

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
            sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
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

BACKUP_DIR="/Library/Relocated Extensions/preboot-migration-backup"
PLIST_BUDDY="/usr/libexec/PlistBuddy"
PLUTIL="/usr/bin/plutil"

# ------------------------------------------------------------------
# Resolve active APFS Preboot UUID dynamically
# ------------------------------------------------------------------
PREBOOT_UUID="$(ioreg -p IODeviceTree -n chosen -r 2>/dev/null \
    | sed -n 's/.*"apfs-preboot-uuid" = <"\([^"]*\)">.*/\1/p' \
    | head -n 1 || true)"

if [[ -z "$PREBOOT_UUID" ]]; then
    PREBOOT_UUID="$(diskutil info /System/Volumes/Data 2>/dev/null \
        | awk -F': *' '/Volume UUID/{print $2; exit}' || true)"
fi

if [[ -z "$PREBOOT_UUID" ]]; then
    echo "Error: Could not determine active APFS Preboot UUID." >&2
    exit 1
fi

PREBOOT_DIR="/System/Volumes/Preboot/${PREBOOT_UUID}"
BOOT_PLIST="${PREBOOT_DIR}/System/Library/CoreServices/com.apple.Boot.plist"
MIGRATION_COOKIE="${PREBOOT_DIR}/var/db/.com.apple.templatemigration"
BOOT_PLIST_BAK="${BACKUP_DIR}/com.apple.Boot.plist.bak"
COOKIE_BAK="${BACKUP_DIR}/.com.apple.templatemigration.bak"

if [[ ! -f "$BOOT_PLIST" ]]; then
    echo "Error: Expected Preboot Boot.plist not found: $BOOT_PLIST" >&2
    exit 1
fi

echo "================================================================"
echo "${PREFIX}MacPro6,1 Tahoe (26.x) Preboot Migration Loop Fix"
echo "================================================================"
echo "OS           : $(sw_vers -productName) $(sw_vers -productVersion) ($(sw_vers -buildVersion))"
echo "SafeBoot     : $(sysctl -n kern.safeboot 2>/dev/null || echo unknown)"
echo "Preboot UUID : ${PREBOOT_UUID}"
echo "Boot.plist   : ${BOOT_PLIST}"
echo "Backup Dir   : ${BACKUP_DIR}"
echo ""

# ------------------------------------------------------------------
# Restore mode
# ------------------------------------------------------------------
if [[ "$RESTORE" -eq 1 ]]; then
    echo "[RESTORE] Restoring backed-up Preboot migration files..."
    RESTORED_ANY=0

    if [[ -f "$BOOT_PLIST_BAK" ]]; then
        if [[ "$DRY_RUN" -eq 1 ]]; then
            echo "  ${PREFIX}Would restore $BOOT_PLIST_BAK -> $BOOT_PLIST"
        else
            /bin/cp -p "$BOOT_PLIST_BAK" "$BOOT_PLIST"
            echo "  Restored $BOOT_PLIST_BAK -> $BOOT_PLIST"
            "$PLUTIL" -lint "$BOOT_PLIST"
        fi
        RESTORED_ANY=1
    else
        echo "  No Boot.plist backup found at $BOOT_PLIST_BAK"
    fi

    if [[ -f "$COOKIE_BAK" ]]; then
        if [[ "$DRY_RUN" -eq 1 ]]; then
            echo "  ${PREFIX}Would restore $COOKIE_BAK -> $MIGRATION_COOKIE"
        else
            /bin/cp -p "$COOKIE_BAK" "$MIGRATION_COOKIE"
            echo "  Restored $COOKIE_BAK -> $MIGRATION_COOKIE"
        fi
        RESTORED_ANY=1
    else
        echo "  No migration cookie backup found at $COOKIE_BAK"
    fi

    if [[ "$RESTORED_ANY" -eq 0 ]]; then
        echo "Nothing to restore."
        exit 1
    fi

    echo ""
    echo "================================================================"
    echo "Current State Verification"
    echo "================================================================"
    /bin/cat "$BOOT_PLIST"
    /bin/ls -la "$MIGRATION_COOKIE" 2>&1 || true
    exit 0
fi

# ------------------------------------------------------------------
# Step 1: Strip -bsdmgroot from Preboot com.apple.Boot.plist
# ------------------------------------------------------------------
echo "[1/2] Checking 'Kernel Flags' in Preboot com.apple.Boot.plist..."
CURRENT_FLAGS=""
HAS_KERNEL_FLAGS=1
if ! CURRENT_FLAGS="$("$PLIST_BUDDY" -c "Print ':Kernel Flags'" "$BOOT_PLIST" 2>/dev/null)"; then
    CURRENT_FLAGS=""
    HAS_KERNEL_FLAGS=0
fi

if [[ "$HAS_KERNEL_FLAGS" -eq 0 ]]; then
    echo "  'Kernel Flags' key not present (no action needed)."
elif [[ " $CURRENT_FLAGS " == *" -bsdmgroot "* ]]; then
    # Remove standalone -bsdmgroot token and collapse extra whitespace
    NEW_FLAGS="$(printf '%s\n' "$CURRENT_FLAGS" | awk '{
        out = ""
        for (i = 1; i <= NF; i++) {
            if ($i != "-bsdmgroot") {
                out = (out == "" ? $i : out " " $i)
            }
        }
        print out
    }')"

    echo "  Current Kernel Flags : '${CURRENT_FLAGS}'"
    echo "  Updated Kernel Flags : '${NEW_FLAGS}'"

    if [[ "$DRY_RUN" -eq 1 ]]; then
        echo "  ${PREFIX}Would create $BACKUP_DIR (if needed)"
        if [[ -f "$BOOT_PLIST_BAK" ]]; then
            echo "  ${PREFIX}Existing backup found at $BOOT_PLIST_BAK (would preserve it)"
        else
            echo "  ${PREFIX}Would back up $BOOT_PLIST -> $BOOT_PLIST_BAK"
        fi
        echo "  ${PREFIX}Would set ':Kernel Flags' to '${NEW_FLAGS}' (leaving 'Kernel Cache' untouched)"
        echo "  ${PREFIX}Would validate $BOOT_PLIST with plutil -lint"
    else
        /bin/mkdir -p "$BACKUP_DIR"
        if [[ ! -f "$BOOT_PLIST_BAK" ]]; then
            /bin/cp -p "$BOOT_PLIST" "$BOOT_PLIST_BAK"
            echo "  Backed up to $BOOT_PLIST_BAK"
        else
            echo "  Existing backup preserved at $BOOT_PLIST_BAK"
        fi
        "$PLIST_BUDDY" -c "Set ':Kernel Flags' '${NEW_FLAGS}'" "$BOOT_PLIST"
        "$PLUTIL" -lint "$BOOT_PLIST"
        echo "  Cleared -bsdmgroot from 'Kernel Flags'."
    fi
else
    echo "  '-bsdmgroot' not present in 'Kernel Flags' ('${CURRENT_FLAGS}'); no action needed."
fi

# ------------------------------------------------------------------
# Step 2: Back up & remove stale .com.apple.templatemigration cookie
# ------------------------------------------------------------------
echo ""
echo "[2/2] Checking stale Preboot .com.apple.templatemigration cookie..."
if [[ -e "$MIGRATION_COOKIE" ]]; then
    DEST_COOKIE="$COOKIE_BAK"
    if [[ -e "$DEST_COOKIE" ]]; then
        TS="$(date +%Y%m%d-%H%M%S)"
        DEST_COOKIE="${COOKIE_BAK}.${TS}"
    fi

    if [[ "$DRY_RUN" -eq 1 ]]; then
        echo "  Found: $MIGRATION_COOKIE"
        echo "  ${PREFIX}Would create $BACKUP_DIR (if needed)"
        echo "  ${PREFIX}Would move $MIGRATION_COOKIE -> $DEST_COOKIE"
    else
        /bin/mkdir -p "$BACKUP_DIR"
        /bin/mv "$MIGRATION_COOKIE" "$DEST_COOKIE"
        echo "  Moved $MIGRATION_COOKIE -> $DEST_COOKIE"
    fi
else
    echo "  Already absent (no action needed)."
fi

# ------------------------------------------------------------------
# Verification & Next Steps
# ------------------------------------------------------------------
echo ""
echo "================================================================"
echo "${PREFIX}Current State Verification"
echo "================================================================"
echo "--- ${BOOT_PLIST} ---"
/bin/cat "$BOOT_PLIST"
echo "--- plutil -lint ---"
"$PLUTIL" -lint "$BOOT_PLIST"
echo "--- ${MIGRATION_COOKIE} ---"
if [[ -e "$MIGRATION_COOKIE" ]]; then
    /bin/ls -la "$MIGRATION_COOKIE"
else
    echo "  Absent."
fi
echo "--- ${BACKUP_DIR} ---"
if [[ -d "$BACKUP_DIR" ]]; then
    /bin/ls -la "$BACKUP_DIR"
else
    echo "  Not yet created."
fi

echo ""
echo "================================================================"
echo "NEXT STEPS"
echo "================================================================"
if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "1. Run the real repair:"
    echo "   sudo $0"
    echo "2. Reboot normally (do NOT hold Shift)."
    echo "3. Keep -v enabled for this first normal boot in case anything else"
    echo "   shows up; disable Verbose in OCLP Settings once you reach the desktop."
else
    echo "1. Reboot normally (do NOT hold Shift)."
    echo "2. Leave -v enabled for this reboot so any remaining boot issue is visible."
    echo "3. Once cleanly on the desktop, you can disable Verbose in OCLP Settings"
    echo "   and rebuild EFI once more."
    echo "4. To undo these changes if ever needed:"
    echo "   sudo $0 --restore"
fi
