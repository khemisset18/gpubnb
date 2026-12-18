from __future__ import annotations

import argparse
import subprocess
import unittest
from unittest import mock

from gpubnb_agent import boot_switch as bs
from gpubnb_agent import cli

GPUBNB_GUID = "{5a1c8f4e-1b2c-4d3e-8f90-a1b2c3d4e5f6}"

BCDEDIT_FR = f"""
Gestionnaire de démarrage du microprogramme
--------------------------------------------
identificateur          {{fwbootmgr}}
displayorder            {{bootmgr}}
                        {GPUBNB_GUID}
timeout                 0

Gestionnaire de démarrage Windows
---------------------------------
identificateur          {{bootmgr}}
device                  partition=\\Device\\HarddiskVolume1
path                    \\EFI\\Microsoft\\Boot\\bootmgfw.efi
description             Windows Boot Manager

Application du microprogramme (101fffff)
----------------------------------------
identificateur          {GPUBNB_GUID}
device                  partition=\\Device\\HarddiskVolume7
path                    \\EFI\\gpubnb\\shimx64.efi
description             GPUbnb OS
"""

EFIBOOTMGR = """BootCurrent: 0003
Timeout: 1 seconds
BootOrder: 0000,0003,0001
Boot0000* Windows Boot Manager\tHD(1,GPT,abcd,0x800,0x32000)/File(\\EFI\\Microsoft\\Boot\\bootmgfw.efi)
Boot0001* UEFI: PXE IPv4
Boot0003* GPUbnb OS\tHD(1,GPT,ef01,0x800,0x100000)/File(\\EFI\\gpubnb\\shimx64.efi)
"""


def ok(argv):
    return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")


class DiscoveryTests(unittest.TestCase):
    def test_french_bcdedit(self):
        entry = bs.find_entry(bs.parse_bcdedit_firmware(BCDEDIT_FR), bs.GPUBNB_OS_LABEL)
        self.assertEqual(entry.identifier, GPUBNB_GUID)

    def test_firmware_boot_manager_block_is_not_an_entry(self):
        entries = bs.parse_bcdedit_firmware(BCDEDIT_FR)
        self.assertEqual([(e.identifier, e.label) for e in entries],
                         [("{bootmgr}", "Windows Boot Manager"), (GPUBNB_GUID, "GPUbnb OS")])

    def test_unknown_language_still_finds_the_label(self):
        text = BCDEDIT_FR.replace("description", "opis")
        entry = bs.find_entry(bs.parse_bcdedit_firmware(text), bs.GPUBNB_OS_LABEL)
        self.assertEqual(entry.identifier, GPUBNB_GUID)

    def test_efibootmgr(self):
        entry = bs.find_entry(bs.parse_efibootmgr(EFIBOOTMGR), bs.WINDOWS_LABEL)
        self.assertEqual(entry.identifier, "0000")

    def test_missing_or_duplicate_entry_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "boot_entry_missing"):
            bs.find_entry(bs.parse_efibootmgr("Boot0001* UEFI: PXE IPv4\n"), bs.WINDOWS_LABEL)
        twice = EFIBOOTMGR + "Boot0004* GPUbnb OS\tHD(2)\n"
        with self.assertRaisesRegex(RuntimeError, "boot_entry_ambiguous"):
            bs.find_entry(bs.parse_efibootmgr(twice), bs.GPUBNB_OS_LABEL)


