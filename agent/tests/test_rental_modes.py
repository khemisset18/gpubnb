"""Rental modes for every machine and every card (gpubnb_agent.rental_modes).

Fake /sys and /proc trees only: no root, no hardware. Each case is a hardware class
that whole-card rental (vm-gpu) alone left unrentable or a regression guard."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from gpubnb_agent import rental_modes as rm
from gpubnb_agent.nvidia_chips import CHIP_FAMILIES, DEVICE_CHIPS

REPO = Path(__file__).resolve().parents[2]


class Tree:
    """A fake host. `gpu()` adds a display controller with its driver, group and node."""

    def __init__(self, root: Path, *, vmx=True, kvm=True, iommu=True, uefi=True, battery=False, mem_kib=16_303_428):
        self.root = root
        self.iommu = iommu
        self.next_group = 1
        self.w("proc/cpuinfo", "processor\t: 0\nflags\t\t: fpu sse2" + (" vmx" if vmx else "") + "\n"
               "processor\t: 1\nflags\t\t: fpu sse2" + (" vmx" if vmx else "") + "\n")
        self.w("proc/meminfo", f"MemTotal:       {mem_kib} kB\n")
        (root / "sys/bus/pci/devices").mkdir(parents=True, exist_ok=True)
        (root / "sys/kernel/iommu_groups").mkdir(parents=True, exist_ok=True)
        if kvm:
            self.w("dev/kvm", "")
        if uefi:
            (root / "sys/firmware/efi").mkdir(parents=True)
        if battery:
            self.w("sys/class/power_supply/BAT0/type", "Battery")
        self.w("sys/class/power_supply/AC/type", "Mains")

    def w(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def device(self, bdf: str, vendor: str, device: str, klass: str, *, driver=None, group=None,
               boot_vga=None, render=None) -> None:
        base = f"sys/bus/pci/devices/{bdf}"
        self.w(f"{base}/vendor", f"0x{vendor}\n")
        self.w(f"{base}/device", f"0x{device}\n")
        self.w(f"{base}/class", f"0x{klass}\n")
        dev = self.root / base
        if driver:
            target = self.root / "sys/bus/pci/drivers" / driver
            target.mkdir(parents=True, exist_ok=True)
            os.symlink(target, dev / "driver")
        if boot_vga is not None:
            self.w(f"{base}/boot_vga", "1\n" if boot_vga else "0\n")
        if render:
            (dev / "drm" / render).mkdir(parents=True)
            (dev / "drm" / "card0").mkdir(parents=True, exist_ok=True)
        if self.iommu:
            if group is None:
                group = str(self.next_group)
                self.next_group += 1
            gdir = self.root / "sys/kernel/iommu_groups" / group / "devices"
            gdir.mkdir(parents=True, exist_ok=True)
            os.symlink(dev, gdir / bdf)
            os.symlink(self.root / "sys/kernel/iommu_groups" / group, dev / "iommu_group")

    def facts(self, engine="docker") -> rm.HostFacts:
        return rm.collect_linux_facts(self.root, engine=engine)


def mode(entries, name):
    return next(m for m in entries if m["mode"] == name)


class Fixture(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()


class DesktopNvidiaTuring(Fixture):
    """The owner's GTX 1650 (TU117)."""

    def test_isolable_with_iommu_rents_whole_card_and_never_in_container(self):
        t = Tree(self.root)
        t.device("0000:00:02.0", "8086", "3e92", "030000", driver="i915", boot_vga=True, render="renderD128")
        t.device("0000:01:00.0", "10de", "1f82", "030000", driver="nouveau", group="7", boot_vga=False, render="renderD129")
        t.device("0000:01:00.1", "10de", "10fa", "040300", group="7")
        report = rm.evaluate(t.facts())
        card = report["gpus"][1]
        self.assertEqual((card["chip"], card["family"]), ("TU117", "turing"))
        self.assertEqual(mode(card["modes"], "vm-gpu")["status"], rm.READY)
        self.assertEqual(mode(card["modes"], "vm-gpu")["legal"]["matrixStatus"], "CANDIDATE")
        container = mode(card["modes"], "container-gpu")
        self.assertEqual(container["status"], rm.REFUSED)
        self.assertEqual(container["legal"]["matrixStatus"], "UNCERTAIN")
        self.assertEqual(mode(card["modes"], "vm-gpu-venus")["status"], rm.EXPERIMENTAL)
        self.assertEqual(card["bestMode"], "vm-gpu")
        # The iGPU that drives the screen stays rentable in a container.
        igpu = report["gpus"][0]
        self.assertEqual(mode(igpu["modes"], "container-gpu")["status"], rm.READY)
        self.assertEqual(mode(igpu["modes"], "vm-gpu")["status"], rm.READY)  # another card exists
        self.assertIn("gpu_drives_host_display", mode(igpu["modes"], "vm-gpu")["reasons"])

    def test_without_iommu_the_card_waits_for_bios_but_machine_rents_vm_cpu(self):
        t = Tree(self.root, iommu=False)
        t.device("0000:01:00.0", "10de", "1f82", "030000", driver="nouveau", boot_vga=True, render="renderD128")
        report = rm.evaluate(t.facts())
        card = report["gpus"][0]
        self.assertFalse(card["rentableNow"])
        self.assertEqual(mode(card["modes"], "vm-gpu")["status"], rm.NEEDS_ACTION)
        self.assertIn("iommu_off", mode(card["modes"], "vm-gpu")["reasons"])
        self.assertEqual(report["machine"]["bestMode"], "vm-cpu")
        self.assertTrue(report["machine"]["rentableNow"])

    def test_proprietary_driver_refused_in_container_but_vm_judged_on_open_stack(self):
        t = Tree(self.root)
        t.device("0000:01:00.0", "10de", "1f82", "030000", driver="nvidia", boot_vga=False, render="renderD128")
        card = rm.evaluate(t.facts())["gpus"][0]
        self.assertEqual(card["stack"], "nvidia-geforce-titan/proprietary-driver")
        self.assertEqual(mode(card["modes"], "container-gpu")["status"], rm.REFUSED)
        vm = mode(card["modes"], "vm-gpu")
        self.assertEqual(vm["legal"]["stack"], "nvidia-maxwell2-to-blackwell/nouveau-nvk-licence.nvidia")
        self.assertEqual(vm["status"], rm.READY)


