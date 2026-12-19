from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from gpubnb_agent import boot_switch as bs
from gpubnb_agent import boot_switch_agent as agent
from test_boot_switch import BCDEDIT_FR, EFIBOOTMGR, GPUBNB_GUID

WINDOWS_ID = "c" + "w" * 24
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc).timestamp()


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


class Runner:
    def __init__(self, listing: str = BCDEDIT_FR, listing_rc: int = 0):
        self.calls: list[list[str]] = []
        self.listing = listing
        self.listing_rc = listing_rc

    def __call__(self, argv):
        argv = list(argv)
        self.calls.append(argv)
        if argv[:2] == ["bcdedit", "/enum"] or argv == ["efibootmgr"]:
            return subprocess.CompletedProcess(argv, self.listing_rc, stdout=self.listing, stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    def ran(self, prefix):
        return [c for c in self.calls if c[:len(prefix)] == prefix]


class SettingsTests(unittest.TestCase):
    def test_parsing_and_availability(self):
        settings = agent.Settings.from_config({"bootSwitch": {
            "autoSwitch": True,
            "availability": [{"days": [0, 1, 2, 3, 4], "start": "09:00", "end": "18:00"}, {"days": [9], "start": "x", "end": "y"}],
            "companionMachineId": "not a cuid",
        }})
        assert settings is not None
        self.assertTrue(settings.auto_switch)
        self.assertIsNone(settings.companion_machine_id)
        self.assertTrue(settings.within_availability(datetime(2026, 12, 18, 10, 0)))   # Friday 10:00
        self.assertFalse(settings.within_availability(datetime(2026, 12, 18, 18, 0)))  # end is exclusive
        self.assertFalse(settings.within_availability(datetime(2026, 12, 19, 10, 0)))  # Saturday
        self.assertIsNone(agent.Settings.from_config({}))

    def test_heartbeat_report_per_system(self):
        config = {"bootSwitch": {"autoSwitch": True, "companionMachineId": WINDOWS_ID}}
        with mock.patch.object(agent.os, "name", "nt"):
            self.assertEqual(agent.heartbeat_report(config, windows_ready=lambda: True), {"ready": True})
            self.assertEqual(agent.heartbeat_report(config, windows_ready=lambda: False), {"ready": False})
            off = {"bootSwitch": {"autoSwitch": False}}
            self.assertEqual(agent.heartbeat_report(off, windows_ready=lambda: True), {"ready": False})
        with mock.patch.object(agent.os, "name", "posix"):
            self.assertEqual(agent.heartbeat_report(config), {"companionMachineId": WINDOWS_ID})
            self.assertIsNone(agent.heartbeat_report({"bootSwitch": {"autoSwitch": True}}))


INSTRUCTION = {"bootSwitch": {"target": "gpubnb-os", "companionMachineId": "c" + "g" * 24, "reason": "booking_due",
                              "bookingId": "c" + "b" * 24, "startsAt": "2026-12-18T12:05:00Z"}}
ON = agent.Settings.from_config({"bootSwitch": {"autoSwitch": True}})


class WindowsCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.events: list[dict] = []
        self.runner = Runner()
        self.now = NOW
        self.session: bool | None = True

    def coordinator(self):
        return agent.WindowsCoordinator(self.dir, self.events.append, runner=self.runner,
                                        session_probe=lambda: self.session, clock=lambda: self.now)

    def presence(self, idle, answer=None, at=None):
        value = {"idleSeconds": idle, "at": iso(at if at is not None else self.now)}
        if answer:
            value["answer"] = {"key": INSTRUCTION["bootSwitch"]["bookingId"], "value": answer}
        (self.dir / agent.PRESENCE_FILE).write_text(json.dumps(value))

    def request(self):
        return json.loads((self.dir / agent.REQUEST_FILE).read_text())

    def test_nobody_logged_in_switches_without_asking(self):
        self.session = False
        decision = self.coordinator().on_heartbeat(INSTRUCTION, ON)
        self.assertEqual(decision.reason, "nobody_logged_in")
        self.assertEqual(self.runner.ran(["bcdedit", "/set"]), [["bcdedit", "/set", "{fwbootmgr}", "bootsequence", GPUBNB_GUID]])
        self.assertEqual(len(self.runner.ran(["shutdown", "/r"])), 1)
        self.assertEqual(self.request()["state"], "switching")
        # Next heartbeats while the restart is pending do nothing more.
        self.coordinator().on_heartbeat(INSTRUCTION, ON)
        self.assertEqual(len(self.runner.ran(["shutdown", "/r"])), 1)

    def test_active_user_is_asked_then_switch_after_timeout(self):
        self.presence(idle=5)
        coordinator = self.coordinator()
        self.assertEqual(coordinator.on_heartbeat(INSTRUCTION, ON).action, "ask_user")
        self.assertEqual(self.request()["state"], "asking")
        self.now += 30
        self.presence(idle=1)
        self.assertEqual(coordinator.on_heartbeat(INSTRUCTION, ON).action, "wait")
        self.assertEqual(self.runner.ran(["shutdown"]), [])
        self.now += bs.ASK_TIMEOUT_SECONDS
        self.presence(idle=2)
        decision = coordinator.on_heartbeat(INSTRUCTION, ON)
        self.assertEqual((decision.action, decision.reason), ("switch", "no_answer"))

    def test_app_not_running_counts_as_unknown_then_absent(self):
        coordinator = self.coordinator()
        self.assertEqual(coordinator.on_heartbeat(INSTRUCTION, ON).reason, "user_unknown")
        self.now += bs.ASK_TIMEOUT_SECONDS + 1
        self.assertEqual(coordinator.on_heartbeat(INSTRUCTION, ON).reason, "no_answer")

    def test_refusal_is_final_and_stale_presence_is_ignored(self):
        self.presence(idle=3, answer="refuse")
        coordinator = self.coordinator()
        self.assertEqual(coordinator.on_heartbeat(INSTRUCTION, ON).reason, "user_refuse")
        self.assertEqual(self.request()["state"], "refused")
        self.assertIsNone(coordinator.on_heartbeat(INSTRUCTION, ON))
        self.assertEqual(self.runner.ran(["shutdown"]), [])
        # An answer older than PRESENCE_MAX_AGE_SECONDS is not an answer.
        (self.dir / agent.REQUEST_FILE).unlink()
        self.presence(idle=3, answer="accept", at=self.now - agent.PRESENCE_MAX_AGE_SECONDS - 5)
        self.assertEqual(self.coordinator().on_heartbeat(INSTRUCTION, ON).action, "ask_user")

    def test_missing_gpubnb_os_entry_refuses_and_is_not_ready(self):
        self.runner = Runner(listing="identificateur {bootmgr}\ndescription Windows Boot Manager\n")
        self.session = False
        coordinator = self.coordinator()
        self.assertFalse(coordinator.ready())
        self.assertEqual(coordinator.on_heartbeat(INSTRUCTION, ON).reason, "boot_entry_missing")
        self.assertEqual(self.runner.ran(["shutdown"]), [])

    def test_cancel_during_countdown_removes_the_one_time_boot(self):
        self.session = False
        coordinator = self.coordinator()
        coordinator.on_heartbeat(INSTRUCTION, ON)
        self.presence(idle=0, answer="cancel")
        decision = coordinator.on_heartbeat(INSTRUCTION, ON)
        self.assertEqual(decision.reason, "user_cancel")
        self.assertEqual(self.runner.ran(["shutdown", "/a"]), [["shutdown", "/a"]])
        self.assertEqual(self.runner.ran(["bcdedit", "/deletevalue"]), [["bcdedit", "/deletevalue", "{fwbootmgr}", "bootsequence"]])
        self.assertEqual(self.request()["state"], "refused")

    def test_no_instruction_clears_a_pending_question(self):
        self.presence(idle=5)
        coordinator = self.coordinator()
        coordinator.on_heartbeat(INSTRUCTION, ON)
        self.assertIsNone(coordinator.on_heartbeat({"bootSwitch": None}, ON))
        self.assertFalse((self.dir / agent.REQUEST_FILE).exists())


class GpubnbOsCoordinatorTests(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.state = root / "vm"
        self.run = root / "run"
        self.state.mkdir()
        self.run.mkdir()
        self.config = {"vmGpu": {"enabled": True, "gpu": "0000:01:00.0", "stateDir": str(self.state), "runDir": str(self.run)},
                       "bootSwitch": {"companionMachineId": WINDOWS_ID}}
        self.settings = agent.Settings.from_config(self.config)
        self.runner = Runner(listing=EFIBOOTMGR)
        self.events: list[dict] = []
        self.now = NOW
        self.up = 3600

    def coordinator(self):
        return agent.GpubnbOsCoordinator(self.config, self.events.append, runner=self.runner,
                                         clock=lambda: self.now, uptime=lambda: self.up)

    def used(self, ago):
        from gpubnb_agent.vm_gpu_runtime import VmGpuSettings, used_mark

        mark = used_mark(VmGpuSettings.from_config(self.config))
        mark.write_text("s\n")
        import os
        os.utime(mark, (self.now - ago, self.now - ago))

    def test_returns_to_windows_after_a_wiped_rental(self):
        self.used(ago=bs.RETURN_LINGER_SECONDS + 10)
        decision = self.coordinator().on_heartbeat({"bootReturn": {"nextBookingStartsAt": None}}, self.settings)
        self.assertEqual(decision.action, "switch")
        self.assertEqual(self.runner.ran(["efibootmgr", "--bootnext"]), [["efibootmgr", "--bootnext", "0000"]])
        self.assertEqual(self.runner.ran(["systemctl"]), [["systemctl", "reboot"]])

    def test_stays_while_a_vm_is_rented_or_not_wiped(self):
        vm = self.state / "rabc123"
        vm.mkdir()
        (vm / "vm.json").write_text("{}")
        (vm / "rental.active").write_text("s\n")
        self.assertEqual(self.coordinator().on_heartbeat({}, self.settings).reason, "rental_active")
        (vm / "rental.active").unlink()
        self.used(ago=3600)
        self.assertEqual(self.coordinator().on_heartbeat({}, self.settings).reason, "wipe_not_confirmed")
        self.assertEqual(self.runner.ran(["systemctl"]), [])

    def test_api_rental_flag_and_next_booking(self):
        self.used(ago=3600)
        self.assertEqual(self.coordinator().on_heartbeat({"bootReturn": {"rentalActive": True}}, self.settings).reason, "rental_active")
        soon = {"bootReturn": {"nextBookingStartsAt": iso(self.now + 60)}}
        decision = self.coordinator().on_heartbeat(soon, self.settings)
        # Card used since boot and a renter soon: restart GPUbnb OS itself to clear the VRAM.
        self.assertEqual(decision.action, "reboot")
        self.assertEqual(self.runner.ran(["efibootmgr", "--bootnext"]), [["efibootmgr", "--bootnext", "0003"]])

    def test_waits_for_the_booking_after_a_fresh_boot(self):
        self.up = 60
        self.assertEqual(self.coordinator().on_heartbeat({}, self.settings).reason, "waiting_for_booking")


class HooksTests(unittest.TestCase):
    def test_host_app_settings_override_and_are_read_each_time(self):
        data = Path(tempfile.mkdtemp())
        config = {"bootSwitch": {"autoSwitch": False}}
        self.assertEqual(agent.effective_config(config, data), config)
        (data / agent.SETTINGS_FILE).write_text(json.dumps({"autoSwitch": True, "companionMachineId": "ignored"}))
        merged = agent.effective_config(config, data)
        self.assertEqual(merged["bootSwitch"], {"autoSwitch": True})
        (data / agent.SETTINGS_FILE).write_text("not json")
        self.assertEqual(agent.effective_config(config, data), config)
        with mock.patch.object(agent.os, "name", "nt"):
            hooks = agent.make_hooks({}, data, lambda e: None)
            assert hooks is not None
            self.assertIsNone(hooks.report())  # nothing configured yet
            (data / agent.SETTINGS_FILE).write_text(json.dumps({"autoSwitch": False}))
            self.assertEqual(hooks.report(), {"ready": False})

    def test_not_configured(self):
        with mock.patch.object(agent.os, "name", "posix"):
            self.assertIsNone(agent.make_hooks({}, Path(tempfile.mkdtemp()), lambda e: None))
        with mock.patch.object(agent.os, "name", "posix"):
            self.assertIsNone(agent.make_hooks({"bootSwitch": {"autoSwitch": True}}, Path(tempfile.mkdtemp()), lambda e: None))


if __name__ == "__main__":
    unittest.main()
