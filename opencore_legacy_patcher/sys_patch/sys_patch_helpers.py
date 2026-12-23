"""
sys_patch_helpers.py: Additional support functions for sys_patch.py
"""

import os
import logging
import plistlib
import subprocess

from pathlib import Path
from datetime import datetime

from .. import constants

from ..datasets import os_data

from ..support import (
    subprocess_wrapper
)


class SysPatchHelpers:
    """
    Library of helper functions for sys_patch.py and related libraries
    """

    def __init__(self, global_constants: constants.Constants):
        self.constants: constants.Constants = global_constants


    def generate_patchset_plist(self, patchset: dict, file_name: str, kdk_used: Path, metallib_used: Path):
        """
        Generate patchset file for user reference

        Parameters:
            patchset (dict): Dictionary of patchset, sys_patch/patchsets
            file_name (str): Name of the file to write to
            kdk_used (Path): Path to the KDK used, if any

        Returns:
            bool: True if successful, False if not

        """

        source_path = f"{self.constants.payload_path}"
        source_path_file = f"{source_path}/{file_name}"

        kdk_string = "Not applicable"
        if kdk_used:
            kdk_string = kdk_used

        metallib_used_string = "Not applicable"
        if metallib_used:
            metallib_used_string = metallib_used

        data = {
            "OpenCore Legacy Patcher": f"v{self.constants.patcher_version}",
            "PatcherSupportPkg": f"v{self.constants.patcher_support_pkg_version}",
            "Time Patched": f"{datetime.now().strftime('%B %d, %Y @ %H:%M:%S')}",
            "Commit URL": f"{self.constants.commit_info[2]}",
            "Kernel Debug Kit Used": f"{kdk_string}",
            "Metal Library Used": f"{metallib_used_string}",
            "OS Version": f"{self.constants.detected_os}.{self.constants.detected_os_minor} ({self.constants.detected_os_build})",
            "Custom Signature": bool(Path(self.constants.payload_local_binaries_root_path / ".signed").exists()),
        }

        data.update(patchset)

        if Path(source_path_file).exists():
            os.remove(source_path_file)

        # Need to write to a safe location
        with Path(source_path_file).open("wb") as fh:
            plistlib.dump(data, fh, sort_keys=False)

        if Path(source_path_file).exists():
            return True

        return False


    def clear_amd_shader_caches(self, drivers: set[str]) -> None:
        """
        Clear preexisting AMD shader caches

        The newer shaders on disk do not work with Monterey's shader format
        and will crash the MTLDriver, delete them so that we can generate
        them for the Monterey drivers
        """
        groups = {
            "AMDMTLBronzeDriver.bundle":      "400[0-5]",
            "AMDRadeonX5000MTLDriver.bundle": "500[0-2]",
            "AMDRadeonX6000MTLDriver.bundle": "600[0-5]",
        }
        architectures = "|".join(group for driver, group in groups.items() if driver in drivers)
        if not architectures:
            return
        logging.info("Clearing AMD Metal shader caches")
        result = subprocess_wrapper.run_as_root([
            "/usr/bin/find", "-P", "-E", "/private/var/folders",
            "-maxdepth", "9", "-type", "f",
            "-regex", f".*/C/([^/]+/)*com[.]apple[.]metal/16777236_({architectures})/functions[.](data|list)",
            "-delete",
        ], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode != 0:
            logging.warning("Could not clear all AMD shader caches")
            subprocess_wrapper.log(result)


    def clear_stale_preboot_migration_flags(self) -> bool:
        """
        Clear stuck Preboot -bsdmgroot / .com.apple.templatemigration flags.

        When a user upgrades to macOS Tahoe (26.x) and boots via Safe Mode (-x)
        to apply OCLP root patches, Safe Mode overrides boot.efi Kernel Flags
        and skips TemplateMigrator. Subsequent normal boots pivot into
        BaseSystem.dmg (bootMode='migration') where RSRHelper.kext forces a
        restart before TemplateMigrator can clear -bsdmgroot, creating a loop.
        """
        if self.constants.detected_os < os_data.os_data.big_sur:
            return False

        preboot_uuid = self._resolve_preboot_uuid()
        if not preboot_uuid:
            return False

        preboot_dir = Path("/System/Volumes/Preboot") / preboot_uuid
        boot_plist = preboot_dir / "System/Library/CoreServices/com.apple.Boot.plist"
        if not boot_plist.is_file():
            return False

        try:
            with boot_plist.open("rb") as fh:
                boot_data = plistlib.load(fh)
        except Exception as e:
            logging.warning(f"Could not read Preboot com.apple.Boot.plist: {e}")
            return False

        kernel_flags = str(boot_data.get("Kernel Flags", ""))
        tokens = kernel_flags.split()
        if "-bsdmgroot" not in tokens:
            return False

        new_flags = " ".join(tok for tok in tokens if tok != "-bsdmgroot")
        logging.info("- Detected stale Preboot -bsdmgroot migration flag; clearing to prevent RSRHelper reboot loop")

        backup_dir = Path("/Library/Relocated Extensions/preboot-migration-backup")
        subprocess_wrapper.run_as_root(["/bin/mkdir", "-p", str(backup_dir)])

        boot_plist_bak = backup_dir / "com.apple.Boot.plist.bak"
        if not boot_plist_bak.exists():
            subprocess_wrapper.run_as_root(["/bin/cp", "-p", str(boot_plist), str(boot_plist_bak)])

        subprocess_wrapper.run_as_root([
            "/usr/libexec/PlistBuddy",
            "-c", f"Set ':Kernel Flags' '{new_flags}'",
            str(boot_plist),
        ])
        lint_result = subprocess_wrapper.run_as_root(["/usr/bin/plutil", "-lint", str(boot_plist)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if lint_result.returncode != 0:
            logging.warning("Preboot com.apple.Boot.plist failed plutil -lint after clearing -bsdmgroot")
            subprocess_wrapper.log(lint_result)

        migration_cookie = preboot_dir / "var/db/.com.apple.templatemigration"
        if migration_cookie.exists():
            cookie_bak = backup_dir / ".com.apple.templatemigration.bak"
            if cookie_bak.exists():
                cookie_bak = backup_dir / f".com.apple.templatemigration.bak.{datetime.now().strftime('%Y%m%d-%H%M%S')}"
            subprocess_wrapper.run_as_root(["/bin/mv", str(migration_cookie), str(cookie_bak)])

        return True


    @staticmethod
    def _resolve_preboot_uuid() -> str:
        """
        Resolve active APFS Preboot UUID via IODeviceTree, falling back to diskutil.
        """
        try:
            res = subprocess.run(
                ["/usr/sbin/ioreg", "-p", "IODeviceTree", "-n", "chosen", "-r"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
            )
            for line in res.stdout.splitlines():
                if '"apfs-preboot-uuid"' in line and '<"' in line and '">' in line:
                    return line.split('<"', 1)[1].split('">', 1)[0].strip()
        except Exception:
            pass

        try:
            res = subprocess.run(
                ["/usr/sbin/diskutil", "info", "/System/Volumes/Data"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
            )
            for line in res.stdout.splitlines():
                if "Volume UUID:" in line:
                    return line.split(":", 1)[1].strip()
        except Exception:
            pass

        return ""


    def install_rsr_repair_binary(self):
        """
        Installs RSRRepair

        RSRRepair is a utility that will sync the SysKC and BootKC in the event of a panic

        With macOS 13.2, Apple implemented the Rapid Security Response System
        However Apple added a half baked snapshot reversion system if seal was broken,
        which forgets to handle Preboot BootKC syncing.

        Thus this application will try to re-sync the BootKC with SysKC in the event of a panic
            Reference: https://github.com/dortania/OpenCore-Legacy-Patcher/issues/1019

        This is a (hopefully) temporary work-around, however likely to stay.
        RSRRepair has the added bonus of fixing desynced KCs from 'bless', so useful in Big Sur+
            Source: https://github.com/flagersgit/RSRRepair

        """

        if self.constants.detected_os < os_data.os_data.big_sur:
            return

        logging.info("Installing Kernel Collection syncing utility")
        result = subprocess_wrapper.run_as_root([self.constants.rsrrepair_userspace_path, "--install"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode != 0:
            logging.info("- Failed to install RSRRepair")
            subprocess_wrapper.log(result)