class PlanTests(unittest.TestCase):
    def test_switch_uses_one_time_boot_sequence_only(self):
        plan = bs.plan_switch_to_gpubnb_os(bs.FirmwareEntry(GPUBNB_GUID, bs.GPUBNB_OS_LABEL), 60)
        self.assertEqual(plan[0], ["bcdedit", "/set", "{fwbootmgr}", "bootsequence", GPUBNB_GUID])
        self.assertEqual(plan[1][:4], ["shutdown", "/r", "/t", "60"])
        flat = " ".join(" ".join(argv) for argv in plan)
        self.assertNotIn("displayorder", flat)
        self.assertNotIn("default", flat)

    def test_countdown_is_bounded(self):
        plan = bs.plan_switch_to_gpubnb_os(bs.FirmwareEntry(GPUBNB_GUID, "x"), 99999)
        self.assertEqual(plan[1][3], "600")

    def test_identifier_injection_is_refused(self):
        with self.assertRaises(RuntimeError):
            bs.plan_switch_to_gpubnb_os(bs.FirmwareEntry("{bootmgr} /f", "x"), 60)
        with self.assertRaises(RuntimeError):
            bs.plan_return_to_windows(bs.FirmwareEntry("0000;reboot", "x"))

    def test_return_uses_bootnext_only(self):
        plan = bs.plan_return_to_windows(bs.FirmwareEntry("0000", bs.WINDOWS_LABEL))
        self.assertEqual(plan, [["efibootmgr", "--bootnext", "0000"], ["systemctl", "reboot"]])

    def test_execute_stops_at_first_failure(self):
        calls = []

        def runner(argv):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="Accès refusé")

        with self.assertRaisesRegex(RuntimeError, "boot_switch_command_failed: bcdedit"):
            bs.execute([["bcdedit", "x"], ["shutdown", "/r"]], runner)
        self.assertEqual(len(calls), 1)

    def test_cancel_tolerates_no_pending_restart(self):
        calls = []

        def runner(argv):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 1116 if argv[0] == "shutdown" else 0, stdout="", stderr="")

        bs.execute(bs.plan_cancel_switch(), runner, tolerate_first_failure=True)
        self.assertEqual(calls[-1][:2], ["bcdedit", "/deletevalue"])


def request(**overrides):
    values = {"auto_switch_enabled": True, "within_availability": True, "user_session": True, "user_idle_seconds": 5}
    values.update(overrides)
    return bs.SwitchRequest(**values)


class DecideSwitchTests(unittest.TestCase):
    def test_owner_rules_come_first(self):
        self.assertEqual(bs.decide_switch(request(auto_switch_enabled=False)).reason, "auto_switch_disabled")
        self.assertEqual(bs.decide_switch(request(within_availability=False, user_session=False)).action, "refuse")

    def test_nobody_logged_in_is_automatic(self):
        decision = bs.decide_switch(request(user_session=False, user_idle_seconds=None))
        self.assertEqual((decision.action, decision.reason), ("switch", "nobody_logged_in"))
        self.assertGreater(decision.countdown_seconds, 0)

    def test_idle_user_is_automatic_with_countdown(self):
        decision = bs.decide_switch(request(user_idle_seconds=bs.IDLE_SECONDS_FOR_AUTOMATIC_SWITCH))
        self.assertEqual((decision.action, decision.countdown_seconds), ("switch", bs.COUNTDOWN_IDLE_SECONDS))

    def test_active_user_is_asked_then_absent_after_timeout(self):
        self.assertEqual(bs.decide_switch(request()).action, "ask_user")
        self.assertEqual(bs.decide_switch(request(asked_seconds_ago=30)).action, "wait")
        decision = bs.decide_switch(request(asked_seconds_ago=bs.ASK_TIMEOUT_SECONDS))
        self.assertEqual((decision.action, decision.reason), ("switch", "no_answer"))

    def test_user_answer_is_final(self):
        self.assertEqual(bs.decide_switch(request(user_answer="refuse", asked_seconds_ago=999)).action, "refuse")
        self.assertEqual(bs.decide_switch(request(user_answer="postpone", user_idle_seconds=99999)).action, "refuse")
        self.assertEqual(bs.decide_switch(request(user_answer="accept")).reason, "user_accepted")


def state(**overrides):
    values = {"rental_active": False, "wipe_confirmed": True, "next_booking_within_seconds": None,
              "seconds_since_rental_end": 3600, "uptime_seconds": 7200}
    values.update(overrides)
    return bs.ReturnState(**values)