class OldNvidiaKepler(Fixture):
    def test_gt710_without_iommu_rents_in_container_with_free_microcode(self):
        t = Tree(self.root, iommu=False, uefi=False)
        t.device("0000:01:00.0", "10de", "128b", "030000", driver="nouveau", boot_vga=True, render="renderD128")
        card = rm.evaluate(t.facts())["gpus"][0]
        self.assertEqual(card["family"], "kepler")
        container = mode(card["modes"], "container-gpu")
        self.assertEqual(container["status"], rm.READY)
        self.assertEqual(container["legal"]["matrixStatus"], "CANDIDATE")
        self.assertTrue(card["rentableNow"])
        self.assertTrue(any("horloges" in c for c in container["caveats"]))

    def test_unknown_nvidia_chip_is_treated_as_the_restrictive_stack(self):
        t = Tree(self.root)
        t.device("0000:01:00.0", "10de", "ffff", "030000", driver="nouveau", render="renderD128")
        card = rm.evaluate(t.facts())["gpus"][0]
        self.assertIsNone(card["chip"])
        self.assertEqual(mode(card["modes"], "container-gpu")["status"], rm.REFUSED)


class AmdWithoutIommu(Fixture):
    def test_rx6600_on_old_board_rents_in_container(self):
        t = Tree(self.root, iommu=False, uefi=False)
        t.device("0000:03:00.0", "1002", "73ff", "030000", driver="amdgpu", boot_vga=True, render="renderD128")
        card = rm.evaluate(t.facts())["gpus"][0]
        self.assertEqual(card["bestMode"], "container-gpu")
        self.assertEqual(mode(card["modes"], "container-gpu")["status"], rm.READY)
        self.assertEqual(mode(card["modes"], "vm-gpu")["status"], rm.NEEDS_ACTION)

    def test_card_bound_to_vfio_needs_its_open_driver_for_container(self):
        t = Tree(self.root)
        t.device("0000:03:00.0", "1002", "73ff", "030000", driver="vfio-pci", boot_vga=False)
        card = rm.evaluate(t.facts())["gpus"][0]
        container = mode(card["modes"], "container-gpu")
        self.assertEqual(container["status"], rm.NEEDS_ACTION)
        self.assertIn("driver_not_open:vfio-pci", container["reasons"])

    def test_pre_gcn_radeon_has_no_licence_row(self):
        t = Tree(self.root)
        t.device("0000:03:00.0", "1002", "6779", "030000", driver="radeon", render="renderD128")
        card = rm.evaluate(t.facts())["gpus"][0]
        container = mode(card["modes"], "container-gpu")
        self.assertEqual(container["status"], rm.REFUSED)
        self.assertIn("no_licence_row_for_this_hardware", container["reasons"])


class HybridLaptop(Fixture):
    def test_dgpu_sharing_its_group_falls_back_and_igpu_rents_in_container(self):
        t = Tree(self.root, battery=True)
        t.device("0000:00:02.0", "8086", "9a49", "030000", driver="i915", boot_vga=True, render="renderD128")
        t.device("0000:00:01.0", "8086", "9a09", "060400", group="2")
        t.device("0000:00:1f.3", "8086", "a0c8", "040300", group="2")  # host audio, same group
        t.device("0000:01:00.0", "10de", "1f99", "030200", driver="nouveau", group="2", boot_vga=False, render="renderD129")
        report = rm.evaluate(t.facts())
        self.assertTrue(report["host"]["hybridGraphics"])
        dgpu = report["gpus"][1]
        vm = mode(dgpu["modes"], "vm-gpu")
        self.assertEqual(vm["status"], rm.UNAVAILABLE)
        self.assertEqual(vm["reasons"], ["iommu_group_shared:0000:00:1f.3"])
        igpu = report["gpus"][0]
        self.assertEqual(mode(igpu["modes"], "container-gpu")["status"], rm.READY)
        self.assertTrue(report["notes"])


