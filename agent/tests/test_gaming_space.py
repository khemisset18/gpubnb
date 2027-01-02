from __future__ import annotations

import subprocess
import unittest
from unittest import mock

from gpubnb_agent import gaming_space
from gpubnb_agent.gaming_seccomp import EXTRA, PROFILE
from gpubnb_agent.workspace_gateway import CONTAINER_PREFIX, PROXY_PREFIX

IMAGE = "ghcr.io/khemisset18/gpubnb-gaming@sha256:" + "a" * 64
GPU = "GPU-12345678-aaaa-bbbb-cccc-1234567890ab"
ONE = [{"gpuVendor": "NVIDIA", "gpuUuid": GPU}, {"gpuVendor": "INTEL", "gpuUuid": "igpu"}]
SPACE = CONTAINER_PREFIX + "abc123"


class Docker:
    def __init__(self, guard_ready: bool = True) -> None:
        self.calls: list[list[str]] = []
        self.guard_ready = guard_ready

    def __call__(self, args: list[str], timeout: int = 30, check: bool = True):
        self.calls.append(args)
        return subprocess.CompletedProcess(args, 0 if args[0] != "exec" or self.guard_ready else 1, "", "")

    def runs(self) -> list[list[str]]:
        return [call for call in self.calls if call[0] == "run"]


class GamingSpaceTests(unittest.TestCase):
    def launch(self, docker: Docker, installed=ONE, gpus=(GPU,)) -> None:
        gaming_space.launch(docker, SPACE, "volume", "internal", IMAGE, list(gpus), installed)

    def test_the_space_starts_only_behind_a_ready_network_guard(self) -> None:
        docker = Docker()
        self.launch(docker)
        guard, space = docker.runs()
        self.assertIn(f"container:{guard[guard.index('--name') + 1]}", space)
        self.assertLess(docker.calls.index(["exec", "gpubnb-guard-abc123", "test", "-f", "/tmp/guard-ready"]), docker.calls.index(space))
        blocked = Docker(guard_ready=False)
        with mock.patch.object(gaming_space, "GUARD_TIMEOUT_SECONDS", -1), self.assertRaisesRegex(RuntimeError, "guard_missing"):
            self.launch(blocked)
        self.assertEqual(len(blocked.runs()), 1)

    def test_the_space_has_no_privilege_and_only_the_guard_sets_the_network(self) -> None:
        docker = Docker()
        self.launch(docker)
        guard, space = docker.runs()
        for command in (guard, space, gaming_space.health_command(IMAGE, GPU, ONE)):
            for flag in ("--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges"):
                self.assertIn(flag, command)
            self.assertFalse({"-p", "--publish", "--privileged"} & set(command))
            self.assertFalse(any("docker.sock" in part for part in command))
            self.assertLessEqual({part for part in command if part.startswith(("--volume=", "-v"))}, {"--volume=/usr/lib/wsl:/usr/lib/wsl:ro"})
        self.assertIn("--cap-add=NET_ADMIN", guard)
        self.assertEqual([part for part in guard if part.startswith("--dns")], ["--dns=1.1.1.1", "--dns=9.9.9.9"])
        self.assertFalse(any("cap-add" in part for part in space))

    def test_the_card_is_given_only_when_it_is_the_leased_one_and_alone(self) -> None:
        for installed, gpus in ((ONE, []), ([], [GPU]), (ONE, ["GPU-other"]), ([*ONE, {"gpuVendor": "NVIDIA", "gpuUuid": "GPU-2"}], [GPU])):
            docker = Docker()
            with self.assertRaisesRegex(RuntimeError, "exact_single_gpu"):
                self.launch(docker, installed, gpus)
            self.assertEqual(docker.calls, [])

    def test_only_the_pinned_official_image_is_a_gaming_space(self) -> None:
        self.assertTrue(gaming_space.is_gaming(IMAGE, "gaming"))
        for slug, window in (("gaming", "gaming"), ("cloud-desktop", "bureau"), ("creator", "creation"), ("video", "video"), ("audio", "audio"),
                             ("developer", "code"), ("data", "donnees"), ("ai", "ia"), ("security-lab", "securite"), ("mobile", "mobile"), ("cad", "plans")):
            self.assertTrue(gaming_space.is_gaming(IMAGE, slug))
            docker = Docker()
            gaming_space.launch(docker, SPACE, "volume", "internal", IMAGE, [GPU], ONE, workspace_slug=slug)
            self.assertIn(f"--env=GPUBNB_SPACE={window}", docker.runs()[1])
        for image, slug in ((IMAGE, "compute"), (IMAGE.replace("khemisset18", "someone"), "gaming"),
                            ("ghcr.io/khemisset18/gpubnb-gaming:latest", "gaming")):
            self.assertFalse(gaming_space.is_gaming(image, slug))

    def test_a_running_space_is_recognised_by_its_leased_card(self) -> None:
        answer = lambda text: lambda args, **_: subprocess.CompletedProcess(args, 0, text, "")
        label = '{"%s":"%s"}' % (gaming_space.CARD_LABEL, GPU)
        self.assertEqual(gaming_space.attached_card(answer(label + '|[{"PathOnHost":"/dev/dxg"}]'), SPACE), {GPU})
        for text in ("null|null", label + "|null", 'null|[{"PathOnHost":"/dev/dxg"}]', "", "[]|[]"):
            self.assertIsNone(gaming_space.attached_card(answer(text), SPACE))

    def test_cleanup_is_complete_only_when_guard_and_network_are_gone(self) -> None:
        self.assertFalse(gaming_space.cleanup(Docker(), SPACE))
        gone = lambda args, **_: subprocess.CompletedProcess(args, 1, "", "")
        self.assertTrue(gaming_space.cleanup(gone, SPACE))
        self.assertFalse(gaming_space.GUARD_PREFIX.startswith((CONTAINER_PREFIX, PROXY_PREFIX)))

    def test_the_relaxed_list_adds_only_what_the_inner_sandbox_needs(self) -> None:
        self.assertEqual(PROFILE["defaultAction"], "SCMP_ACT_ERRNO")
        self.assertEqual(set(EXTRA), {"clone", "clone3", "unshare", "mount", "umount2", "pivot_root", "setns", "mount_setattr"})


if __name__ == "__main__":
    unittest.main()
