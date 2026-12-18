from __future__ import annotations

import argparse
import json
import subprocess
import unittest
from unittest import mock

from gpubnb_agent import cli
from gpubnb_agent import windows_vm_gpu_readiness as readiness

GTX_1650 = {"name": "NVIDIA GeForce GTX 1650", "pnpDeviceId": "PCI\\VEN_10DE&DEV_1F82&SUBSYS_00000000&REV_A1\\4&1"}
UHD_630 = {"name": "Intel(R) UHD Graphics 630", "pnpDeviceId": "PCI\\VEN_8086&DEV_3E92&SUBSYS_00000000&REV_02\\3&1"}


def facts(**overrides):
    base = {
        "cpuName": "Intel(R) Core(TM) i5-9400F",
        "virtualizationFirmwareEnabled": True,
        "slat": True,
        "hypervisorPresent": False,
        "memoryBytes": 16 * 1024**3,
        "osCaption": "Microsoft Windows 11 Famille",
        "firmwareType": "UEFI",
        "secureBoot": True,
        "systemDriveProtection": 0,
        "videoControllers": [GTX_1650],
    }
    base.update(overrides)
    return base


def by_id(report):
    return {check["id"]: check for check in report["checks"]}


class EvaluateTests(unittest.TestCase):
    def test_ready_gaming_pc_with_single_nvidia_card(self):
        report = readiness.evaluate(facts())
        self.assertTrue(report["ready"])
        self.assertEqual(report["path"], "gpubnb-os-boot")
        checks = by_id(report)
        self.assertEqual(checks["discrete_gpu"]["status"], "ok")
        self.assertEqual(checks["discrete_gpu"]["gpus"][0]["pciId"], "10DE:1F82")
        self.assertEqual(checks["display_during_rental"]["status"], "warn")
        self.assertEqual(checks["iommu"]["status"], "boot")

    def test_integrated_gpu_keeps_the_screen_and_is_not_rentable(self):
        report = readiness.evaluate(facts(videoControllers=[UHD_630, GTX_1650]))
        checks = by_id(report)
        self.assertNotIn("display_during_rental", checks)
        self.assertEqual([gpu["vendor"] for gpu in checks["discrete_gpu"]["gpus"]], ["NVIDIA"])

    def test_only_integrated_graphics_blocks(self):
        report = readiness.evaluate(facts(videoControllers=[UHD_630]))
        self.assertFalse(report["ready"])
        self.assertIn("discrete_gpu", report["blocking"])

    def test_intel_arc_and_amd_cards_are_dedicated(self):
        arc = {"name": "Intel(R) Arc(TM) A770 Graphics", "pnpDeviceId": "PCI\\VEN_8086&DEV_56A0&SUBSYS_1"}
        rx = {"name": "AMD Radeon RX 6600", "pnpDeviceId": "PCI\\VEN_1002&DEV_73FF&SUBSYS_1"}
        apu = {"name": "AMD Radeon(TM) Graphics", "pnpDeviceId": "PCI\\VEN_1002&DEV_1638&SUBSYS_1"}
        gpus = by_id(readiness.evaluate(facts(videoControllers=[arc, rx, apu])))["discrete_gpu"]["gpus"]
        self.assertEqual(sorted(gpu["name"] for gpu in gpus), ["AMD Radeon RX 6600", "Intel(R) Arc(TM) A770 Graphics"])

    def test_virtual_and_basic_adapters_are_ignored(self):
        basic = {"name": "Microsoft Basic Display Adapter", "pnpDeviceId": "ROOT\\BasicDisplay\\0000"}
        rdp = {"name": "Microsoft Remote Display Adapter", "pnpDeviceId": "SWD\\RemoteDisplayEnum\\1"}
        report = readiness.evaluate(facts(videoControllers=[basic, rdp]))
        self.assertIn("discrete_gpu", report["blocking"])

    def test_single_controller_object_from_powershell_5(self):
        report = readiness.evaluate(facts(videoControllers=GTX_1650))
        self.assertTrue(report["ready"])

    def test_virtualization_disabled_in_firmware_blocks(self):
        report = readiness.evaluate(facts(virtualizationFirmwareEnabled=False))
        self.assertIn("cpu_virtualization", report["blocking"])
        self.assertIn("VT-d", by_id(report)["cpu_virtualization"]["message"])

    def test_running_hypervisor_hides_the_cpu_flags_but_proves_virtualization(self):
        report = readiness.evaluate(facts(hypervisorPresent=True, virtualizationFirmwareEnabled=False, slat=False))
        self.assertTrue(report["ready"])
        self.assertNotIn("slat", by_id(report))

    def test_legacy_bios_blocks(self):
        report = readiness.evaluate(facts(firmwareType="Legacy"))
        self.assertIn("uefi", report["blocking"])

    def test_bitlocker_is_a_warning_with_recovery_key_advice(self):
        check = by_id(readiness.evaluate(facts(systemDriveProtection=1)))["bitlocker"]
        self.assertEqual(check["status"], "warn")
        self.assertIn("clé de récupération", check["message"])

    def test_small_memory_warns_with_the_vm_host_tool_thresholds(self):
        report = readiness.evaluate(facts(memoryBytes=8 * 1024**3))
        self.assertTrue(report["ready"])
        self.assertEqual(by_id(report)["memory"]["status"], "warn")

    def test_report_explains_why_rental_is_not_inside_windows(self):
        report = readiness.evaluate(facts())
        text = readiness.format_report(report)
        self.assertIn("hébergement commercial", text)
        self.assertIn("SPLA", text)
        self.assertIn("WSL2", text)
        self.assertIn("Prêt", text)

    def test_report_contains_no_machine_identifier(self):
        payload = json.dumps(readiness.evaluate(facts()))
        self.assertNotIn("SUBSYS", payload)
        self.assertNotIn("4&1", payload)


