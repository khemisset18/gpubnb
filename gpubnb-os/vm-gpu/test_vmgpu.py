"""Unit tests of gpubnb_vmgpu on fake /sys and /proc trees. No root, no hardware."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gpubnb_vmgpu as vm  # noqa: E402

KREL = "6.12.0-gpubnb"
DMESG_OK = "DMAR: IOMMU enabled\nDMAR-IR: Enabled IRQ remapping in x2apic mode\n"


class FakeHost:
    def __init__(self, tmp: Path, *, iommu=True, kvm=True, dmesg=DMESG_OK, cpu="vmx"):
        self.root = tmp
        self.w("proc/cpuinfo", f"processor : 0\nflags : fpu sse2 {cpu}\n")
        self.w("proc/cmdline", "boot=live intel_iommu=on iommu=pt")
        self.w("proc/meminfo", "MemTotal:       16303428 kB\n")
        self.w("proc/modules", "vfio_pci 16384 0 - Live 0x0\nkvm_intel 1 0 - Live 0x0\n")
        self.w("proc/sys/kernel/osrelease", KREL)
        self.w(f"lib/modules/{KREL}/kernel/drivers/vfio/pci/vfio-pci.ko.xz", "")
        self.w("gpubnb-test/dmesg.txt", dmesg)
        if kvm:
            self.w("dev/kvm", "")
        self.iommu = iommu
        (tmp / "sys/bus/pci/devices").mkdir(parents=True, exist_ok=True)
        (tmp / "sys/kernel/iommu_groups").mkdir(parents=True, exist_ok=True)

    def w(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def dev(self, bdf, vendor, device, cls, group, driver=None, reset="flr bus", boot_vga=None):
        d = self.root / "sys/bus/pci/devices" / bdf
        d.mkdir(parents=True)
        for k, v in (("vendor", "0x" + vendor), ("device", "0x" + device), ("class", "0x" + cls),
                     ("reset_method", reset), ("driver_override", "(null)")):
            (d / k).write_text(v + "\n")
        if boot_vga is not None:
            (d / "boot_vga").write_text(boot_vga)
        if driver:
            drv = self.root / "sys/bus/pci/drivers" / driver
            drv.mkdir(parents=True, exist_ok=True)
            os.symlink(drv, d / "driver")
        if self.iommu and group is not None:
            g = self.root / "sys/kernel/iommu_groups" / str(group)
            g.mkdir(parents=True, exist_ok=True)
            os.symlink(g, d / "iommu_group")
        return d

    def host(self):
        return vm.Host(self.root)


def gtx1650(fh, group=12, driver="vfio-pci"):
    fh.dev("0000:00:01.0", "8086", "1901", "060400", 1, driver="pcieport")
    fh.dev("0000:01:00.0", "10de", "1f82", "030000", group, driver=driver, boot_vga="0")
    fh.dev("0000:01:00.1", "10de", "10fa", "040300", group, driver="vfio-pci" if driver == "vfio-pci" else "snd_hda_intel")
    fh.dev("0000:00:02.0", "8086", "3e92", "030000", 2, driver="i915", boot_vga="1")
    fh.dev("0000:00:17.0", "8086", "a352", "010601", 5, driver="ahci")


class Identification(unittest.TestCase):
    def test_nvidia_generations_used_by_the_bench(self):
        for dev, chip, family in (("1f82", "TU117", "turing"), ("1c03", "GP106", "maxwell2-pascal-volta"),
                                  ("2504", "GA106", "ampere-ada"), ("2184", "TU116", "turing"), ("1b84", "GP104", "maxwell2-pascal-volta")):
            ident = vm.identify({"vendor": "10de", "device": dev})
            self.assertEqual(ident["chip"], chip, dev)
            self.assertEqual(ident["family"]["id"], family, dev)
        self.assertEqual(vm.identify({"vendor": "10de", "device": "1f82"})["model"], "GeForce GTX 1650")
        self.assertIn("1060", vm.identify({"vendor": "10de", "device": "1c03"})["model"])

    def test_boot0_is_authoritative(self):
        self.assertEqual(vm.chip_from_boot0(0x167000A1), "TU117")
        self.assertEqual(vm.chip_from_boot0(0x136000A1), "GP106")
        self.assertEqual(vm.chip_from_boot0(0x176000A1), "GA106")
        self.assertIsNone(vm.chip_from_boot0(0x0))

    def test_unknown_nvidia_is_still_handled(self):
        ident = vm.identify({"vendor": "10de", "device": "ffff"})
        self.assertIsNone(ident["chip"])
        self.assertIsNone(ident["family"])


class Preflight(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_gtx1650_alone_in_its_group_is_eligible(self):
        fh = FakeHost(self.t); gtx1650(fh)
        r = vm.preflight(fh.host(), "0000:01:00.0")
        g = r["gpus"][0]
        self.assertTrue(g["eligible"], json.dumps(g, indent=1, ensure_ascii=False))
        self.assertEqual([f["bdf"] for f in g["functions"]], ["0000:01:00.0", "0000:01:00.1"])
        self.assertEqual(g["chip"], "TU117")
        self.assertEqual(r["commercialQualification"], "NON")
        self.assertEqual(r["hostGpuFirmware"], "none")
        pl = vm.plan(fh.host(), "0000:01:00.0")
        self.assertEqual(pl["devVfio"], "/dev/vfio/12")

    def test_group_shared_with_a_disk_controller_is_refused(self):
        fh = FakeHost(self.t)
        fh.dev("0000:01:00.0", "10de", "1c03", "030000", 7, driver="vfio-pci")
        fh.dev("0000:01:00.1", "10de", "10f1", "040300", 7, driver="vfio-pci")
        fh.dev("0000:02:00.0", "8086", "a352", "010601", 7, driver="ahci")
        g = vm.preflight(fh.host())["gpus"][0]
        self.assertFalse(g["eligible"])
        self.assertEqual(g["checks"]["iommuGroup"]["status"], "FAIL")
        with self.assertRaises(vm.Refused):
            vm.plan(fh.host(), "0000:01:00.0")

    def test_no_iommu(self):
        fh = FakeHost(self.t, iommu=False); gtx1650(fh)
        r = vm.preflight(fh.host())
        self.assertEqual(r["host"]["iommu"]["status"], "FAIL")
        self.assertEqual(r["eligible"], [])
        with self.assertRaises(vm.Refused):
            vm.plan(fh.host(), "0000:01:00.0")

    def test_no_virtualisation_or_kvm(self):
        fh = FakeHost(self.t, kvm=False, cpu="sse4_2"); gtx1650(fh)
        r = vm.preflight(fh.host())
        self.assertEqual(r["host"]["cpuVirtualisation"]["status"], "FAIL")
        self.assertEqual(r["host"]["kvm"]["status"], "FAIL")
        self.assertEqual(r["eligible"], [])

    def test_nvidia_firmware_on_the_host_blocks(self):
        fh = FakeHost(self.t); gtx1650(fh)
        fh.w("lib/firmware/nvidia/tu117/gr/sw_ctx.bin", "x")
        r = vm.preflight(fh.host())
        self.assertEqual(r["host"]["hostGpuFirmware"]["status"], "FAIL")
        self.assertEqual(r["eligible"], [])

    def test_amd_firmware_on_the_host_blocks_too(self):
        fh = FakeHost(self.t); gtx1650(fh)
        fh.w("usr/lib/firmware/amdgpu/navi10_me.bin", "x")
        self.assertEqual(vm.firmware_audit(fh.host())["status"], "FAIL")

    def test_firmware_load_in_kernel_log_blocks(self):
        fh = FakeHost(self.t, dmesg=DMESG_OK + "nouveau 0000:01:00.0: Loading firmware from nvidia/tu117/gr/sw_ctx.bin\n")
        gtx1650(fh)
        a = vm.firmware_audit(fh.host())
        self.assertEqual(a["status"], "FAIL")
        self.assertEqual(a["firmwareLoadEvents"], ["nvidia/tu117/gr/sw_ctx.bin"])

    def test_proprietary_module_blocks(self):
        fh = FakeHost(self.t); gtx1650(fh)
        fh.w(f"lib/modules/{KREL}/updates/dkms/nvidia.ko", "")
        self.assertEqual(vm.firmware_audit(fh.host())["status"], "FAIL")

    def test_in_tree_gpl_modules_named_nvidia_are_not_proprietary(self):
        fh = FakeHost(self.t); gtx1650(fh)
        fh.w(f"lib/modules/{KREL}/kernel/drivers/video/fbdev/nvidia/nvidiafb.ko.xz", "")
        fh.w(f"lib/modules/{KREL}/kernel/drivers/platform/x86/nvidia-wmi-ec-backlight.ko.xz", "")
        self.assertEqual(vm.firmware_audit(fh.host())["status"], "PASS")
        fh.w(f"lib/modules/{KREL}/updates/dkms/nvidia-uvm.ko.zst", "")
        self.assertEqual(vm.firmware_audit(fh.host())["proprietaryModules"], [f"/lib/modules/{KREL}/updates/dkms/nvidia-uvm.ko.zst"])

    def test_card_driven_by_nouveau_on_the_host(self):
        fh = FakeHost(self.t); gtx1650(fh, driver="nouveau")
        fh.w("proc/modules", "nouveau 1 0 - Live 0x0\n")
        r = vm.preflight(fh.host(), "0000:01:00.0")
        self.assertEqual(r["gpus"][0]["checks"]["hostDriver"]["status"], "FAIL")
        self.assertEqual(r["host"]["hostGpuFirmware"]["status"], "FAIL")

    def test_unsafe_interrupts_refused(self):
        fh = FakeHost(self.t); gtx1650(fh)
        fh.w("sys/module/vfio_iommu_type1/parameters/allow_unsafe_interrupts", "Y")
        self.assertEqual(vm.preflight(fh.host())["host"]["interruptRemapping"]["status"], "FAIL")

    def test_missing_interrupt_remapping_is_a_warning(self):
        fh = FakeHost(self.t, dmesg="DMAR: IOMMU enabled\n"); gtx1650(fh)
        self.assertEqual(vm.preflight(fh.host())["host"]["interruptRemapping"]["status"], "WARN")

    def test_amd_bus_reset_warns_but_stays_eligible(self):
        fh = FakeHost(self.t)
        fh.dev("0000:03:00.0", "1002", "73bf", "030000", 20, driver="vfio-pci", reset="bus")
        fh.dev("0000:03:00.1", "1002", "ab28", "040300", 20, driver="vfio-pci", reset="bus")
        g = vm.preflight(fh.host())["gpus"][0]
        self.assertEqual(g["checks"]["reset"]["status"], "WARN")
        self.assertTrue(g["eligible"])

    def test_turing_usb_c_functions_go_together(self):
        fh = FakeHost(self.t)
        for fn, dev, cls in (("0", "2182", "030000"), ("1", "1aeb", "040300"), ("2", "1aec", "0c0330"), ("3", "1aed", "0c8000")):
            fh.dev(f"0000:01:00.{fn}", "10de", dev, cls, 14, driver="vfio-pci")
        g = vm.preflight(fh.host())["gpus"][0]
        self.assertTrue(g["eligible"])
        self.assertEqual(len(g["functions"]), 4)

    def test_function_in_another_group_is_refused(self):
        fh = FakeHost(self.t)
        fh.dev("0000:01:00.0", "10de", "1f82", "030000", 12, driver="vfio-pci")
        fh.dev("0000:01:00.1", "10de", "10fa", "040300", 13, driver="vfio-pci")
        self.assertFalse(vm.preflight(fh.host())["gpus"][0]["eligible"])

    def test_plan_refuses_non_gpu_and_bad_address(self):
        fh = FakeHost(self.t); gtx1650(fh)
        with self.assertRaises(vm.Refused):
            vm.plan(fh.host(), "0000:00:17.0")
        with self.assertRaises(vm.Refused):
            vm.plan(fh.host(), "../../etc")


class DiskSafety(unittest.TestCase):
    def test_block_devices_and_outside_paths_are_refused(self):
        with tempfile.TemporaryDirectory() as t:
            state = Path(t) / "state"; state.mkdir()
            for bad in ("/dev/sda", "/dev/nvme0n1p3", "/dev/disk/by-id/ata-WDC"):
                with self.assertRaises(vm.Refused):
                    vm.safe_file(bad, state, "disque", must_exist=False)
            outside = Path(t) / "x.qcow2"; outside.write_text("")
            with self.assertRaises(vm.Refused):
                vm.safe_file(str(outside), state, "disque")
            link = state / "evil.qcow2"
            os.symlink("/dev/null", link)
            with self.assertRaises(vm.Refused):
                vm.safe_file(str(link), state, "disque")
            ok = state / "vm1" / "disk.qcow2"; ok.parent.mkdir(); ok.write_text("")
            self.assertEqual(vm.safe_file(str(ok), state, "disque"), ok)

    def test_vm_names(self):
        for bad in ("../x", "A", "", "x" * 40, "a/b"):
            with self.assertRaises(vm.Refused):
                vm.vm_dir(bad)


class QemuArgv(unittest.TestCase):
    def test_argv(self):
        cfg = {"name": "r1", "dir": "/var/lib/gpubnb/vm/r1", "cpus": 4, "memoryMiB": 8192, "firmware": "uefi",
               "ovmfCode": "/usr/share/OVMF/OVMF_CODE_4M.fd", "iso": "/var/lib/gpubnb/iso/debian.iso", "sshPort": 2222}
        argv = vm.build_argv(cfg, ["0000:01:00.0", "0000:01:00.1"])
        text = " ".join(argv)
        self.assertIn("vfio-pci,host=0000:01:00.0,bus=gpubnb-rp0,addr=0.0,multifunction=on", text)
        self.assertIn("vfio-pci,host=0000:01:00.1,bus=gpubnb-rp0,addr=0.1", text)
        self.assertIn("-sandbox on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny", text)
        # QEMU never drops privileges itself (its seccomp filter kills it on setgid
        # and on the -daemonize fork): launch_vm starts it unprivileged.
        for flag in ("-run-with", "-runas", "-daemonize"):
            self.assertNotIn(flag, argv)
        self.assertIn("gpubnb-r1,process=gpubnb-r1", argv)
        self.assertIn("hostfwd=tcp:127.0.0.1:2222-:22", text)
        self.assertNotIn("romfile", text)
        self.assertNotIn("/dev/", text)
        self.assertNotIn("virtfs", text)
        self.assertNotIn("9p", text)
        self.assertIn("-nodefaults", argv)

    def test_argv_without_gpu_for_vm_cpu(self):
        # Mode vm-cpu : même VM, même sandbox, sans carte ni port PCIe pour elle.
        cfg = {"name": "c1", "dir": "/var/lib/gpubnb/vm/c1", "cpus": 2, "memoryMiB": 4096, "firmware": "uefi",
               "ovmfCode": "/usr/share/OVMF/OVMF_CODE_4M.fd"}
        argv = vm.build_argv(cfg, [])
        text = " ".join(argv)
        self.assertNotIn("vfio-pci", text)
        self.assertNotIn("pcie-root-port", text)
        self.assertIn("-sandbox on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny", text)
        self.assertIn("q35,accel=kvm", text)
        self.assertNotIn("/dev/", text)


class VmCpuCommand(unittest.TestCase):
    """`argv --gpu none` builds a VM without card and only needs /dev/kvm."""

    def run_main(self, root: Path, state: Path) -> tuple[int, str]:
        import contextlib
        import io
        out = io.StringIO()
        cfg = {"name": "c1", "dir": str(state / "c1"), "cpus": 2, "memoryMiB": 2048, "firmware": "bios"}
        with mock.patch.object(vm, "load_vm", lambda name: cfg), contextlib.redirect_stdout(out):
            try:
                code = vm.main(["--root", str(root), "argv", "--name", "c1", "--gpu", "none"])
            except SystemExit as exc:
                code = int(exc.code or 0)
        return code, out.getvalue()

    def test_vm_cpu_argv_with_kvm(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "root"; FakeHost(root)
            code, out = self.run_main(root, Path(t) / "state")
            self.assertEqual(code, 0)
            self.assertNotIn("vfio-pci", out)

    def test_vm_cpu_refused_without_kvm(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "root"; FakeHost(root, kvm=False)
            code, _ = self.run_main(root, Path(t) / "state")
            self.assertNotEqual(code, 0)


FAKE_QEMU = r"""
import os, socket, sys, time
d = sys.argv[1]
if sys.argv[2] == "die":
    print("could not open /dev/vfio/5: Permission denied", file=sys.stderr)
    sys.exit(1)
