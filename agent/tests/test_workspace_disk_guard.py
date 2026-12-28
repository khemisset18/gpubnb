from __future__ import annotations

import subprocess
import unittest
from types import SimpleNamespace

from gpubnb_agent.workspace_disk_guard import GIB, WorkspaceDiskGuard, parse_df_used_bytes, reusable_bytes, storage_limit

RUNTIME = SimpleNamespace(session_id="s1", proxy_name="proxy-1", container_name="space-1")


class DiskGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.used = 50 * GIB
        self.free = 35 * GIB
        self.now = 0.0
        self.broken = False
        self.calls: list[list[str]] = []
        self.guard = WorkspaceDiskGuard(self.docker, host_free=lambda: self.free, clock=lambda: self.now)

    def docker(self, args, timeout=30, check=True):
        self.calls.append(args)
        if args[0] == "exec":
            if self.broken:
                raise subprocess.TimeoutExpired("docker", timeout)
            out = f"Filesystem 1024-blocks Used Available Capacity Mounted on\noverlay 1 {self.used // 1024} 1 6% /\n"
            return subprocess.CompletedProcess(args, 0, out, "")
        return subprocess.CompletedProcess(args, 0, "", "")

    def stopped(self) -> bool:
        return ["rm", "-f", "space-1"] in self.calls and "s1" in self.guard.blocked

    def test_normal_use_is_never_stopped(self) -> None:
        self.guard.check([RUNTIME])
        self.used += 10 * GIB
        self.guard.check([RUNTIME])
        self.assertFalse(self.stopped())

    def test_writing_more_than_the_limit_stops_the_space(self) -> None:
        self.guard.check([RUNTIME])
        self.used += 10 * GIB + 1024
        self.guard.check([RUNTIME])
        self.assertTrue(self.stopped())

    def test_games_get_what_the_owner_chose_but_never_the_last_part_of_the_disk(self) -> None:
        def limit(chosen: object, free: int, slug: str = "gaming") -> int:
            return storage_limit({"gamingStorageGiB": chosen}, slug, lambda: free * GIB) // GIB

        self.assertEqual(limit(100, 300), 100)
        self.assertEqual(limit(100, 85), 70)
        self.assertEqual(limit(100, 12), 10)
        self.assertEqual(limit(100, 300, "developer"), 10)
        for wrong in (None, True, "100", -5, 0, 1.5, 10**9):
            self.assertEqual(limit(wrong, 300), 10)

    def test_the_room_left_by_an_erased_game_counts_again(self) -> None:
        room = reusable_bytes(self.docker_run, "image", lambda: 110 * GIB)
        self.assertEqual(room // GIB, 60)
        self.assertEqual(storage_limit({"gamingStorageGiB": 100}, "gaming", lambda: 23 * GIB, lambda: room) // GIB, 68)
        self.assertEqual(reusable_bytes(self.docker_run, "image", lambda: 0), 0)
        self.assertEqual(reusable_bytes(self.docker_run, "image", lambda: 40 * GIB), 0)
        self.broken = True
        self.assertEqual(reusable_bytes(self.docker_run, "image", lambda: 110 * GIB), 0)

    def docker_run(self, args, timeout=30, check=True):
        self.assertIn("--network=none", args)
        return self.docker(["exec"], timeout, check)

    def test_a_space_with_its_own_limit(self) -> None:
        self.guard.limits["space-1"] = 70 * GIB
        self.free = 90 * GIB
        self.guard.check([RUNTIME])
        self.used += 70 * GIB
        self.guard.check([RUNTIME])
        self.assertFalse(self.stopped())
        self.used += 1024
        self.guard.check([RUNTIME])
        self.assertTrue(self.stopped())

    def test_an_almost_full_owner_disk_stops_the_space(self) -> None:
        self.free = 5 * GIB - 1
        self.guard.check([RUNTIME])
        self.assertTrue(self.stopped())

    def test_a_disk_that_cannot_be_measured_is_tolerated_briefly_then_stopped(self) -> None:
        self.broken = True
        self.guard.check([RUNTIME])
        self.now = 59
        self.guard.check([RUNTIME])
        self.assertFalse(self.stopped())
        self.now = 60
        self.guard.check([RUNTIME])
        self.assertTrue(self.stopped())

    def test_the_measure_never_runs_inside_the_rented_space(self) -> None:
        self.guard.check([RUNTIME])
        self.assertEqual([call[1] for call in self.calls if call[0] == "exec"], ["proxy-1"])

    def test_invalid_measure_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            parse_df_used_bytes("garbage")


if __name__ == "__main__":
    unittest.main()