class CollectTests(unittest.TestCase):
    def test_refuses_outside_windows(self):
        with mock.patch.object(readiness.os, "name", "posix"):
            with self.assertRaisesRegex(RuntimeError, "windows_only"):
                readiness.collect_windows_facts()

    def test_parses_powershell_json_without_console(self):
        completed = subprocess.CompletedProcess([], 0, stdout=json.dumps(facts()), stderr="")
        with mock.patch.object(readiness.os, "name", "nt"), \
                mock.patch.object(readiness.subprocess, "run", return_value=completed) as run:
            self.assertEqual(readiness.collect_windows_facts()["firmwareType"], "UEFI")
        argv = run.call_args.args[0]
        self.assertEqual(argv[0], "powershell.exe")
        self.assertIn("-NonInteractive", argv)
        self.assertEqual(run.call_args.kwargs["creationflags"], 0x08000000)

    def test_failed_query_is_an_error_not_a_verdict(self):
        completed = subprocess.CompletedProcess([], 1, stdout="", stderr="Access denied")
        with mock.patch.object(readiness.os, "name", "nt"), \
                mock.patch.object(readiness.subprocess, "run", return_value=completed):
            with self.assertRaisesRegex(RuntimeError, "cim_query_failed"):
                readiness.collect_windows_facts()

    def test_facts_script_is_read_only(self):
        script = readiness.WINDOWS_FACTS_SCRIPT
        for verb in ("Set-", "New-", "Remove-", "Enable-", "Disable-", "bcdedit", "Invoke-CimMethod", "Start-Process"):
            self.assertNotIn(verb, script)


class CliTests(unittest.TestCase):
    def test_exit_codes(self):
        with mock.patch.object(cli.os, "name", "nt"), \
                mock.patch("gpubnb_agent.windows_vm_gpu_readiness.collect_windows_facts", return_value=facts()), \
                mock.patch.object(cli, "_write_text") as write:
            self.assertEqual(cli.command_vm_gpu_readiness(argparse.Namespace(json=False)), 0)
            self.assertIn("GPUbnb OS", write.call_args.args[0])
        with mock.patch.object(cli.os, "name", "nt"), \
                mock.patch("gpubnb_agent.windows_vm_gpu_readiness.collect_windows_facts",
                           return_value=facts(videoControllers=[UHD_630])), \
                mock.patch.object(cli, "print_json") as out:
            self.assertEqual(cli.command_vm_gpu_readiness(argparse.Namespace(json=True)), 1)
            self.assertFalse(out.call_args.args[0]["ready"])
        with mock.patch.object(cli.os, "name", "posix"):
            self.assertEqual(cli.command_vm_gpu_readiness(argparse.Namespace(json=False)), 2)

    def test_command_is_registered(self):
        args = cli.parser().parse_args(["vm-gpu-readiness", "--json"])
        self.assertTrue(args.json)
        self.assertIs(args.handler, cli.command_vm_gpu_readiness)


if __name__ == "__main__":
    unittest.main()