class DecideReturnTests(unittest.TestCase):
    def test_returns_to_windows_after_a_wiped_rental(self):
        self.assertEqual(bs.decide_return(state()).action, "switch")

    def test_never_returns_during_a_rental_or_before_the_wipe(self):
        self.assertEqual(bs.decide_return(state(rental_active=True)).reason, "rental_active")
        self.assertEqual(bs.decide_return(state(wipe_confirmed=False)).reason, "wipe_not_confirmed")

    def test_waits_for_follow_up_booking_and_linger(self):
        self.assertEqual(bs.decide_return(state(next_booking_within_seconds=60)).reason, "next_booking_soon")
        self.assertEqual(bs.decide_return(state(seconds_since_rental_end=30)).reason, "linger")

    def test_waits_for_the_booking_that_caused_the_boot(self):
        self.assertEqual(bs.decide_return(state(seconds_since_rental_end=None, uptime_seconds=60)).reason, "waiting_for_booking")
        self.assertEqual(bs.decide_return(state(seconds_since_rental_end=None, uptime_seconds=bs.BOOT_GRACE_SECONDS)).action, "switch")

    def test_used_card_and_next_renter_soon_restarts_gpubnb_os_itself(self):
        decision = bs.decide_return(state(next_booking_within_seconds=60, card_used_since_boot=True))
        self.assertEqual((decision.action, decision.reason), ("reboot", "vram_clear_before_next_renter"))
        self.assertEqual(bs.parse_boot_current(EFIBOOTMGR), "0003")
        self.assertEqual(bs.plan_reboot_gpubnb_os("0003"), [["efibootmgr", "--bootnext", "0003"], ["systemctl", "reboot"]])

    def test_dedicated_host_stays(self):
        self.assertEqual(bs.decide_return(state(stay_on_gpubnb_os=True)).action, "refuse")


class CliTests(unittest.TestCase):
    def test_restart_commands_need_yes(self):
        args = cli.parser().parse_args(["boot-switch", "to-gpubnb-os"])
        self.assertEqual(cli.command_boot_switch(args), 2)

    def test_to_gpubnb_os_on_windows(self):
        listing = subprocess.CompletedProcess([], 0, stdout=BCDEDIT_FR, stderr="")
        calls = []

        def runner(argv):
            calls.append(list(argv))
            return listing if argv[:2] == ["bcdedit", "/enum"] else ok(argv)

        args = cli.parser().parse_args(["boot-switch", "to-gpubnb-os", "--yes", "--countdown", "30"])
        with mock.patch.object(cli.os, "name", "nt"), mock.patch.object(bs, "default_runner", side_effect=runner):
            self.assertEqual(cli.command_boot_switch(args), 0)
        self.assertIn(["bcdedit", "/set", "{fwbootmgr}", "bootsequence", GPUBNB_GUID], calls)
        self.assertTrue(any(argv[:4] == ["shutdown", "/r", "/t", "30"] for argv in calls))

    def test_status_on_gpubnb_os(self):
        listing = subprocess.CompletedProcess([], 0, stdout=EFIBOOTMGR, stderr="")
        args = cli.parser().parse_args(["boot-switch", "status"])
        with mock.patch.object(cli.os, "name", "posix"), mock.patch.object(bs, "default_runner", return_value=listing), \
                mock.patch.object(cli, "print_json") as out:
            self.assertEqual(cli.command_boot_switch(args), 0)
        self.assertTrue(out.call_args.args[0]["targetFound"])

    def test_wrong_system_is_refused(self):
        args = cli.parser().parse_args(["boot-switch", "to-windows", "--yes"])
        with mock.patch.object(cli.os, "name", "nt"):
            self.assertEqual(cli.command_boot_switch(args), 2)
        self.assertIsInstance(args, argparse.Namespace)


if __name__ == "__main__":
    unittest.main()
