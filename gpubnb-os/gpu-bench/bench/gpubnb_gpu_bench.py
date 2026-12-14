#!/usr/bin/env python3
"""GPUbnb GPU qualification bench (Zero Royalty), first target: NVIDIA Turing (GTX 1660).

Runs on the GPUbnb bench live system (Debian, root). For each requested nouveau mode
it loads the driver, records which firmware files the kernel actually read, and
measures what the open stack does on the card:

  nofw    every NVIDIA firmware file hidden (tmpfs over firmware/nvidia): only code
          under a free licence runs on the GPU;
  signed  nouveau without GSP, with the NVIDIA-signed ACR/GR/SEC2 firmware
          (NvGspRm=0);
  gsp     nouveau with the GSP-RM firmware (NvGspRm=1).

Measures: model, VRAM, driver and firmware, NVK (Vulkan), OpenCL (Rusticl on
nouveau and on Zink, PoCL as CPU reference), IREE and CubeCL on Vulkan, compute and
bandwidth, temperatures and a stability run, isolation (cgroup device policy,
namespaces, VRAM residue between processes), KVM/VFIO eligibility. Writes a JSON
and Markdown report with every log and a SHA256SUMS file.

Safety: never formats, partitions or writes to an internal disk. Its only write
outside RAM is the report directory, on a vfat/exFAT partition of a USB disk
(lsblk TRAN=usb). Firmware masking, module loading and the optional VFIO trial
only change the running live system; a reboot undoes them.

It never declares a configuration commercially qualified: at best a mode is a
"technical candidate" whose legal qualification remains open.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

VERSION = "1.0.0"
HERE = Path(__file__).resolve().parent
LIB = Path(os.environ.get("GPUBNB_BENCH_LIB", "/opt/gpubnb/bench"))
NOUVEAU_ICD_NAMES = ("nouveau_icd.x86_64.json", "nouveau_icd.json")
ICD_DIRS = ("/usr/share/vulkan/icd.d", "/etc/vulkan/icd.d")
USB_LABELS = ("GPUBNBBENCH", "GPUBNB", "VENTOY")
MODES = ("nofw", "signed", "gsp")

# PCI device ids of Turing TU116/TU117 boards (pci.ids); the authoritative chip
# name comes from nouveau ("NVIDIA TU116 (168000a1)").
TURING_16_SERIES = {
    "2182": "GeForce GTX 1660 Ti",
    "2184": "GeForce GTX 1660",
    "21c4": "GeForce GTX 1660 SUPER",
    "2187": "GeForce GTX 1650 SUPER",
    "1f82": "GeForce GTX 1650",
}


# --------------------------------------------------------------------------- utils

def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read(path: Path | str, default: str = "") -> str:
    try:
        return Path(path).read_text(errors="replace").strip()
    except OSError:
        return default


def kv_lines(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        if "=" in line and not line.startswith("json="):
            key, _, value = line.partition("=")
            if re.fullmatch(r"[A-Za-z0-9_.-]+", key.strip()):
                out[key.strip()] = value.strip()
    return out


def json_line(text: str):
    for line in reversed(text.splitlines()):
        if line.startswith("json="):
            try:
                return json.loads(line[5:])
            except json.JSONDecodeError:
                return None
    return None


class Runner:
    """Runs commands with a timeout and keeps every output as a log file."""

    def __init__(self, logdir: Path, dry: bool = False):
        self.logdir = logdir
        self.logdir.mkdir(parents=True, exist_ok=True)
        self.count = 0
        self.dry = dry

    def run(self, name: str, cmd: list[str], timeout: int = 120, env: dict | None = None) -> dict:
        self.count += 1
        log = self.logdir / f"{self.count:03d}-{re.sub(r'[^A-Za-z0-9_.-]+', '_', name)}.log"
        full_env = dict(os.environ)
        full_env.update(env or {})
        start = time.monotonic()
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=full_env, errors="replace")
            rc, out, err = proc.returncode, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired as e:
            rc, out, err = 124, (e.stdout or "") if isinstance(e.stdout, str) else "", f"timeout after {timeout}s"
        except FileNotFoundError as e:
            rc, out, err = 127, "", str(e)
        seconds = round(time.monotonic() - start, 2)
        env_note = " ".join(f"{k}={v}" for k, v in (env or {}).items())
        log.write_text(f"$ {env_note} {' '.join(cmd)}\n# rc={rc} seconds={seconds}\n--- stdout\n{out}\n--- stderr\n{err}\n")
        return {"name": name, "cmd": cmd, "env": env or {}, "rc": rc, "stdout": out, "stderr": err, "seconds": seconds, "log": log.name}


def status(ok: bool | None) -> str:
    return "PASS" if ok is True else ("FAIL" if ok is False else "SKIP")


# ------------------------------------------------------------------ hardware view

def pci_devices(sysfs: Path = Path("/sys")) -> list[dict]:
    devices = []
    base = sysfs / "bus/pci/devices"
    for dev in sorted(base.glob("*")) if base.is_dir() else []:
        driver = dev / "driver"
        group = dev / "iommu_group"
        devices.append({
            "bdf": dev.name,
            "vendor": read(dev / "vendor").lower().removeprefix("0x"),
            "device": read(dev / "device").lower().removeprefix("0x"),
            "class": read(dev / "class").lower().removeprefix("0x"),
            "subsystemVendor": read(dev / "subsystem_vendor").lower().removeprefix("0x"),
            "subsystemDevice": read(dev / "subsystem_device").lower().removeprefix("0x"),
            "driver": os.path.basename(os.readlink(driver)) if driver.is_symlink() else None,
            "iommuGroup": os.path.basename(os.readlink(group)) if group.is_symlink() else None,
            "resetMethod": read(dev / "reset_method") or None,
            "bootVga": read(dev / "boot_vga") or None,
        })
    return devices


def gpus(devices: list[dict]) -> list[dict]:
    return [d for d in devices if d["class"].startswith("03")]


def nvidia_gpus(devices: list[dict]) -> list[dict]:
    return [d for d in gpus(devices) if d["vendor"] == "10de"]


def chip_from_kernel_log(log: str, bdf: str) -> dict | None:
    """nouveau prints `nouveau 0000:01:00.0: NVIDIA TU116 (168000a1)`."""
    pattern = re.compile(r"nouveau " + re.escape(bdf) + r": NVIDIA ([A-Z0-9]+) \(([0-9a-f]{8})\)")
    found = pattern.findall(log)
    if not found:
        return None
    name, boot0 = found[-1]
    return {"chip": name, "boot0": boot0, "chipset": hex((int(boot0, 16) >> 20) & 0x1FF)}


def vram_from_kernel_log(log: str, bdf: str) -> int | None:
    found = re.findall(r"nouveau " + re.escape(bdf) + r": fb: (\d+) MiB", log)
    return int(found[-1]) if found else None


def family_for(chip: str | None, generations: dict) -> dict | None:
    if not chip:
        return None
    for family in generations["families"]:
        if chip in family["chips"]:
            return family
    return None


FW_PATTERNS = (
    ("loaded", re.compile(r"Loading firmware from (\S+)")),
    ("loaded", re.compile(r"direct-loading (\S+)")),
    ("missing", re.compile(r"Direct firmware load for (\S+) failed with error (-?\d+)")),
)


def firmware_events(log: str) -> list[dict]:
    events, seen = [], set()
    for line in log.splitlines():
        for kind, pattern in FW_PATTERNS:
            m = pattern.search(line)
            if m:
                name = m.group(1)
                name = re.sub(r"^.*?/firmware/(updates/)?([0-9.]+[^/]*/)?", "", name)
                key = (kind, name)
                if key not in seen:
                    seen.add(key)
                    events.append({"event": kind, "file": name})
    return events


def nouveau_lines(log: str, bdf: str) -> list[str]:
    return [l for l in log.splitlines() if f"nouveau {bdf}" in l or "nouveau:" in l]


def firmware_inventory(fw_root: Path, chip: str | None) -> list[dict]:
    """Hash every NVIDIA firmware file the chip could load (its directory and the
    tu102 GSP images it links to)."""
    out = []
    if not chip:
        return out
    dirs = {fw_root / "nvidia" / chip.lower()}
    if chip.startswith("TU") or chip.startswith("GA"):
        dirs.add(fw_root / "nvidia/tu102/gsp")
    for d in sorted(dirs):
        if not d.exists():
            continue
        for path in sorted(p for p in d.rglob("*") if p.is_file()):
            rel = str(path.relative_to(fw_root))
            real = path.resolve()
            out.append({"file": rel, "sha256": sha256_file(real), "bytes": real.stat().st_size,
                        "target": str(real.relative_to(fw_root.resolve())) if real != path else None})
    return out


def hwmon(sysfs_dev: Path) -> dict:
    out = {}
    for mon in sorted(sysfs_dev.glob("hwmon/hwmon*")):
        name = read(mon / "name")
        for item in sorted(mon.glob("*_input")):
            value = read(item)
            if value.lstrip("-").isdigit():
                v = int(value)
                key = item.name.removesuffix("_input")
                if key.startswith("temp"):
                    out[f"{name}.{key}_c"] = v / 1000
                elif key.startswith("power"):
                    out[f"{name}.{key}_w"] = v / 1e6
                elif key.startswith("fan"):
                    out[f"{name}.{key}_rpm"] = v
                elif key.startswith("in"):
                    out[f"{name}.{key}_mv"] = v
    return out


def vulkan_devices(text: str) -> list[dict]:
    """Parse `vulkaninfo --summary`."""
    devices, current = [], None
    for line in text.splitlines():
        if re.match(r"^GPU\d+:", line.strip()):
            current = {}
            devices.append(current)
            continue
        if current is not None:
            m = re.match(r"^\s*([A-Za-z]+)\s*=\s*(.*)$", line)
            if m:
                current[m.group(1)] = m.group(2).strip()
    return devices


def vulkan_heaps(text: str) -> list[dict]:
    """Parse memory heaps from full `vulkaninfo` text."""
    heaps, current = [], None
    for line in text.splitlines():
        s = line.strip()
        if re.match(r"^memoryHeaps\[\d+\]:", s):
            current = {"size": None, "deviceLocal": False}
            heaps.append(current)
        elif current is not None:
            m = re.match(r"^size\s*=\s*(\d+)", s)
            if m and current["size"] is None:
                current["size"] = int(m.group(1))
            if "MEMORY_HEAP_DEVICE_LOCAL_BIT" in s:
                current["deviceLocal"] = True
            if s.startswith("memoryTypes") :
                current = None
    return heaps


def find_icd(name_options=NOUVEAU_ICD_NAMES) -> str | None:
    for d in ICD_DIRS:
        for name in name_options:
            p = Path(d) / name
            if p.exists():
                return str(p)
    return None


def vk_env(icd: str | None) -> dict:
    return {"VK_DRIVER_FILES": icd, "VK_ICD_FILENAMES": icd} if icd else {}


# ------------------------------------------------------------------- USB output

def usb_targets(lsblk_json: dict) -> list[dict]:
    """vfat/exFAT partitions whose parent disk is on the USB transport."""
    disks = {}

    def walk(nodes, parent=None):
        for n in nodes:
            n = dict(n)
            n["_parent"] = parent
            disks[n.get("name")] = n
            walk(n.get("children") or [], n)

    walk(lsblk_json.get("blockdevices", []))
    out = []
    for n in disks.values():
        parent = n["_parent"]
        disk = n if n.get("type") == "disk" else parent
        while disk is not None and disk.get("type") != "disk":
            disk = disk["_parent"]
        if disk is None or (disk.get("tran") or "").lower() != "usb":
            continue
        if (n.get("fstype") or "").lower() not in ("vfat", "exfat"):
            continue
        label = (n.get("label") or "").upper()
        out.append({"path": n.get("path"), "label": label, "fstype": n.get("fstype"),
                    "mountpoints": [m for m in (n.get("mountpoints") or []) if m],
                    "disk": disk.get("path"), "preferred": label in USB_LABELS})
    out.sort(key=lambda t: (not t["preferred"], t["path"] or ""))
    return out


def save_to_usb(report_dir: Path, runner: Runner) -> dict:
    lsblk = runner.run("lsblk-usb", ["lsblk", "-J", "-o", "NAME,PATH,TYPE,TRAN,RM,FSTYPE,LABEL,MOUNTPOINTS"], 30)
    try:
        targets = usb_targets(json.loads(lsblk["stdout"] or "{}"))
    except json.JSONDecodeError:
        targets = []
    if not targets:
        return {"saved": False, "reason": "aucune partition vfat/exFAT sur un disque USB"}
    target = targets[0]
    mount_dir = Path("/run/gpubnb-usb")
    mounted_here = False
    if target["mountpoints"]:
        mount_dir = Path(target["mountpoints"][0])
        runner.run("remount-usb-rw", ["mount", "-o", "remount,rw", str(mount_dir)], 30)
    else:
        mount_dir.mkdir(parents=True, exist_ok=True)
        r = runner.run("mount-usb", ["mount", "-o", "rw,noatime", target["path"], str(mount_dir)], 30)
        if r["rc"] != 0:
            return {"saved": False, "reason": "montage refusé", "target": target}
        mounted_here = True
    dest = mount_dir / "GPUbnb-rapports" / report_dir.name
    try:
        shutil.copytree(report_dir, dest)
        os.sync()
        ok = (dest / "SHA256SUMS").exists()
    except OSError as error:
        return {"saved": False, "reason": str(error), "target": target}
    finally:
        if mounted_here:
            runner.run("umount-usb", ["umount", str(mount_dir)], 60)
    return {"saved": ok, "target": target, "directory": str(Path("GPUbnb-rapports") / report_dir.name)}


# ------------------------------------------------------------------ the bench

class Bench:
    def __init__(self, args):
        self.args = args
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.out = Path(args.output) / f"gpubnb-bench-{stamp}-{socket.gethostname()}"
        self.out.mkdir(parents=True, exist_ok=True)
        self.runner = Runner(self.out / "logs")
        self.generations = json.loads((HERE / "nvidia-generations.json").read_text())
        self.report: dict = {"tool": "gpubnb-gpu-bench", "version": VERSION, "started": now(), "modes": {}, "errors": []}
        self.fw_root = Path(args.firmware_root)
        self.sealed = False

    # -- helpers
    def say(self, msg: str) -> None:
        line = f"[gpubnb-bench {time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        if not self.sealed:  # SHA256SUMS covers the report as written; later lines go to the console only
            with open(self.out / "progress.log", "a") as fh:
                fh.write(line + "\n")

    def dmesg(self) -> str:
        return self.runner.run("dmesg", ["dmesg", "--kernel"], 30)["stdout"]

    def error(self, where: str, what: str) -> None:
        self.report["errors"].append({"where": where, "what": what})
        self.say(f"ERREUR {where}: {what}")

    # -- system identity
    def system(self) -> dict:
        r = self.runner.run
        cmdline = read("/proc/cmdline")
        sb = self.runner.run("mokutil-sb", ["mokutil", "--sb-state"], 10)
        info = {
            "hostname": socket.gethostname(),
            "kernel": platform.release(),
            "kernelVersion": read("/proc/version"),
            "cmdline": cmdline,
            "liveSystem": Path("/run/live").exists() or "boot=live" in cmdline,
            "cpu": next((l.split(":", 1)[1].strip() for l in read("/proc/cpuinfo").splitlines() if l.startswith("model name")), None),
            "cpuVirtualisation": sorted({f for l in read("/proc/cpuinfo").splitlines() if l.startswith("flags") for f in l.split() if f in ("vmx", "svm")}),
            "memTotalKiB": next((int(l.split()[1]) for l in read("/proc/meminfo").splitlines() if l.startswith("MemTotal")), None),
            "secureBoot": (sb["stdout"] or sb["stderr"]).strip() or None,
            "osRelease": read("/etc/os-release"),
            "efi": Path("/sys/firmware/efi").exists(),
        }
        pkgs = r("dpkg-versions", ["dpkg-query", "-W", "-f", "${Package}\t${Version}\t${Section}\n"], 30)
        wanted = re.compile(r"^(linux-image|firmware-|mesa-|libvulkan|vulkan-tools|clinfo|pocl|ocl-icd|libdrm|python3-pyopencl|python3-numpy|qemu-system|bubblewrap|systemd\b)")
        info["packages"] = [dict(zip(("package", "version", "section"), l.split("\t"))) for l in pkgs["stdout"].splitlines() if wanted.match(l)]
        info["nonMainPackages"] = [dict(zip(("package", "version", "section"), l.split("\t"))) for l in pkgs["stdout"].splitlines()
                                    if "\t" in l and (l.split("\t")[2].startswith("non-free") or l.split("\t")[2].startswith("contrib"))]
        return info

    # -- nouveau control
    def unbind_consoles(self) -> None:
        for vt in sorted(Path("/sys/class/vtconsole").glob("vtcon*")):
            if "frame buffer" in read(vt / "name") and read(vt / "bind") == "1":
                try:
                    (vt / "bind").write_text("0")
                except OSError as e:
                    self.error("vtconsole", str(e))

    def unload_nouveau(self) -> bool:
        if not Path("/sys/module/nouveau").exists():
            return True
        self.unbind_consoles()
        self.runner.run("modprobe-r-nouveau", ["modprobe", "-r", "nouveau"], 120)
        return not Path("/sys/module/nouveau").exists()

    def fw_dir(self) -> Path:
        return (self.fw_root / "nvidia").resolve()

    def mask_firmware(self, mask: bool) -> bool:
        target = self.fw_dir()
        mounted = any(l.split()[1] == str(target) for l in read("/proc/mounts").splitlines() if len(l.split()) > 1)
        if mask and not mounted:
            if not target.exists():
                return True  # nothing to hide
            r = self.runner.run("mask-nvidia-firmware", ["mount", "-t", "tmpfs", "-o", "ro,size=64k,mode=0555", "gpubnb-fw-mask", str(target)], 30)
            return r["rc"] == 0
        if not mask and mounted:
            r = self.runner.run("unmask-nvidia-firmware", ["umount", str(target)], 30)
            return r["rc"] == 0
        return True

    def firmware_debug(self) -> None:
        control = Path("/sys/kernel/debug/dynamic_debug/control")
        if not control.exists():
            self.runner.run("mount-debugfs", ["mount", "-t", "debugfs", "debugfs", "/sys/kernel/debug"], 10)
        try:
            control.write_text("file drivers/base/firmware_loader/main.c +p\n")
        except OSError as e:
            self.error("dyndbg", f"journal des firmwares incomplet : {e}")

    def load_nouveau(self, gsp: bool, bdf: str) -> dict:
        before = len(self.dmesg().splitlines())
        self.firmware_debug()
        r = self.runner.run("modprobe-nouveau", ["modprobe", "nouveau", f"config=NvGspRm={1 if gsp else 0}"], 180)
        render = None
        for _ in range(60):
            nodes = sorted(Path(f"/sys/bus/pci/devices/{bdf}/drm").glob("renderD*"))
            if nodes:
                render = f"/dev/dri/{nodes[0].name}"
                break
            time.sleep(1)
        time.sleep(3)
        log_lines = self.dmesg().splitlines()[before:]
        log = "\n".join(log_lines)
        (self.out / "logs" / f"kernel-{'gsp' if gsp else 'nogsp'}-{int(time.time())}.log").write_text(log + "\n")
        return {"modprobeRc": r["rc"], "renderNode": render, "kernelLog": log}

    # -- measurements
    def vulkan(self, icd: str | None) -> dict:
        env = vk_env(icd)
        summary = self.runner.run("vulkaninfo-summary", ["vulkaninfo", "--summary"], 60, env)
        full = self.runner.run("vulkaninfo-full", ["vulkaninfo"], 90, env)
        devs = vulkan_devices(summary["stdout"])
        heaps = vulkan_heaps(full["stdout"])
        nvk = [d for d in devs if "NVK" in d.get("driverID", "") or "nvk" in d.get("driverName", "").lower()]
        return {"rc": summary["rc"], "devices": devs, "nvk": bool(nvk),
                "deviceLocalHeapBytes": max((h["size"] or 0 for h in heaps if h["deviceLocal"]), default=None),
                "log": summary["log"], "stderrTail": summary["stderr"][-600:]}

    def opencl(self, label: str, env: dict, device_type: str = "gpu") -> dict:
        lst = self.runner.run(f"clinfo-{label}", ["clinfo", "-l"], 60, env)
        run = self.runner.run(f"opencl-{label}", [sys.executable, str(LIB / "opencl_bench.py"), "run", "--device-type", device_type], 300, env)
        return {"platforms": lst["stdout"].strip(), "rc": run["rc"], "results": json_line(run["stdout"]), "log": run["log"],
                "ok": run["rc"] == 0, "stderrTail": run["stderr"][-600:]}

    def iree(self, icd: str | None) -> dict:
        env = vk_env(icd) | {"PATH": f"/opt/gpubnb/venv/bin:{os.environ.get('PATH', '')}", "PYTHONPATH": str(LIB)}
        py = "/opt/gpubnb/venv/bin/python3" if Path("/opt/gpubnb/venv/bin/python3").exists() else sys.executable
        smoke = self.runner.run("iree-smoke-vulkan", [py, str(LIB / "iree_smoke.py"), "vulkan"], 300, env)
        bench = self.runner.run("iree-matmul-vulkan", [py, str(LIB / "iree_bench.py"), "vulkan"], 600, env)
        return {"smokeOk": smoke["rc"] == 0, "device": kv_lines(smoke["stdout"]).get("vulkan_device"),
                "matmul": json_line(bench["stdout"]), "ok": smoke["rc"] == 0 and bench["rc"] == 0,
                "logs": [smoke["log"], bench["log"]], "stderrTail": (smoke["stderr"] + bench["stderr"])[-600:]}

    def cubecl(self, icd: str | None, kind: str = "discrete", elements: int = 1 << 22, name: str = "cubecl") -> dict:
        probe = LIB / "gpubnb-cubecl-probe"
        r = self.runner.run(name, [str(probe), kind, str(elements)], 300, vk_env(icd))
        values = kv_lines(r["stdout"])
        return {"ok": r["rc"] == 0 and values.get("cubecl_probe") == "ok", "values": values, "log": r["log"], "stderrTail": r["stderr"][-600:]}

    def isolation(self, icd: str | None, render: str | None, opencl_env: dict | None) -> dict:
        out: dict = {}
        if render and Path(render).exists():
            st = Path(render).stat()
            out["renderNode"] = {"path": render, "mode": oct(st.st_mode & 0o777), "gid": st.st_gid}
        probe = [str(LIB / "gpubnb-cubecl-probe"), "discrete", "65536"]
        env_args = [f"--setenv={k}={v}" for k, v in vk_env(icd).items()]
        if render and shutil.which("systemd-run"):
            # Opening the node is what a tenant process needs first: the cgroup device
            # policy must refuse it unless the node is allowed.
            opener = ["sh", "-c", f"exec 3<>{render}"]
            closed = self.runner.run("cgroup-open-closed", ["systemd-run", "--wait", "--pipe", "--quiet", "-p", "DevicePolicy=closed", *opener], 60)
            allowed = self.runner.run("cgroup-open-allowed", ["systemd-run", "--wait", "--pipe", "--quiet", "-p", "DevicePolicy=closed",
                                                              "-p", f"DeviceAllow={render} rw", *opener], 60)
            # The refusal only counts when the unit ran: a missing D-Bus also exits non-zero.
            out["cgroupOpenOk"] = allowed["rc"] == 0 and closed["rc"] != 0 and "bus" not in closed["stderr"].lower()
        if render and icd and shutil.which("systemd-run"):
            closed = self.runner.run("cgroup-device-closed", ["systemd-run", "--wait", "--pipe", "--quiet", "-p", "DevicePolicy=closed", *env_args, *probe], 120)
            allowed = self.runner.run("cgroup-device-allowed", ["systemd-run", "--wait", "--pipe", "--quiet", "-p", "DevicePolicy=closed",
                                                                 "-p", f"DeviceAllow={render} rw", *env_args, *probe], 180)
            out["cgroupDenied"] = closed["rc"] != 0 and "bus" not in closed["stderr"].lower()
            out["cgroupAllowed"] = allowed["rc"] == 0
            out["cgroupOk"] = out["cgroupDenied"] and out["cgroupAllowed"]
        if render and shutil.which("bwrap"):
            base = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--unshare-all", "--die-with-parent"]
            hidden = self.runner.run("namespace-no-gpu", [*base, "sh", "-c", "ls /dev/dri 2>/dev/null | wc -l"], 30)
            out["namespaceHidden"] = hidden["rc"] == 0 and hidden["stdout"].strip() == "0"
            if icd:
                shown = self.runner.run("namespace-one-gpu", [*base, "--dev-bind", render, render, *probe], 180, vk_env(icd))
            else:
                shown = self.runner.run("namespace-one-node", [*base, "--dev-bind", render, render, "sh", "-c", f"exec 3<>{render}"], 30)
            out["namespaceSingleGpu"] = shown["rc"] == 0
            out["namespaceOk"] = out["namespaceHidden"] and out["namespaceSingleGpu"]
        if opencl_env is not None:
            size = str(self.args.residue_mib)
            w = self.runner.run("vram-residue-write", [sys.executable, str(LIB / "opencl_bench.py"), "residue-write", size], 120, opencl_env)
            rd = self.runner.run("vram-residue-read", [sys.executable, str(LIB / "opencl_bench.py"), "residue-read", size], 120, opencl_env)
            res = json_line(rd["stdout"]) or {}
            out["vramResidue"] = {"writeRc": w["rc"], "readRc": rd["rc"], **res}
            if w["rc"] == 0 and rd["rc"] == 0 and "residueHits" in res:
                out["vramResidueOk"] = res["residueHits"] == 0
        return out

    def stability(self, bdf: str, icd: str | None, seconds: int) -> dict:
        samples: list[dict] = []
        stop = threading.Event()
        sysdev = Path(f"/sys/bus/pci/devices/{bdf}")

        def sampler():
            while not stop.is_set():
                samples.append({"t": round(time.monotonic() - t0, 1), **hwmon(sysdev)})
                stop.wait(5)

        before = len(self.dmesg().splitlines())
        t0 = time.monotonic()
        th = threading.Thread(target=sampler, daemon=True)
        th.start()
        runs = failures = 0
        while time.monotonic() - t0 < seconds:
            r = self.cubecl(icd, "discrete", 1 << 22, name="stability-cubecl")
            runs += 1
            failures += 0 if r["ok"] else 1
            if failures >= 3:
                break
        stop.set()
        th.join(timeout=10)
        new = self.dmesg().splitlines()[before:]
        errors = [l for l in new if re.search(r"nouveau.*(fault|error|timeout|hang|fail|lockup|reset)", l, re.I)]
        temps = [v for s in samples for k, v in s.items() if k.endswith("_c")]
        return {"seconds": round(time.monotonic() - t0), "runs": runs, "failures": failures, "kernelErrors": errors[:50],
                "samples": samples, "maxTempC": max(temps) if temps else None,
                "ok": runs > 0 and failures == 0 and not errors}

    # -- VFIO
    def vfio_view(self, bdf: str | None, devices: list[dict]) -> dict:
        groups = Path("/sys/kernel/iommu_groups")
        view = {
            "kvm": Path("/dev/kvm").exists(),
            "iommuGroups": len(list(groups.glob("*"))) if groups.exists() else 0,
            "cmdlineIommu": [w for w in read("/proc/cmdline").split() if "iommu" in w],
        }
        if not bdf:
            return view
        dev = next((d for d in devices if d["bdf"] == bdf), None)
        if not dev or not dev["iommuGroup"]:
            view["eligible"] = False
            view["reason"] = "IOMMU inactif ou absent (VT-d/AMD-Vi désactivé dans le BIOS, ou paramètre noyau manquant)"
            return view
        members = [d for d in devices if d["iommuGroup"] == dev["iommuGroup"]]
        slot = bdf.rsplit(".", 1)[0]
        foreign = [d for d in members if d["bdf"].rsplit(".", 1)[0] != slot and not d["class"].startswith("0604")]
        view.update({
            "group": dev["iommuGroup"],
            "members": [{k: m[k] for k in ("bdf", "vendor", "device", "class", "driver")} for m in members],
            "resetMethod": dev["resetMethod"],
            "eligible": view["kvm"] and not foreign,
            "reason": None if not foreign else "le groupe IOMMU contient d'autres périphériques que la carte : attribution isolée impossible sans ACS",
        })
        return view

    def vfio_try(self, bdf: str, view: dict) -> dict:
        """Binds the whole IOMMU group to vfio-pci, starts QEMU with the GPU for 20 s,
        then gives the functions back to their drivers. Only on request."""
        if not view.get("eligible"):
            return {"tried": False, "reason": view.get("reason") or "non éligible"}
        if not self.unload_nouveau():
            return {"tried": False, "reason": "nouveau ne se décharge pas"}
        self.runner.run("modprobe-vfio-pci", ["modprobe", "vfio-pci"], 30)
        members = [m["bdf"] for m in view["members"] if not m["class"].startswith("0604")]
        original = {m["bdf"]: m["driver"] for m in view["members"]}
        result: dict = {"tried": True, "functions": members}
        try:
            for f in members:
                p = Path(f"/sys/bus/pci/devices/{f}")
                if (p / "driver").exists():
                    (p / "driver/unbind").write_text(f)
                (p / "driver_override").write_text("vfio-pci")
                Path("/sys/bus/pci/drivers_probe").write_text(f)
            bound = {f: os.path.basename(os.readlink(f"/sys/bus/pci/devices/{f}/driver")) if Path(f"/sys/bus/pci/devices/{f}/driver").exists() else None for f in members}
            result["bound"] = bound
            qemu = shutil.which("qemu-system-x86_64")
            if qemu and all(v == "vfio-pci" for v in bound.values()):
                devs = []
                for f in members:
                    devs += ["-device", f"vfio-pci,host={f}"]
                cmd = ["timeout", "--preserve-status", "20", qemu, "-machine", "q35,accel=kvm", "-m", "512", "-nodefaults",
                       "-display", "none", "-serial", "none", *devs]
                r = self.runner.run("qemu-vfio", cmd, 60)
                # timeout(1) stops QEMU with SIGTERM after 20 s: 143 means it ran with the GPU attached.
                result["qemuRc"] = r["rc"]
                result["qemuStderr"] = r["stderr"][-1500:]
                result["ok"] = r["rc"] in (0, 143) and "vfio" not in r["stderr"].lower()
            else:
                result["ok"] = False
        except OSError as error:
            result["ok"] = False
            result["error"] = str(error)
        finally:
            for f in members:
                p = Path(f"/sys/bus/pci/devices/{f}")
                try:
                    if (p / "driver").exists():
                        (p / "driver/unbind").write_text(f)
                    (p / "driver_override").write_text("\n")
                    Path("/sys/bus/pci/drivers_probe").write_text(f)
                except OSError:
                    pass
            result["restoredDrivers"] = original
        return result

    # -- legal view of one mode
    def legal(self, mode: str, events: list[dict], inventory: list[dict]) -> dict:
        loaded = sorted({e["file"] for e in events if e["event"] == "loaded" and e["file"].startswith("nvidia/")})
        missing = sorted({e["file"] for e in events if e["event"] == "missing" and e["file"].startswith("nvidia/")})
        by_file = {i["file"]: i for i in inventory}
        lic = self.generations["licences"]["LICENCE.nvidia"]
        files = [{"file": f, "sha256": (by_file.get(f) or {}).get("sha256"), "licence": "LicenseRef-LICENCE.nvidia", "rental": lic["rental"]} for f in loaded]
        if mode == "nofw" and not loaded:
            verdict = "Aucun firmware NVIDIA chargé : seul du code sous licence libre (noyau GPL-2.0, Mesa MIT) s'exécute."
            blocked = False
        elif loaded:
            verdict = ("Firmware NVIDIA chargé sous LICENCE.nvidia (sha256 " + lic["sha256"][:12] + "…) : « " + lic["rentalQuote"]
                       + " » et usage limité à l'entreprise du client (2.1.1). Location commerciale refusée par le profil Zero Royalty.")
            blocked = True
        else:
            verdict = "Aucun chargement de firmware observé dans le journal : preuve juridique incomplète."
            blocked = None
        return {"nvidiaFirmwareLoaded": files, "nvidiaFirmwareMissing": missing, "blockedByLicence": blocked, "verdict": verdict}

    # -- one mode
    def run_mode(self, mode: str, gpu: dict) -> dict:
        bdf = gpu["bdf"]
        self.say(f"=== Mode {mode} sur {bdf}")
        res: dict = {"mode": mode, "started": now()}
        if not self.unload_nouveau():
            res["skipped"] = "nouveau ne peut pas être déchargé : redémarrer pour tester ce mode"
            return res
        if not self.mask_firmware(mode == "nofw"):
            res["skipped"] = "impossible de masquer les firmwares NVIDIA"
            return res
        load = self.load_nouveau(gsp=(mode == "gsp"), bdf=bdf)
        log = load.pop("kernelLog")
        res.update(load)
        res["chip"] = chip_from_kernel_log(log, bdf)
        res["vramMiB"] = vram_from_kernel_log(log, bdf)
        res["nouveauLog"] = nouveau_lines(log, bdf)[:120]
        res["firmwareEvents"] = firmware_events(log)
        res["gspActive"] = bool(re.search(r"gsp: .*(RM version|570\.|535\.)", log)) or any("gsp" in e["file"] and e["event"] == "loaded" for e in res["firmwareEvents"])
        res["grUnavailable"] = "gr: firmware unavailable" in log
        res["driver"] = os.path.basename(os.readlink(f"/sys/bus/pci/devices/{bdf}/driver")) if Path(f"/sys/bus/pci/devices/{bdf}/driver").exists() else None
        res["hwmonIdle"] = hwmon(Path(f"/sys/bus/pci/devices/{bdf}"))
        icd = find_icd()
        res["vulkan"] = self.vulkan(icd)
        if res["vulkan"]["nvk"]:
            res["cubecl"] = self.cubecl(icd)
            res["iree"] = self.iree(icd)
        rusticl = {"OCL_ICD_VENDORS": "/etc/OpenCL/vendors/rusticl.icd"}
        res["opencl"] = {
            "rusticl-nouveau": self.opencl("rusticl-nouveau", rusticl | {"RUSTICL_ENABLE": "nouveau"}),
            "rusticl-zink": self.opencl("rusticl-zink", rusticl | {"RUSTICL_ENABLE": "zink"} | vk_env(icd)),
        }
        cl_env = next((rusticl | {"RUSTICL_ENABLE": k.split("-")[1]} | vk_env(icd) for k, v in res["opencl"].items() if v["ok"]), None)
        res["isolation"] = self.isolation(icd, res.get("renderNode"), cl_env)
        if res["vulkan"]["nvk"] and self.args.duration > 0:
            self.say(f"Stabilité : {self.args.duration} s de calcul continu")
            res["stability"] = self.stability(bdf, icd, self.args.duration)
        res["firmwareInventory"] = firmware_inventory(self.fw_root, (res["chip"] or {}).get("chip"))
        res["legal"] = self.legal(mode, res["firmwareEvents"], res["firmwareInventory"])
        res["technical"] = self.technical(res)
        res["finished"] = now()
        self.say(f"Mode {mode} : technique={res['technical']['summary']} ; bloqué par licence={res['legal']['blockedByLicence']}")
        return res

    @staticmethod
    def technical(res: dict) -> dict:
        checks = {
            "driverNouveau": res.get("driver") == "nouveau",
            "vulkanNvk": res.get("vulkan", {}).get("nvk", False),
            "cubecl": (res.get("cubecl") or {}).get("ok"),
            "iree": (res.get("iree") or {}).get("ok"),
            "opencl": any(v.get("ok") for v in (res.get("opencl") or {}).values()) if res.get("opencl") else None,
            "stability": (res.get("stability") or {}).get("ok"),
            "isolationCgroup": ((res.get("isolation") or {}).get("cgroupOk") and (res.get("isolation") or {}).get("cgroupOpenOk")) if (res.get("isolation") or {}).get("cgroupOk") is not None else (res.get("isolation") or {}).get("cgroupOpenOk"),
            "isolationNamespace": (res.get("isolation") or {}).get("namespaceOk"),
            "isolationVramResidue": (res.get("isolation") or {}).get("vramResidueOk"),
        }
        compute = checks["vulkanNvk"] and checks["cubecl"] and checks["iree"]
        complete = compute and all(checks[k] is True for k in ("stability", "isolationCgroup", "isolationNamespace", "isolationVramResidue"))
        return {"checks": {k: status(v) for k, v in checks.items()},
                "summary": "candidat-technique" if complete else ("calcul-fonctionnel" if compute else "pas-de-calcul")}

    # -- generic (non NVIDIA) path, used in CI and for other vendors
    def run_generic(self) -> dict:
        self.say("Aucune carte NVIDIA : vérification de la chaîne ouverte sur le premier périphérique Vulkan disponible")
        res: dict = {"mode": "generic", "started": now()}
        res["vulkan"] = self.vulkan(None)
        kind = "cpu" if all(d.get("deviceType", "").endswith("CPU") for d in res["vulkan"]["devices"]) else "default"
        res["cubecl"] = self.cubecl(None, kind, 1 << 20)
        res["iree"] = self.iree(None)
        res["opencl"] = {"rusticl-llvmpipe": self.opencl("rusticl-llvmpipe", {"OCL_ICD_VENDORS": "/etc/OpenCL/vendors/rusticl.icd", "RUSTICL_ENABLE": "llvmpipe"}, "all"),
                         "pocl": self.opencl("pocl", {"OCL_ICD_VENDORS": "/etc/OpenCL/vendors/pocl.icd"}, "cpu")}
        nodes = sorted(Path("/dev/dri").glob("renderD*")) + sorted(Path("/dev/dri").glob("card*")) if Path("/dev/dri").exists() else []
        render = str(nodes[0]) if nodes else None
        res["isolation"] = self.isolation(None, render, None)
        checks = {
            "vulkanDevice": bool(res["vulkan"]["devices"]),
            "cubecl": res["cubecl"]["ok"],
            "iree": res["iree"]["ok"],
            "opencl": all(o["ok"] for o in res["opencl"].values()),
            "isolationCgroup": res["isolation"].get("cgroupOpenOk"),
            "isolationNamespace": res["isolation"].get("namespaceOk"),
        }
        res["technical"] = {"checks": {k: status(v) for k, v in checks.items()},
                            "summary": "chaine-ouverte-ok" if all(v is True for v in checks.values()) else "chaine-ouverte-incomplete"}
        res["finished"] = now()
        return res

    # -- whole run
    def run(self) -> int:
        self.say(f"GPUbnb GPU bench {VERSION} ; rapport dans {self.out}")
        self.report["system"] = self.system()
        if not self.report["system"]["liveSystem"] and not self.args.allow_installed:
            self.error("safety", "système installé détecté : utilisez la clé live, ou --allow-installed (aucune modification de disque n'est faite, mais nouveau sera rechargé)")
            return self.finish(2)
        devices = pci_devices()
        self.report["pci"] = gpus(devices)
        nv = nvidia_gpus(devices)
        self.report["nvidiaGpus"] = [dict(d, marketingName=TURING_16_SERIES.get(d["device"])) for d in nv]
        lspci = self.runner.run("lspci", ["lspci", "-nnk", "-D"], 30)
        self.report["lspciLog"] = lspci["log"]
        if nv:
            gpu = nv[0]
            if len(nv) > 1:
                self.error("pci", f"{len(nv)} cartes NVIDIA : seule {gpu['bdf']} est testée")
            for mode in self.args.modes:
                try:
                    self.report["modes"][mode] = self.run_mode(mode, gpu)
                except Exception as error:  # keep the other modes and the report
                    self.error(f"mode {mode}", f"{type(error).__name__}: {error}")
            self.mask_firmware(False)
            chip = next((m.get("chip") for m in self.report["modes"].values() if m.get("chip")), None)
            self.report["chip"] = chip
            self.report["family"] = family_for((chip or {}).get("chip"), self.generations)
            self.report["vfio"] = self.vfio_view(gpu["bdf"], pci_devices())
            if self.args.vfio_try:
                self.report["vfio"]["trial"] = self.vfio_try(gpu["bdf"], self.report["vfio"])
        else:
            self.report["modes"]["generic"] = self.run_generic()
            self.report["vfio"] = self.vfio_view(None, devices)
        self.report["decision"] = self.decision()
        return self.finish(0)

    def decision(self) -> dict:
        modes = {k: v for k, v in self.report["modes"].items() if k in MODES}
        if not modes:
            return {"commercialQualification": "NON", "reason": "aucune carte NVIDIA testée"}
        clean_and_working = [k for k, v in modes.items() if v.get("legal", {}).get("blockedByLicence") is False
                             and v.get("technical", {}).get("summary") == "candidat-technique"]
        working = [k for k, v in modes.items() if v.get("technical", {}).get("summary") in ("candidat-technique", "calcul-fonctionnel")]
        if clean_and_working:
            reason = (f"Mode(s) {', '.join(clean_and_working)} : calcul, stabilité et isolation vérifiés sans firmware NVIDIA. "
                      "Candidat technique ; la qualification exige encore la revue juridique, l'ISO reproductible et l'admission au registre.")
            return {"commercialQualification": "CANDIDAT", "reason": reason}
        if working:
            return {"commercialQualification": "NON",
                    "reason": f"Le calcul fonctionne en mode {', '.join(working)}, mais uniquement avec un firmware NVIDIA sous LICENCE.nvidia (« No Rental »)."}
        return {"commercialQualification": "NON", "reason": "Aucun mode n'a fourni de calcul GPU."}

    def finish(self, code: int) -> int:
        self.report["finished"] = now()
        (self.out / "report.json").write_text(json.dumps(self.report, indent=2, ensure_ascii=False) + "\n")
        (self.out / "RAPPORT.md").write_text(render_markdown(self.report))
        self.say(f"Rapport écrit : {self.out}")
        self.sealed = True
        files = sorted(p for p in self.out.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
        (self.out / "SHA256SUMS").write_text("".join(f"{sha256_file(p)}  {p.relative_to(self.out)}\n" for p in files))
        if not self.args.no_usb:
            saved = save_to_usb(self.out, self.runner)
            deadline = time.monotonic() + self.args.wait_usb
            while not saved.get("saved") and time.monotonic() < deadline:
                self.say("Clé non inscriptible : branchez une clé USB FAT32 ou exFAT (nommée GPUBNB de préférence) ; nouvel essai dans 10 s")
                time.sleep(10)
                saved = save_to_usb(self.out, self.runner)
            self.report["usb"] = saved
            self.say("Rapport copié sur la clé USB : " + saved.get("directory", "") if saved.get("saved") else f"Rapport NON copié sur USB : {saved.get('reason')}")
        print(f"GPUBNB_BENCH_DECISION {self.report.get('decision', {}).get('commercialQualification', 'NON')}", flush=True)
        return code


# ----------------------------------------------------------------- Markdown

def render_markdown(r: dict) -> str:
    s = r.get("system", {})
    lines = [f"# Rapport GPUbnb · banc de qualification GPU ({r.get('version')})", "",
             f"- Début : {r.get('started')} · fin : {r.get('finished')}",
             f"- Noyau : {s.get('kernel')} · Secure Boot : {s.get('secureBoot')} · système live : {s.get('liveSystem')}",
             f"- Processeur : {s.get('cpu')} · virtualisation : {', '.join(s.get('cpuVirtualisation') or []) or 'non'}", ""]
    d = r.get("decision", {})
    lines += ["## Décision", "", f"**Qualification commerciale : {d.get('commercialQualification', 'NON')}.** {d.get('reason', '')}", "",
              "Ce banc ne déclare jamais une configuration qualifiée : il fournit des preuves techniques. "
              "La qualification exige aussi les preuves juridiques et l'admission au registre (docs/compliance/FINAL_GO_NO_GO.md).", ""]
    for g in r.get("nvidiaGpus", []):
        lines.append(f"- Carte : `{g['bdf']}` PCI `10de:{g['device']}` ({g.get('marketingName') or 'modèle à lire dans lspci'}), sous-système `{g['subsystemVendor']}:{g['subsystemDevice']}`")
    chip = r.get("chip") or {}
    if chip:
        fam = r.get("family") or {}
        lines.append(f"- Puce : {chip.get('chip')} (chipset {chip.get('chipset')}) · famille : {fam.get('id')} · NVK : {fam.get('nvk')} · reclocking : {fam.get('reclocking')}")
    lines.append("")
    for name, m in r.get("modes", {}).items():
        lines += [f"## Mode `{name}`", ""]
        if m.get("skipped"):
            lines += [f"Non exécuté : {m['skipped']}", ""]
            continue
        if "technical" in m:
            lines.append("| Contrôle | Résultat |")
            lines.append("|---|---|")
            for k, v in m["technical"]["checks"].items():
                lines.append(f"| {k} | {v} |")
            lines.append("")
        lines.append(f"- Pilote : {m.get('driver')} · nœud : {m.get('renderNode')} · VRAM (noyau) : {m.get('vramMiB')} Mio · GSP actif : {m.get('gspActive')} · moteur graphique sans firmware : {m.get('grUnavailable')}")
        vk = m.get("vulkan") or {}
        for dev in vk.get("devices", []):
            lines.append(f"- Vulkan : {dev.get('deviceName')} · {dev.get('driverName')} {dev.get('driverInfo', '')} · API {dev.get('apiVersion')} · conformité {dev.get('conformanceVersion')}")
        if vk.get("deviceLocalHeapBytes"):
            lines.append(f"- Mémoire locale Vulkan : {vk['deviceLocalHeapBytes'] / 2**30:.2f} Gio")
        cc = (m.get("cubecl") or {}).get("values") or {}
        if cc:
            lines.append(f"- CubeCL : axpy {cc.get('cubecl_axpy_gbps')} Go/s · FMA {cc.get('cubecl_fma_gflops')} GFLOP/s")
        mm = (m.get("iree") or {}).get("matmul") or {}
        if mm:
            lines.append(f"- IREE (Vulkan) : matmul {mm.get('n')}² {mm.get('gflops')} GFLOP/s · exact : {mm.get('ok')}")
        for label, o in (m.get("opencl") or {}).items():
            for res in o.get("results") or []:
                if "error" in res:
                    lines.append(f"- OpenCL {label} : {res.get('device')} : erreur {res['error']}")
                else:
                    lines.append(f"- OpenCL {label} : {res.get('device')} · SGEMM {res.get('sgemmGflops')} GFLOP/s · copie {res.get('copyGBps')} Go/s · exact : {res.get('vaddOk') and res.get('sgemmOk')}")
            if not o.get("results"):
                lines.append(f"- OpenCL {label} : aucun périphérique GPU")
        st = m.get("stability") or {}
        if st:
            lines.append(f"- Stabilité : {st.get('runs')} passes en {st.get('seconds')} s, {st.get('failures')} échec(s), {len(st.get('kernelErrors') or [])} erreur(s) noyau, température max {st.get('maxTempC')} °C")
        iso = m.get("isolation") or {}
        if iso:
            lines.append(f"- Isolation : ouverture du nœud par cgroup {status(iso.get('cgroupOpenOk'))} · calcul sous cgroup {status(iso.get('cgroupOk'))} · espaces de noms {status(iso.get('namespaceOk'))} · résidus VRAM entre processus {status(iso.get('vramResidueOk'))} ({(iso.get('vramResidue') or {}).get('residueHits')} mots retrouvés)")
        lg = m.get("legal") or {}
        if lg:
            lines += ["", f"**Licences** : {lg.get('verdict')}", ""]
            for f in lg.get("nvidiaFirmwareLoaded", []):
                lines.append(f"  - `{f['file']}` sha256 `{(f.get('sha256') or 'inconnu')[:16]}…` · {f['licence']} · location : {f['rental']}")
        lines.append("")
    v = r.get("vfio") or {}
    lines += ["## KVM / VFIO", "", f"- /dev/kvm : {v.get('kvm')} · groupes IOMMU : {v.get('iommuGroups')} · groupe de la carte : {v.get('group')} · réinitialisation : {v.get('resetMethod')}",
              f"- Attribution VFIO possible : {v.get('eligible')} {('· ' + v['reason']) if v.get('reason') else ''}"]
    if v.get("trial"):
        t = v["trial"]
        lines.append(f"- Essai QEMU avec la carte attribuée : {status(t.get('ok')) if t.get('tried') else 'non tenté (' + str(t.get('reason')) + ')'}")
    lines.append("")
    if r.get("errors"):
        lines += ["## Erreurs", ""] + [f"- {e['where']} : {e['what']}" for e in r["errors"]] + [""]
    nonmain = (r.get("system") or {}).get("nonMainPackages") or []
    lines += ["## Paquets hors Debian main présents sur le système de test", ""]
    lines += [f"- {p['package']} {p['version']} ({p['section']})" for p in nonmain] or ["- aucun"]
    lines += ["", "Toutes les sorties de commandes sont dans `logs/` ; `SHA256SUMS` couvre chaque fichier du rapport.", ""]
    return "\n".join(lines)


def parse_args(argv=None):
    cmdline = read("/proc/cmdline")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--modes", default="nofw,signed,gsp", help="modes nouveau, dans cet ordre (nofw,signed,gsp)")
    p.add_argument("--duration", type=int, default=600, help="durée du test de stabilité par mode, en secondes (0 : aucun)")
    p.add_argument("--residue-mib", type=int, default=256)
    p.add_argument("--vfio-try", action="store_true", help="essai réel d'attribution VFIO à une VM QEMU (non persistant)")
    p.add_argument("--output", default="/run/gpubnb-bench")
    p.add_argument("--firmware-root", default="/lib/firmware")
    p.add_argument("--no-usb", action="store_true", help="ne pas copier le rapport sur la clé USB")
    p.add_argument("--wait-usb", type=int, default=0, help="attendre jusqu'à N secondes une clé USB inscriptible pour le rapport")
    p.add_argument("--allow-installed", action="store_true", help="autoriser l'exécution hors du système live")
    p.add_argument("--from-cmdline", action="store_true", help="lire gpubnb.duration=, gpubnb.modes=, gpubnb.vfio=try sur la ligne de commande du noyau")
    a = p.parse_args(argv)
    if a.from_cmdline:
        for word in cmdline.split():
            key, _, value = word.partition("=")
            if key == "gpubnb.duration" and value.isdigit():
                a.duration = int(value)
            elif key == "gpubnb.modes" and value:
                a.modes = value
            elif key == "gpubnb.vfio" and value == "try":
                a.vfio_try = True
    a.modes = [m for m in a.modes.split(",") if m]
    bad = [m for m in a.modes if m not in MODES]
    if bad:
        p.error(f"modes inconnus : {bad}")
    return a


def main(argv=None) -> int:
    args = parse_args(argv)
    if os.geteuid() != 0:
        print("Le banc doit être lancé en root sur la clé live GPUbnb.", file=sys.stderr)
        return 2
    return Bench(args).run()


if __name__ == "__main__":
    sys.exit(main())
