#!/usr/bin/env python3
"""Read-only evidence runner except for one disposable, local Moby container."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import uuid

DOCKER = ("docker", "--host", "unix:///var/run/docker.sock")
DRIVERS = {("0x1002", "amdgpu"): "radeonsi", ("0x8086", "i915"): "iris",
           ("0x8086", "xe"): "iris"}
IMAGE_ID = re.compile(r"sha256:[a-f0-9]{64}")
DIGEST = re.compile(r"[a-z0-9][a-z0-9./:_-]*@sha256:[a-f0-9]{64}")
SOFTWARE = re.compile(r"llvmpipe|lavapipe|softpipe|swrast|swiftshader|pocl|software", re.I)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def render_device(raw):
    node = Path(raw)
    require(sys.platform.startswith("linux") and
            re.fullmatch(r"/dev/dri/renderD[0-9]+", str(node)),
            "expected one native Linux /dev/dri/renderD<number> node")
    st = node.lstat()
    require(stat.S_ISCHR(st.st_mode), "render node must be a character device, not a symlink")
    sys_node = Path("/sys/class/drm") / node.name
    require((sys_node / "dev").read_text().strip() ==
            f"{os.major(st.st_rdev)}:{os.minor(st.st_rdev)}", "render node does not match sysfs")
    pci = (sys_node / "device").resolve(strict=True)
    require(re.fullmatch(r"[a-f0-9]{4}:[a-f0-9]{2}:[a-f0-9]{2}\.[0-7]", pci.name),
            "render node is not a PCI GPU")
    vendor = (pci / "vendor").read_text().strip()
    model = (pci / "device").read_text().strip()
    driver = (pci / "driver").resolve(strict=True).name
    require((vendor, driver) in DRIVERS, "unqualified kernel driver (only AMD amdgpu and Intel i915/xe candidates)")
    return {"node": str(node), "pci": pci.name, "vendor": vendor, "device": model,
            "kernelDriver": driver, "mesaDriver": DRIVERS[vendor, driver], "gid": st.st_gid}


def validate_moby(info):
    require(info.get("DockerRootDir") == "/var/lib/gpubnb/docker" and
            info.get("Driver") == "overlay2" and info.get("CgroupDriver") == "systemd" and
            str(info.get("CgroupVersion")) == "2" and info.get("OSType") == "linux" and
            "desktop" not in str(info.get("OperatingSystem", "")).lower() and
            any("name=seccomp" in item and "profile=unconfined" not in item
                for item in info.get("SecurityOptions", [])),
            "not the expected local GPUbnb OS Moby profile")


def parse_probe(output):
    fields = {}
    for line in output.splitlines():
        key, sep, value = line.partition("=")
        require(sep and key not in fields and 0 < len(value) <= 256, "invalid or duplicate probe output")
        fields[key] = value
    require(fields.get("backend") == "opencl-gpu" and fields.get("verified_elements") == "1048576",
            "GPU computation not proven")
    require(all(fields.get(key) for key in ("device", "vendor", "driver")) and
            not SOFTWARE.search(" ".join(fields[key] for key in ("device", "vendor", "driver"))),
            "software or unidentified renderer")
    for key in ("reported_device_memory_bytes", "kernel_duration_ns"):
        require(fields.get(key, "").isdecimal() and int(fields[key]) > 0, "missing probe measurement")
    return fields


def docker_run(name, image, device):
    return (*DOCKER, "run", "--rm", "--pull=never", "--name", name,
            "--network=none", "--read-only", "--cap-drop=ALL",
            "--security-opt=no-new-privileges", "--pids-limit=64", "--memory=1g", "--cpus=1",
            "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=64m",
            "--user=65532:65532", f"--group-add={device['gid']}",
            f"--device={device['node']}:{device['node']}:rw",
            "--env=OCL_ICD_VENDORS=/etc/OpenCL/vendors/rusticl.icd",
            f"--env=RUSTICL_ENABLE={device['mesaDriver']}",
            "--entrypoint=/opt/gpubnb/opencl-probe", image, "gpu")


def command(args, timeout=15):
    result = subprocess.run(args, text=True, capture_output=True, timeout=timeout, check=True)
    return result.stdout


def probe(image, raw):
    require(DIGEST.fullmatch(image) or IMAGE_ID.fullmatch(image), "an exact OCI manifest digest or local image ID is required")
    device = render_device(raw)
    info = json.loads(command((*DOCKER, "info", "--format", "{{json .}}")))
    validate_moby(info)
    local_id = command((*DOCKER, "image", "inspect", "--format", "{{.Id}}", image)).strip()
    require(IMAGE_ID.fullmatch(local_id) and (not IMAGE_ID.fullmatch(image) or local_id == image),
            "reviewed image must already exist locally")
    name = "gpubnb-open-qualification-" + uuid.uuid4().hex[:16]
    try:
        fields = parse_probe(command(docker_run(name, image, device), timeout=120))
    finally:
        remaining = command((*DOCKER, "ps", "-aq", "--filter", f"name=^/{name}$"))
        require(not remaining.strip(), f"probe cleanup not confirmed; do not start a rental; inspect {name}")
    return {"scope": "physical-opencl-probe-only", "admission": "NOT_GRANTED",
            "engine": info["ServerVersion"], "image": image, "localImageId": local_id,
            "hardware": device, "result": fields, "containerAbsent": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, help="already installed reviewed image name@sha256:digest or local sha256:id")
    parser.add_argument("--render-node", required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(probe(args.image, args.render_node), sort_keys=True))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"qualification_refused: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
