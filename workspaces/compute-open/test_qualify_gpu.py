import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('qualify_gpu', Path(__file__).with_name('qualify-gpu.py'))
qualify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qualify)

GOOD = """backend=opencl-gpu
device=AMD Radeon RX 6600
vendor=AMD
driver=24.0
reported_device_memory_bytes=8589934592
verified_elements=1048576
kernel_duration_ns=21000
"""
IMAGE = "sha256:" + "a" * 64
DEVICE = {"node": "/dev/dri/renderD128", "gid": 109, "mesaDriver": "radeonsi"}
MOBY = {"DockerRootDir": "/var/lib/gpubnb/docker", "Driver": "overlay2",
        "CgroupDriver": "systemd", "CgroupVersion": "2", "OSType": "linux",
        "OperatingSystem": "Debian GNU/Linux 13", "ServerVersion": "test-version",
        "SecurityOptions": ["name=seccomp,profile=builtin"]}


class QualifyTest(unittest.TestCase):
    def test_require_gpu_and_correct_element_count(self):
        self.assertEqual(qualify.parse_probe(GOOD)["backend"], "opencl-gpu")
        for old, bad in [("opencl-gpu", "opencl-cpu"), ("1048576", "0"),
                         ("AMD Radeon RX 6600", "llvmpipe"),
                         ("AMD Radeon RX 6600", "lavapipe"),
                         ("21000", "0"), ("vendor=AMD", "backend=forged")]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                qualify.parse_probe(GOOD.replace(old, bad))

    def test_reject_desktop_or_unconfined_seccomp(self):
        qualify.validate_moby(MOBY)
        for override in [{"OperatingSystem": "Docker Desktop"},
                         {"SecurityOptions": ["name=seccomp,profile=unconfined"]},
                         {"DockerRootDir": "/var/lib/docker"}]:
            with self.assertRaises(ValueError):
                qualify.validate_moby(MOBY | override)

    def test_command_is_exactly_one_device_and_has_no_privilege_or_network(self):
        args = qualify.docker_run("test", IMAGE, DEVICE)
        self.assertIn("--network=none", args)
        self.assertIn("--pull=never", args)
        self.assertIn("--cap-drop=ALL", args)
        self.assertIn("--env=RUSTICL_ENABLE=radeonsi", args)
        self.assertIn("--entrypoint=/opt/gpubnb/opencl-probe", args)
        self.assertEqual(args[-2:], (IMAGE, "gpu"))
        self.assertEqual([x for x in args if x.startswith("--device=")],
                         ["--device=/dev/dri/renderD128:/dev/dri/renderD128:rw"])
        self.assertTrue(all(not a.startswith(("--privileged", "--volume", "--mount")) for a in args))

    def test_refuse_mutable_tag_before_contacting_hardware(self):
        with patch.object(qualify, "render_device") as device:
            with self.assertRaises(ValueError):
                qualify.probe("compute-open:latest", DEVICE["node"])
        device.assert_not_called()

    def test_refuse_missing_render_node_before_docker(self):
        with self.assertRaises(ValueError):
            qualify.render_device("/tmp/renderD128")

    def test_success_has_no_admission(self):
        with patch.object(qualify, "render_device", return_value=DEVICE), \
                patch.object(qualify, "command", side_effect=[json.dumps(MOBY), IMAGE, GOOD, ""]):
            evidence = qualify.probe(IMAGE, DEVICE["node"])
        self.assertEqual(evidence["admission"], "NOT_GRANTED")
        self.assertTrue(evidence["containerAbsent"])

    def test_failed_cleanup_refuses_evidence(self):
        with patch.object(qualify, "render_device", return_value=DEVICE), \
                patch.object(qualify, "command", side_effect=[json.dumps(MOBY), IMAGE, GOOD, "still-running"]):
            with self.assertRaisesRegex(ValueError, "cleanup not confirmed"):
                qualify.probe(IMAGE, DEVICE["node"])


if __name__ == "__main__":
    unittest.main()
