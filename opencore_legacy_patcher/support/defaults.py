"""
defaults.py: Generate default data for host/target
"""

import logging
import plistlib

from pathlib import Path

from .. import constants

from ..detections import device_probe

from . import (
    utilities,
    generate_smbios,
    global_settings
)
from ..datasets import (
    smbios_data,
    os_data
)


class GenerateDefaults:

    def __init__(self, model: str, host_is_target: bool, global_constants: constants.Constants, ignore_settings_file: bool = False) -> None:
        self.constants: constants.Constants = global_constants

        self.model: str = model

        self.host_is_target: bool = host_is_target
        self.ignore_settings_file: bool = ignore_settings_file

        # Reset Variables
        self.constants.sip_status = True
        self.constants.secure_status = False
        self.constants.disable_cs_lv = False
        self.constants.disable_amfi = False
        self.constants.fu_status = False

        # Reset Variables - GUI override
        # Match constants.py for model specific settings
        self.constants.nvme_boot = False
        self.constants.enable_wake_on_wlan = False
        self.constants.disallow_cpufriend = False
        self.constants.nvram_write = True
        self.constants.allow_nvme_fixing = True
        self.constants.disable_connectdrivers = False
        self.constants.disable_cs_lv = False
        self.constants.disable_amfi = False
        self.constants.secure_status = False
        self.constants.serial_settings = "None"
        self.constants.override_smbios = "Default"
        self.constants.allow_native_spoofs = False
        self.constants.allow_oc_everywhere = False
        self.constants.sip_status = True
        self.constants.custom_sip_value = None


        self.constants.fu_arguments = None

        self.constants.custom_serial_number = ""
        self.constants.custom_board_serial_number = ""

        if self.host_is_target is True:
            for gpu in self.constants.computer.gpus:
                if gpu.device_id_unspoofed == -1:
                    gpu.device_id_unspoofed = gpu.device_id
                if gpu.vendor_id_unspoofed == -1:
                    gpu.vendor_id_unspoofed = gpu.vendor_id

        self._general_probe()
        self._nvram_probe()
        self._gpu_probe()
        self._networking_probe()
        self._smbios_probe()
        self._check_amfipass_supported()
        self._load_gui_defaults()


    def _general_probe(self) -> None:
        """
        General probe for data
        """

        self.constants.allow_nvme_fixing = True

        # Check if running in RecoveryOS
        self.constants.recovery_status = utilities.check_recovery()

        result = global_settings.GlobalEnviromentSettings().read_property("ShouldNukeKDKs")
        if result is False:
            self.constants.should_nuke_kdks = False


    def _smbios_probe(self) -> None:
        """
        SMBIOS specific probe
        """

        # Check if model uses T2 SMBIOS, if so see if it needs root patching (determined earlier on via SIP variable)
        # If not, allow SecureBootModel usage
        # Needed for macOS Monterey to allow OTA updates
        try:
            spoof_model = generate_smbios.set_smbios_model_spoof(self.model)
        except Exception:
            # Native Macs (mainly M1s) will error out as they don't know what SMBIOS to spoof to
            # As we don't spoof on native models, we can safely ignore this
            spoof_model = self.model

        if spoof_model in smbios_data.smbios_dictionary:
            if smbios_data.smbios_dictionary[spoof_model]["SecureBootModel"] is not None:
                if self.constants.sip_status is False:
                    # Force VMM as root patching breaks .im4m signature
                    self.constants.secure_status = False
                else:
                    # Allow SecureBootModel
                    self.constants.secure_status = True


    def _nvram_probe(self) -> None:
        """
        NVRAM specific probe
        """

        if not self.host_is_target:
            return

        if "-v" in (utilities.get_nvram("boot-args") or ""):
            self.constants.verbose_debug = True

        self.constants.custom_serial_number = utilities.get_nvram("OCLP-Spoofed-SN", "4D1FDA02-38C7-4A6A-9CC6-4BCCA8B30102", decode=True)
        self.constants.custom_board_serial_number = utilities.get_nvram("OCLP-Spoofed-MLB", "4D1FDA02-38C7-4A6A-9CC6-4BCCA8B30102", decode=True)
        if self.constants.custom_serial_number is None or self.constants.custom_board_serial_number is None:
            # If either variables are missing, we assume something is wrong with the spoofed variables and reset
            self.constants.custom_serial_number = ""
            self.constants.custom_board_serial_number = ""


    def _networking_probe(self) -> None:
        """
        Networking specific probe
        """

        is_modern_wifi = False

        if self.host_is_target:
            if (
                isinstance(self.constants.computer.wifi, device_probe.Broadcom) and
                self.constants.computer.wifi.chipset == device_probe.Broadcom.Chipsets.AirportBrcmNIC
            ):
                is_modern_wifi = True

        else:
            if self.model not in smbios_data.smbios_dictionary:
                return
            if smbios_data.smbios_dictionary[self.model]["Wireless Model"] == device_probe.Broadcom.Chipsets.AirportBrcmNIC:
                is_modern_wifi = True

        if is_modern_wifi is False:
            return

        # 14.0: Modern Wireless chipsets require root patching
        if self.model in smbios_data.smbios_dictionary:
            if smbios_data.smbios_dictionary[self.model]["Max OS Supported"] < os_data.os_data.sonoma:
                self.constants.sip_status = False
                self.constants.secure_status = False
                self.constants.disable_cs_lv = True
                self.constants.disable_amfi = True


    def _gpu_probe(self) -> None:
        """
        Graphics specific probe
        """

        gpu_archs = []
        if self.host_is_target:
            gpu_archs = [gpu.arch for gpu in self.constants.computer.gpus if gpu.class_code != 0xFFFFFFFF]
        else:
            if self.model in smbios_data.smbios_dictionary:
                gpu_archs = smbios_data.smbios_dictionary[self.model]["Stock GPUs"]

        for arch in gpu_archs:
            if arch == device_probe.AMD.Archs.Legacy_GCN_7000:
                if self.host_is_target and self.constants.computer.rosetta_active is True:
                    continue
                self.constants.sip_status = False
                self.constants.secure_status = False
                self.constants.disable_cs_lv = True

    def _check_amfipass_supported(self) -> None:
        """
        Check if root volume supports AMFIPass

        The basic requirements of this function are:
        - The host is the target
        - Root volume doesn't have adhoc signed binaries

        If all of these conditions are met, it is safe to disable AMFI and CS_LV. Otherwise, for safety, leave it be.
        """

        if not self.host_is_target:
            # Unknown whether the host is using old binaries
            # Rebuild it once you are on the host
            return

        # Check for adhoc signed binaries
        if self.constants.computer.oclp_sys_signed is False:
            # Root patch with new binaries, then reboot
            return

        # Note: simply checking the authority is not enough, as the authority can be spoofed
        # (but do we really care? this is just a simple check)
        # Note: the cert will change

        self.constants.disable_amfi = False
        self.constants.disable_cs_lv = False


    def _load_gui_defaults(self) -> None:
        """
        Load GUI defaults from global settings
        """
        if not self.host_is_target:
            return
        if self.ignore_settings_file is True:
            return

        settings_plist = global_settings.GlobalEnviromentSettings().global_settings_plist
        if not Path(settings_plist).exists():
            return

        try:
            with Path(settings_plist).open("rb") as fh:
                plist = plistlib.load(fh)
        except Exception as e:
            logging.error("Error: Unable to read global settings file")
            logging.error(e)
            return

        for key in plist:
            if not key.startswith("GUI:"):
                continue

            constants_key = key.replace("GUI:", "")

            if plist[key] == "PYTHON_NONE_VALUE":
                plist[key] = None

            if hasattr(self.constants, constants_key):
                # Check if type is different
                original_type = type(getattr(self.constants, constants_key))
                new_type = type(plist[key])
                if original_type != new_type:
                    logging.error(f"Global settings type mismatch for {constants_key}: {original_type} vs {new_type}")
                    logging.error(f"Removing {key} from global settings")
                    global_settings.GlobalEnviromentSettings().delete_property(key)
                    continue

                logging.info(f"Setting {constants_key} to {plist[key]}")
                setattr(self.constants, constants_key, plist[key])
