from __future__ import annotations

import unittest

from gpubnb_agent import studio_space
from gpubnb_agent.runner import workspace_health_command
from gpubnb_agent.workspace_gateway import GPU_ATTACHED_WORKSPACE_SLUGS

IMAGE = "ghcr.io/khemisset18/gpubnb-studio@sha256:" + "a" * 64
GPU = "GPU-12345678-aaaa-bbbb-cccc-1234567890ab"


class StudioSpaceTests(unittest.TestCase):
    def commands(self, slug: str) -> list[list[str]]:
        return [studio_space.run_args("space", "volume", "network", IMAGE, slug, [GPU]),
                workspace_health_command(IMAGE, slug, GPU)]

    def test_every_space_keeps_the_full_isolation(self) -> None:
        for slug in studio_space.STUDIO_SLUGS:
            for command in self.commands(slug):
                for flag in ("--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges", "--cpus=2"):
                    self.assertIn(flag, command)
                self.assertTrue(any(part.startswith("--memory=") for part in command))
                self.assertTrue(any(part.startswith("--pids-limit=") for part in command))
                self.assertFalse({"-p", "--publish", "--privileged"} & set(command))
                self.assertFalse(any("type=bind" in part or "docker.sock" in part for part in command))

    def test_only_the_ai_space_gets_the_card_and_only_the_leased_one(self) -> None:
        for slug in studio_space.STUDIO_SLUGS:
            for command in self.commands(slug):
                self.assertEqual(f"device={GPU}" in command, slug == "ai")
        for call in (lambda: studio_space.run_args("s", "v", "n", IMAGE, "ai", None),
                     lambda: workspace_health_command(IMAGE, "ai", None),
                     lambda: workspace_health_command(IMAGE, "ai", "all;x")):
            with self.assertRaises(RuntimeError):
                call()

    def test_only_the_pinned_official_image_is_a_studio(self) -> None:
        self.assertTrue(studio_space.is_studio(IMAGE, "data"))
        self.assertFalse(studio_space.is_studio(IMAGE, "developer"))
        for image in ("ghcr.io/khemisset18/gpubnb-studio:latest", IMAGE.replace("khemisset18", "someone"),
                      "docker.io/x/gpubnb-studio@sha256:" + "a" * 64):
            self.assertFalse(studio_space.is_studio(image, "data"))

    def test_older_images_keep_their_own_rules(self) -> None:
        old = "quay.io/jupyter/datascience-notebook@sha256:" + "b" * 64
        self.assertTrue(studio_space.uses_gpu(old, "video", GPU_ATTACHED_WORKSPACE_SLUGS))
        self.assertFalse(studio_space.uses_gpu(IMAGE, "video", GPU_ATTACHED_WORKSPACE_SLUGS))


if __name__ == "__main__":
    unittest.main()
