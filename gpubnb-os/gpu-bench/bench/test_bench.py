"""Unit tests of the GPUbnb bench parsers and decision rules (no GPU, no root)."""
import json
import tempfile
import unittest
from pathlib import Path

import gpubnb_gpu_bench as b

KLOG_GSP = """[    5.1] nouveau 0000:01:00.0: NVIDIA TU116 (168000a1)
[    5.2] firmware_class: __allocate_fw_priv: fw-nvidia/tu116/gsp/booter_load-570.144.bin fw_priv=...
[    5.2] nouveau 0000:01:00.0: Loading firmware from /lib/firmware/nvidia/tu116/gsp/booter_load-570.144.bin
[    5.3] nouveau 0000:01:00.0: Loading firmware from /lib/firmware/nvidia/tu116/gsp/gsp-570.144.bin
[    5.6] nouveau 0000:01:00.0: fb: 6144 MiB GDDR5
"""
KLOG_NOFW = """[    5.1] nouveau 0000:01:00.0: NVIDIA TU116 (168000a1)
[    5.2] nouveau 0000:01:00.0: Direct firmware load for nvidia/tu116/acr/ucode_ahesasc.bin failed with error -2
[    5.2] nouveau 0000:01:00.0: Direct firmware load for nvidia/tu116/gr/fecs_bl.bin failed with error -2
[    5.3] nouveau 0000:01:00.0: gr: firmware unavailable
[    5.6] nouveau 0000:01:00.0: fb: 6144 MiB GDDR5
"""

VK_SUMMARY = """Devices:
========
GPU0:
	apiVersion         = 1.4.305
	driverVersion      = 25.0.7
	vendorID           = 0x10de
	deviceID           = 0x2184
	deviceType         = PHYSICAL_DEVICE_TYPE_DISCRETE_GPU
	deviceName         = NVIDIA GeForce GTX 1660 (NVK TU116)
	driverID           = DRIVER_ID_MESA_NVK
	driverName         = NVK
	driverInfo         = Mesa 25.0.7-2
	conformanceVersion = 1.4.1.2
"""

VK_FULL = """memoryHeaps: count = 2
	memoryHeaps[0]:
		size   = 6442450944 (0x180000000) (6.00 GiB)
		budget = 6000000000
		flags: count = 1
			MEMORY_HEAP_DEVICE_LOCAL_BIT
	memoryHeaps[1]:
		size   = 8000000000 (0x1dcd65000) (7.45 GiB)
		flags:
			None
memoryTypes: count = 3
"""


class Parsers(unittest.TestCase):
    def test_chip(self):
        self.assertEqual(b.chip_from_kernel_log(KLOG_GSP, "0000:01:00.0"), {"chip": "TU116", "boot0": "168000a1", "chipset": "0x168"})
        self.assertIsNone(b.chip_from_kernel_log(KLOG_GSP, "0000:02:00.0"))
        self.assertEqual(b.vram_from_kernel_log(KLOG_GSP, "0000:01:00.0"), 6144)

    def test_firmware_events(self):
        ev = b.firmware_events(KLOG_GSP)
        self.assertIn({"event": "loaded", "file": "nvidia/tu116/gsp/gsp-570.144.bin"}, ev)
        missing = b.firmware_events(KLOG_NOFW)
        self.assertEqual([e["event"] for e in missing], ["missing", "missing"])
        self.assertEqual(missing[1]["file"], "nvidia/tu116/gr/fecs_bl.bin")

    def test_vulkan(self):
        devs = b.vulkan_devices(VK_SUMMARY)
        self.assertEqual(devs[0]["driverName"], "NVK")
        heaps = b.vulkan_heaps(VK_FULL)
        self.assertEqual(heaps[0], {"size": 6442450944, "deviceLocal": True})
        self.assertFalse(heaps[1]["deviceLocal"])

    def test_family(self):
        gens = json.loads((Path(b.__file__).parent / "nvidia-generations.json").read_text())
        self.assertEqual(b.family_for("TU116", gens)["zeroRoyalty"], "blocked-firmware-licence")
        self.assertEqual(b.family_for("GM107", gens)["zeroRoyalty"], "candidate-strict")
        self.assertEqual(b.family_for("GK110B", gens)["grFirmware"], "in-tree")
        self.assertIsNone(b.family_for("XYZ", gens))