open(os.path.join(d, "qemu.pid"), "w").write(str(os.getpid()))
s = socket.socket(socket.AF_UNIX); s.bind(os.path.join(d, "qmp.sock")); s.listen(1)
time.sleep(120)
"""


class LaunchAndPid(unittest.TestCase):
    """launch_vm and vm_pid with a stand-in for QEMU (no KVM needed)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name) / "r1"
        self.d.mkdir()
        self.cfg = {"name": "r1", "dir": str(self.d), "memoryMiB": 1024}

    def tearDown(self):
        pid = vm.vm_pid(self.d)
        if pid:
            os.kill(pid, 9)
        self.tmp.cleanup()

    def argv(self, mode):
        return [sys.executable, "-c", FAKE_QEMU, str(self.d), mode, "-name", "gpubnb-r1,process=gpubnb-r1"]

    @unittest.skipIf(os.geteuid() == 0, "as root, launch_vm drops to the VM user")
    def test_launch_waits_for_pid_and_qmp_then_stop_kills(self):
        (self.d / "qemu.pid").write_text("1")  # stale state from a previous run
        started = vm.launch_vm(self.cfg, self.argv("run"), None, wait=20)
        self.assertEqual(vm.vm_pid(self.d), started["pid"])
        self.assertIsNone(started["user"])
        res = vm.stop_vm(self.d, grace=1)
        self.assertTrue(res["stopped"])
        self.assertEqual(res["how"], "SIGKILL après délai")

    @unittest.skipIf(os.geteuid() == 0, "as root, launch_vm drops to the VM user")
    def test_launch_reports_why_qemu_stopped(self):
        with self.assertRaises(vm.Refused) as ctx:
            vm.launch_vm(self.cfg, self.argv("die"), None, wait=20)
        self.assertIn("/dev/vfio/5", str(ctx.exception))

    def test_pid_file_cannot_point_at_another_process(self):
        (self.d / "qemu.pid").write_text(str(os.getpid()))  # this test runner, not the VM
        self.assertIsNone(vm.vm_pid(self.d))
        (self.d / "qemu.pid").write_text("1")
        self.assertIsNone(vm.vm_pid(self.d))


