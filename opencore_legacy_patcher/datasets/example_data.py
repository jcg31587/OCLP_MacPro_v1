"""
example_data.py: Sample Hardware probes, for use in OpenCore Legacy Patcher validation
"""

from ..detections import device_probe


class MacPro:

    MacPro61_D500_Stock = device_probe.Computer(
        real_model="MacPro6,1",
        real_board_id="Mac-F60DEB81FF30ACF6",
        reported_model="MacPro6,1",
        reported_board_id="Mac-F60DEB81FF30ACF6",
        gpus=[
            device_probe.AMD(
                vendor_id=0x1002,
                device_id=0x679E,
                class_code=0x030000,
                name="GFX1",
                model="AMD FirePro D500",
                acpi_path="IOACPIPlane:/_SB/PCI0@0/GFXA@20000/GFX1@0",
                pci_path="PciRoot(0x0)/Pci(0x2,0x0)/Pci(0x0,0x0)",
            ),
            device_probe.AMD(
                vendor_id=0x1002,
                device_id=0x679E,
                class_code=0x030000,
                name="GFX2",
                model="AMD FirePro D500",
                acpi_path="IOACPIPlane:/_SB/PCI0@0/GFXB@30000/GFX2@0",
                pci_path="PciRoot(0x0)/Pci(0x3,0x0)/Pci(0x0,0x0)",
            ),
        ],
        igpu=None,
        dgpu=device_probe.AMD(
            vendor_id=0x1002,
            device_id=0x679E,
            class_code=0x030000,
            name="GFX1",
            model="AMD FirePro D500",
            acpi_path="IOACPIPlane:/_SB/PCI0@0/GFXA@20000/GFX1@0",
            pci_path="PciRoot(0x0)/Pci(0x2,0x0)/Pci(0x0,0x0)",
        ),
        storage=[
            device_probe.NVMeController(
                vendor_id=0x106B,
                device_id=0x2001,
                class_code=0x010802,
                name="SSD0",
                model="APPLE SSD SM0512F",
                pci_path="PciRoot(0x0)/Pci(0x1c,0x4)/Pci(0x0,0x0)",
                aspm=2,
            )
        ],
        ethernet=[
            device_probe.BroadcomEthernet(
                vendor_id=0x14E4,
                device_id=0x1686,
                class_code=0x020000,
                name="ETH0",
                model=None,
                pci_path="PciRoot(0x0)/Pci(0x1,0x0)/Pci(0x0,0x0)",
            ),
            device_probe.BroadcomEthernet(
                vendor_id=0x14E4,
                device_id=0x1686,
                class_code=0x020000,
                name="ETH1",
                model=None,
                pci_path="PciRoot(0x0)/Pci(0x1,0x0)/Pci(0x0,0x1)",
            ),
        ],
        wifi=device_probe.Broadcom(
            vendor_id=0x14E4,
            device_id=0x43A0,
            class_code=0x028000,
            name="ARPT",
            model=None,
            pci_path="PciRoot(0x0)/Pci(0x1c,0x2)/Pci(0x0,0x0)",
        ),
        cpu=device_probe.CPU(
            name="Intel(R) Xeon(R) CPU E5-1650 v2 @ 3.50GHz",
            flags=["FPU", "VME", "DE", "PSE", "TSC", "MSR", "PAE", "MCE", "CX8", "APIC", "SEP", "MTRR", "PGE", "MCA", "CMOV", "PAT", "PSE36", "CLFSH", "DS", "ACPI", "MMX", "FXSR", "SSE", "SSE2", "SS", "HTT", "TM", "PBE", "SSE3", "PCLMULQDQ", "DTES64", "MON", "DSCPL", "VMX", "SMX", "EST", "TM2", "SSSE3", "CX16", "TPR", "PDCM", "SSE4.1", "SSE4.2", "POPCNT", "AES", "PCID", "AVX1.0", "F16C", "RDRAND"],
            leafs=[],
        ),
        oclp_version=None,
        opencore_version=None,
    )

    MacPro61_D500_3rdParty_NVMe = device_probe.Computer(
        real_model="MacPro6,1",
        real_board_id="Mac-F60DEB81FF30ACF6",
        reported_model="MacPro6,1",
        reported_board_id="Mac-F60DEB81FF30ACF6",
        gpus=[
            device_probe.AMD(
                vendor_id=0x1002,
                device_id=0x679E,
                class_code=0x030000,
                name="GFX1",
                model="AMD FirePro D500",
                acpi_path="IOACPIPlane:/_SB/PCI0@0/GFXA@20000/GFX1@0",
                pci_path="PciRoot(0x0)/Pci(0x2,0x0)/Pci(0x0,0x0)",
            ),
            device_probe.AMD(
                vendor_id=0x1002,
                device_id=0x679E,
                class_code=0x030000,
                name="GFX2",
                model="AMD FirePro D500",
                acpi_path="IOACPIPlane:/_SB/PCI0@0/GFXB@30000/GFX2@0",
                pci_path="PciRoot(0x0)/Pci(0x3,0x0)/Pci(0x0,0x0)",
            ),
        ],
        igpu=None,
        dgpu=device_probe.AMD(
            vendor_id=0x1002,
            device_id=0x679E,
            class_code=0x030000,
            name="GFX1",
            model="AMD FirePro D500",
            acpi_path="IOACPIPlane:/_SB/PCI0@0/GFXA@20000/GFX1@0",
            pci_path="PciRoot(0x0)/Pci(0x2,0x0)/Pci(0x0,0x0)",
        ),
        storage=[
            device_probe.NVMeController(
                vendor_id=0x15B7,
                device_id=0x5002,
                class_code=0x010802,
                name="SSD0",
                model="WD Black SN750 NVMe",
                pci_path="PciRoot(0x0)/Pci(0x1c,0x4)/Pci(0x0,0x0)",
                aspm=3,
            )
        ],
        ethernet=[
            device_probe.BroadcomEthernet(
                vendor_id=0x14E4,
                device_id=0x1686,
                class_code=0x020000,
                name="ETH0",
                model=None,
                pci_path="PciRoot(0x0)/Pci(0x1,0x0)/Pci(0x0,0x0)",
            ),
            device_probe.BroadcomEthernet(
                vendor_id=0x14E4,
                device_id=0x1686,
                class_code=0x020000,
                name="ETH1",
                model=None,
                pci_path="PciRoot(0x0)/Pci(0x1,0x0)/Pci(0x0,0x1)",
            ),
        ],
        wifi=device_probe.Broadcom(
            vendor_id=0x14E4,
            device_id=0x43A0,
            class_code=0x028000,
            name="ARPT",
            model=None,
            pci_path="PciRoot(0x0)/Pci(0x1c,0x2)/Pci(0x0,0x0)",
        ),
        cpu=device_probe.CPU(
            name="Intel(R) Xeon(R) CPU E5-1650 v2 @ 3.50GHz",
            flags=["FPU", "VME", "DE", "PSE", "TSC", "MSR", "PAE", "MCE", "CX8", "APIC", "SEP", "MTRR", "PGE", "MCA", "CMOV", "PAT", "PSE36", "CLFSH", "DS", "ACPI", "MMX", "FXSR", "SSE", "SSE2", "SS", "HTT", "TM", "PBE", "SSE3", "PCLMULQDQ", "DTES64", "MON", "DSCPL", "VMX", "SMX", "EST", "TM2", "SSSE3", "CX16", "TPR", "PDCM", "SSE4.1", "SSE4.2", "POPCNT", "AES", "PCID", "AVX1.0", "F16C", "RDRAND"],
            leafs=[],
        ),
        oclp_version=None,
        opencore_version=None,
    )


MacPro.MacPro61_D500_Stock.wifi.country_code = "US"
MacPro.MacPro61_D500_3rdParty_NVMe.wifi.country_code = "US"