class UsbSafety(unittest.TestCase):
    TREE = {"blockdevices": [
        {"name": "nvme0n1", "path": "/dev/nvme0n1", "type": "disk", "tran": "nvme", "children": [
            {"name": "nvme0n1p1", "path": "/dev/nvme0n1p1", "type": "part", "fstype": "vfat", "label": "SYSTEM"},
            {"name": "nvme0n1p3", "path": "/dev/nvme0n1p3", "type": "part", "fstype": "ntfs", "label": "Windows"}]},
        {"name": "sda", "path": "/dev/sda", "type": "disk", "tran": "sata", "children": [
            {"name": "sda1", "path": "/dev/sda1", "type": "part", "fstype": "exfat", "label": "DATA"}]},
        {"name": "sdb", "path": "/dev/sdb", "type": "disk", "tran": "usb", "rm": True, "children": [
            {"name": "sdb1", "path": "/dev/sdb1", "type": "part", "fstype": "vfat", "label": "GPUBNBBENCH", "mountpoints": [None]}]},
    ]}

    def test_only_usb_partitions(self):
        targets = b.usb_targets(self.TREE)
        self.assertEqual([t["path"] for t in targets], ["/dev/sdb1"])
        self.assertTrue(targets[0]["preferred"])

    def test_no_usb_no_target(self):
        tree = {"blockdevices": self.TREE["blockdevices"][:2]}
        self.assertEqual(b.usb_targets(tree), [])

    def test_iso9660_key_is_not_a_target(self):
        tree = {"blockdevices": [{"name": "sdc", "path": "/dev/sdc", "type": "disk", "tran": "usb", "fstype": "iso9660", "children": [
            {"name": "sdc1", "path": "/dev/sdc1", "type": "part", "fstype": "iso9660", "label": "GPUBNBBENCH"}]}]}
        self.assertEqual(b.usb_targets(tree), [])


class Decisions(unittest.TestCase):
    def bench(self):
        with tempfile.TemporaryDirectory() as d:
            args = b.parse_args(["--output", d, "--no-usb", "--duration", "0"])
            bench = b.Bench(args)
        return bench

    def test_legal_nofw_clean(self):
        bench = self.bench()
        lg = bench.legal("nofw", b.firmware_events(KLOG_NOFW), [])
        self.assertIs(lg["blockedByLicence"], False)
        self.assertEqual(lg["nvidiaFirmwareLoaded"], [])

    def test_legal_gsp_blocked(self):
        bench = self.bench()
        inv = [{"file": "nvidia/tu116/gsp/gsp-570.144.bin", "sha256": "ab" * 32}]
        lg = bench.legal("gsp", b.firmware_events(KLOG_GSP), inv)
        self.assertIs(lg["blockedByLicence"], True)
        self.assertIn("No Rental", lg["verdict"])
        self.assertEqual(lg["nvidiaFirmwareLoaded"][1]["sha256"], "ab" * 32)

    def test_never_qualified(self):
        bench = self.bench()
        full = {"driver": "nouveau", "vulkan": {"nvk": True}, "cubecl": {"ok": True}, "iree": {"ok": True},
                "opencl": {"x": {"ok": True}}, "stability": {"ok": True},
                "isolation": {"cgroupOk": True, "cgroupOpenOk": True, "namespaceOk": True, "vramResidueOk": True}}
        tech = b.Bench.technical(full)
        self.assertEqual(tech["summary"], "candidat-technique")
        bench.report["modes"] = {"gsp": {**full, "technical": tech, "legal": {"blockedByLicence": True}}}
        self.assertEqual(bench.decision()["commercialQualification"], "NON")
        bench.report["modes"]["nofw"] = {**full, "technical": tech, "legal": {"blockedByLicence": False}}
        self.assertEqual(bench.decision()["commercialQualification"], "CANDIDAT")
        bench.report["modes"]["nofw"]["isolation"] = {**full["isolation"], "vramResidueOk": False}
        bench.report["modes"]["nofw"]["technical"] = b.Bench.technical(bench.report["modes"]["nofw"])
        self.assertEqual(bench.decision()["commercialQualification"], "NON")

    def test_markdown_renders(self):
        bench = self.bench()
        bench.report["decision"] = {"commercialQualification": "NON", "reason": "test"}
        text = b.render_markdown(bench.report)
        self.assertIn("Qualification commerciale : NON", text)


if __name__ == "__main__":
    unittest.main()