class Parsers(unittest.TestCase):
    def test_kernel_pci_lines(self):
        log = ("[    0.4] pci 0000:01:00.0: [10de:1f82] type 00 class 0x030000 PCIe Legacy Endpoint\n"
               "pci 0000:01:00.1: [10de:10fa] type 00 class 0x040300\n"
               "pci 0000:00:1c.0: [1b36:000c] type 01 class 0x060400 PCIe Root Port\n")
        lines = vm.kernel_pci_lines(log)
        self.assertEqual(lines[0], {"bdf": "0000:01:00.0", "vendorId": "10de", "deviceId": "1f82", "class": "030000"})
        self.assertEqual(len(lines), 3)

    def test_guest_result(self):
        payload = {"gpus": [{"vendorId": "10de", "deviceId": "1f82", "chipFromBoot0": "TU117"}]}
        serial = "noise\n[  12.0] gpubnb: " + vm.GUEST_MARK + json.dumps(payload) + "\nmore\n"
        self.assertEqual(vm.guest_result(serial), payload)
        self.assertIsNone(vm.guest_result("nothing"))

    def test_full_guest_result_has_its_own_serial_port(self):
        serial = Path("/run/r/guest-full.serial.log")
        self.assertEqual(vm.probe_log(serial), Path("/run/r/guest-full.probe.log"))
        bench = vm.Bench.__new__(vm.Bench)
        with mock.patch.object(vm, "first", side_effect=lambda paths: paths[0]), \
                mock.patch.object(vm, "live_medium", return_value="/dev/sr0"):
            argv = bench.guest_argv(["0000:01:00.0"], "full", "kvm", serial, Path("/run/r/q.qmp"))
        ports = [argv[i + 1] for i, x in enumerate(argv) if x == "-serial"]
        self.assertEqual(ports, ["file:/run/r/guest-full.serial.log", "file:/run/r/guest-full.probe.log"])

    def test_qmp_pci_ids(self):
        reply = {"return": [{"bus": 0, "devices": [
            {"id": {"vendor": 0x8086, "device": 0x29c0}},
            {"id": {"vendor": 0x1b36, "device": 0x000c}, "pci_bridge": {"devices": [{"id": {"vendor": 0x10de, "device": 0x1f82}}]}}]}]}
        self.assertIn("10de:1f82", vm.qmp_pci_ids(reply))
        self.assertEqual(vm.qmp_pci_ids(None), [])

    def test_usb_targets_never_internal_disks(self):
        lsblk = {"blockdevices": [
            {"name": "nvme0n1", "path": "/dev/nvme0n1", "type": "disk", "tran": "nvme", "children": [
                {"name": "nvme0n1p1", "path": "/dev/nvme0n1p1", "type": "part", "fstype": "vfat", "label": "SYSTEM"},
                {"name": "nvme0n1p3", "path": "/dev/nvme0n1p3", "type": "part", "fstype": "ntfs", "label": "Windows"}]},
            {"name": "sda", "path": "/dev/sda", "type": "disk", "tran": "sata", "children": [
                {"name": "sda1", "path": "/dev/sda1", "type": "part", "fstype": "exfat", "label": "DATA"}]},
            {"name": "sdb", "path": "/dev/sdb", "type": "disk", "tran": "usb", "children": [
                {"name": "sdb1", "path": "/dev/sdb1", "type": "part", "fstype": "vfat", "label": "GPUBNBVM"}]}]}
        targets = vm.usb_targets(lsblk)
        self.assertEqual([t["path"] for t in targets], ["/dev/sdb1"])

    def test_pci_ids_parser(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "pci.ids"
            p.write_text("# c\n10de  NVIDIA Corporation\n\t1f82  TU117 [GeForce GTX 1650]\n\t\t1043 86c6  sub\nC 00  x\n")
            names = vm.pci_ids_names(p)
            self.assertEqual(names["10de"]["1f82"], "TU117 [GeForce GTX 1650]")


class DataFiles(unittest.TestCase):
    def test_chip_table_sources_and_shape(self):
        data = json.loads((vm.DATA / "nvidia-chips.json").read_text())
        self.assertIn("debSha256", data["sources"]["pciIds"])
        self.assertGreater(len(data["deviceIds"]), 500)
        for dev, entry in data["deviceIds"].items():
            self.assertRegex(dev, r"^[0-9a-f]{4}$")
            self.assertRegex(entry["chip"], r"^(G[KMPVB]\d{3}B?|TU\d{3}|GA\d{3}|AD\d{3})$")


if __name__ == "__main__":
    unittest.main()