class MachinesWithoutGpu(Fixture):
    def test_no_virtualisation_no_engine(self):
        t = Tree(self.root, vmx=False, kvm=False, iommu=False)
        report = rm.evaluate(t.facts(engine=None))
        self.assertEqual(report["gpus"], [])
        self.assertEqual(mode(report["machine"]["modes"], "vm-cpu")["status"], rm.NEEDS_ACTION)
        self.assertEqual(mode(report["machine"]["modes"], "container-cpu")["status"], rm.NEEDS_ACTION)
        self.assertFalse(report["machine"]["rentableNow"])

    def test_cpu_container_without_vt_x(self):
        t = Tree(self.root, vmx=False, kvm=False)
        report = rm.evaluate(t.facts())
        self.assertEqual(report["machine"]["bestMode"], "container-cpu")

    def test_too_little_memory(self):
        t = Tree(self.root, mem_kib=3 * 1024 * 1024)
        report = rm.evaluate(t.facts())
        self.assertEqual(mode(report["machine"]["modes"], "vm-cpu")["status"], rm.UNAVAILABLE)

    def test_windows_host_is_sent_to_gpubnb_os(self):
        facts = rm.HostFacts(os="windows", arch="x86_64", cpu_count=8, memory_mib=16384, cpu_virtualisation=True,
                             kvm_device=False, iommu_groups=0, uefi=True, battery=False, container_engine=None)
        vm_cpu = mode(rm.evaluate(facts)["machine"]["modes"], "vm-cpu")
        self.assertEqual(vm_cpu["status"], rm.NEEDS_ACTION)
        self.assertIn("host_os_windows", vm_cpu["reasons"])
        self.assertTrue(any("boot-switch" in a for a in vm_cpu["actions"]))

    def test_unknown_vendor_is_never_offered_with_its_gpu(self):
        t = Tree(self.root)
        t.device("0000:05:00.0", "1a03", "2000", "030000", driver="ast", boot_vga=True)
        report = rm.evaluate(t.facts())
        card = report["gpus"][0]
        self.assertEqual(mode(card["modes"], "container-gpu")["status"], rm.REFUSED)
        self.assertEqual(mode(card["modes"], "vm-gpu")["legal"]["matrixStatus"], "NOT_COVERED")
        self.assertEqual(mode(card["modes"], "vm-gpu")["status"], rm.REFUSED)
        self.assertTrue(report["machine"]["rentableNow"])


class LaunchFlags(unittest.TestCase):
    def test_one_render_node_only(self):
        flags = rm.container_gpu_flags("renderD129", 105)
        devices = [f for f in flags if f.startswith("--device")]
        self.assertEqual(devices, ["--device=/dev/dri/renderD129"])
        self.assertNotIn("--device=/dev/kfd", flags)
        self.assertNotIn("--privileged", flags)
        self.assertIn("--cap-drop=ALL", flags)
        self.assertIn("--group-add=105", flags)
        for bad in ("card0", "renderD", "../renderD1", "renderD1;x"):
            with self.assertRaises(ValueError):
                rm.container_gpu_flags(bad, 105)
        with self.assertRaises(ValueError):
            rm.container_gpu_flags("renderD128", 0)

    def test_format_report_is_text(self):
        facts = rm.HostFacts(os="linux", arch="x86_64", cpu_count=4, memory_mib=8192, cpu_virtualisation=True,
                             kvm_device=True, iommu_groups=0, uefi=False, battery=False, container_engine="podman")
        text = rm.format_report(rm.evaluate(facts))
        self.assertIn("vm-cpu", text)
        self.assertIn("NO-GO", text)


class SourcesStayInSync(unittest.TestCase):
    def test_legal_matrix_equals_admission_matrix(self):
        matrix = json.loads((REPO / "compliance/marketplace/admission-matrix.json").read_text())
        table: dict[str, dict[str, str]] = {}
        for row in matrix["rows"]:
            stack = row["id"].split("/", 1)[1]
            table.setdefault(stack, {})[row["model"]] = row["status"]
        for stack, models in rm.LEGAL_MATRIX.items():
            self.assertEqual(table.get(stack), models, stack)

    def test_nvidia_tables_equal_their_sources(self):
        chips = json.loads((REPO / "gpubnb-os/vm-gpu/data/nvidia-chips.json").read_text())
        self.assertEqual(DEVICE_CHIPS, {k: v["chip"] for k, v in chips["deviceIds"].items()})
        gens = json.loads((REPO / "gpubnb-os/gpu-bench/bench/nvidia-generations.json").read_text())
        self.assertEqual(CHIP_FAMILIES, {c: f["id"] for f in gens["families"] for c in f["chips"]})


if __name__ == "__main__":
    unittest.main()
