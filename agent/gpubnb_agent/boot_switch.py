"""Switch one PC between Windows (daily use) and GPUbnb OS (whole-GPU rentals).

The provider uses the PC normally under Windows. A whole-GPU rental only runs on
GPUbnb OS (KVM/VFIO, see ``docs/HOST_WINDOWS.md``), installed next to Windows on
its own disk or partition with its own UEFI boot entry. When a rental arrives,
Windows boots GPUbnb OS **once**; when the rental is over and wiped, GPUbnb OS
boots Windows **once**. The default boot entry is never changed, so a power cut or
a crash always lands back on Windows.

Only firmware "boot next" mechanisms that ship with each system are used:

* Windows: ``bcdedit /set {fwbootmgr} bootsequence {GUID}`` (UEFI BootNext);
* Linux:   ``efibootmgr --bootnext XXXX``.

Decisions are pure functions (``decide_switch``, ``decide_return``) so they are
tested everywhere; commands are planned as argv lists and run through an
injectable runner. Standard library only: GPUbnb OS runs it without the agent's
other dependencies.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from typing import Callable, Sequence

GPUBNB_OS_LABEL = "GPUbnb OS"
WINDOWS_LABEL = "Windows Boot Manager"
# The PC must have been left alone this long before a switch is proposed without
# the user's explicit yes; even then a cancellable countdown is shown.
IDLE_SECONDS_FOR_AUTOMATIC_SWITCH = 10 * 60
COUNTDOWN_CONFIRMED_SECONDS = 60
COUNTDOWN_IDLE_SECONDS = 180
# A user asked about a switch who does not answer within this delay is treated
# as absent: the switch goes ahead on its own (the owner's rule: nobody at the
# PC means automatic).
ASK_TIMEOUT_SECONDS = 120
# GPUbnb OS waits this long after a rental for a follow-up booking before
# giving the PC back to Windows.
RETURN_LINGER_SECONDS = 5 * 60
# After a boot with no rental yet, GPUbnb OS waits this long for the booking that
# triggered the switch to reach it before going back to Windows.
BOOT_GRACE_SECONDS = 15 * 60

_GUID = re.compile(r"\{[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\}")
_DESCRIPTION_KEYS = {"description", "beschreibung", "descripción", "descrizione", "descrição", "beschrijving"}
_EFI_ENTRY = re.compile(r"^Boot([0-9A-Fa-f]{4})(\*?)\s+(.*?)(?:\t.*)?$")

Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


# ------------------------------------------------------------------ discovery
@dataclass(frozen=True)
class FirmwareEntry:
    identifier: str  # "{GUID}" on Windows, "0003" on Linux
    label: str


def parse_bcdedit_firmware(text: str) -> list[FirmwareEntry]:
    """Entries of ``bcdedit /enum firmware``.

    bcdedit translates its field names (``identifier``/``identificateur``), so
    blocks are read by shape: blocks are separated by a blank line, the first
    key/value line holds the identifier, ``description`` (or its translation)
    holds the label.
    """
    entries: list[FirmwareEntry] = []
    for block in re.split(r"\r?\n\s*\r?\n", text):
        pairs = []
        for line in block.splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2 and not set(line.strip()) <= {"-"}:
                pairs.append((parts[0].lower(), parts[1].strip()))
        # The first key/value line of a block is its identifier, whatever its language.
        identifier = next((value for _, value in pairs if value.startswith("{")), "")
        identifier = identifier.split()[0].lower() if identifier else ""
        if not (_GUID.fullmatch(identifier) or identifier == "{bootmgr}"):
            continue  # {fwbootmgr} itself, or not an entry
        label = next((value for key, value in pairs if key in _DESCRIPTION_KEYS), "")
        if not label:
            # Unknown language: the label is the free-text value that names a system.
            label = next((value for _, value in pairs if GPUBNB_OS_LABEL in value or WINDOWS_LABEL in value), "")
        entries.append(FirmwareEntry(identifier, label))
    return entries


def parse_efibootmgr(text: str) -> list[FirmwareEntry]:
    entries = []
    for line in text.splitlines():
        match = _EFI_ENTRY.match(line.strip())
        if match:
            entries.append(FirmwareEntry(match.group(1).upper(), match.group(3).strip()))
    return entries


def find_entry(entries: Sequence[FirmwareEntry], label: str) -> FirmwareEntry:
    matches = [entry for entry in entries if entry.label == label]
    if not matches:
        raise RuntimeError(f"boot_entry_missing: {label}")
    if len(matches) > 1:
        # Two "GPUbnb OS" entries (old and new disk): refuse rather than guess.
        raise RuntimeError(f"boot_entry_ambiguous: {label}")
    return matches[0]


# ---------------------------------------------------------------- commands
def plan_switch_to_gpubnb_os(entry: FirmwareEntry, countdown_seconds: int) -> list[list[str]]:
    if not _GUID.fullmatch(entry.identifier):
        raise RuntimeError("boot_entry_invalid")
    countdown = max(0, min(int(countdown_seconds), 600))
    return [
        ["bcdedit", "/set", "{fwbootmgr}", "bootsequence", entry.identifier],
        ["shutdown", "/r", "/t", str(countdown), "/c",
         "GPUbnb : location acceptée, redémarrage sur GPUbnb OS. Retour automatique à Windows après la location."
         " Pour annuler : gpubnb-agent boot-switch cancel --yes"],
    ]


def plan_cancel_switch() -> list[list[str]]:
    return [
        ["shutdown", "/a"],
        ["bcdedit", "/deletevalue", "{fwbootmgr}", "bootsequence"],
    ]


def parse_boot_current(text: str) -> str | None:
    match = re.search(r"^BootCurrent:\s*([0-9A-Fa-f]{4})\s*$", text, re.MULTILINE)
    return match.group(1).upper() if match else None


def plan_reboot_gpubnb_os(boot_current: str) -> list[list[str]]:
    """Restart GPUbnb OS itself once (default entry stays Windows)."""
    if not re.fullmatch(r"[0-9A-F]{4}", boot_current):
        raise RuntimeError("boot_entry_invalid")
    return [["efibootmgr", "--bootnext", boot_current], ["systemctl", "reboot"]]


def plan_return_to_windows(entry: FirmwareEntry) -> list[list[str]]:
    if not re.fullmatch(r"[0-9A-F]{4}", entry.identifier):
        raise RuntimeError("boot_entry_invalid")
    return [
        ["efibootmgr", "--bootnext", entry.identifier],
        ["systemctl", "reboot"],
    ]


def default_runner(argv: Sequence[str]) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(list(argv), capture_output=True, text=True, timeout=60,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def execute(plan: Sequence[Sequence[str]], runner: Runner | None = None, *, tolerate_first_failure: bool = False) -> None:
    """Run a plan in order; stop at the first failure.

    For a cancel, ``shutdown /a`` fails when no restart is pending: that is not an
    error, the boot sequence must still be removed.
    """
    run = runner or default_runner
    for index, argv in enumerate(plan):
        completed = run(argv)
        if completed.returncode != 0 and not (tolerate_first_failure and index == 0):
            detail = (completed.stderr or completed.stdout or "").strip()[:300]
            raise RuntimeError(f"boot_switch_command_failed: {argv[0]} {detail}")


# ---------------------------------------------------------------- decisions
@dataclass(frozen=True)
class SwitchRequest:
    auto_switch_enabled: bool  # provider opted in, in the Host app
    within_availability: bool  # inside the hours the provider offered
    user_session: bool  # someone is logged in to Windows
    user_idle_seconds: int | None  # None: unknown
    user_answer: str | None = None  # "accept", "refuse", "postpone" or None
    asked_seconds_ago: int | None = None  # None: the user has not been asked yet


@dataclass(frozen=True)
class Decision:
    action: str  # "switch", "ask_user", "wait", "refuse"
    reason: str
    countdown_seconds: int = 0


def decide_switch(request: SwitchRequest) -> Decision:
    """Should Windows reboot into GPUbnb OS for a whole-GPU rental now?

    Nobody at the PC: fully automatic. Someone at the PC: asked first, and an
    answer of theirs is final for this rental; no answer within
    ASK_TIMEOUT_SECONDS counts as absent. Every switch shows a cancellable
    countdown first.
    """
    if not request.auto_switch_enabled:
        return Decision("refuse", "auto_switch_disabled")
    if not request.within_availability:
        return Decision("refuse", "outside_availability")
    if request.user_answer in {"refuse", "postpone"}:
        return Decision("refuse", f"user_{request.user_answer}")
    if request.user_answer == "accept":
        return Decision("switch", "user_accepted", COUNTDOWN_CONFIRMED_SECONDS)
    if not request.user_session:
        return Decision("switch", "nobody_logged_in", COUNTDOWN_CONFIRMED_SECONDS)
    if request.user_idle_seconds is not None and request.user_idle_seconds >= IDLE_SECONDS_FOR_AUTOMATIC_SWITCH:
        return Decision("switch", "user_idle", COUNTDOWN_IDLE_SECONDS)
    if request.asked_seconds_ago is None:
        return Decision("ask_user", "user_active" if request.user_idle_seconds is not None else "user_unknown")
    if request.asked_seconds_ago >= ASK_TIMEOUT_SECONDS:
        return Decision("switch", "no_answer", COUNTDOWN_IDLE_SECONDS)
    return Decision("wait", "waiting_for_answer")


@dataclass(frozen=True)
class ReturnState:
    rental_active: bool
    wipe_confirmed: bool  # disk, UEFI vars deleted and card reset (vm_gpu_runtime stop)
    next_booking_within_seconds: int | None
    seconds_since_rental_end: int | None  # None: no rental since boot
    uptime_seconds: int
    stay_on_gpubnb_os: bool = False  # provider chose a PC that stays on GPUbnb OS
    card_used_since_boot: bool = False  # vm_gpu_runtime.used_mark: VRAM not cleared yet (B-VM-2)


def decide_return(state: ReturnState) -> Decision:
    """Should GPUbnb OS give the PC back to Windows now?"""
    if state.stay_on_gpubnb_os:
        return Decision("refuse", "dedicated_host")
    if state.rental_active:
        return Decision("refuse", "rental_active")
    if state.seconds_since_rental_end is not None and not state.wipe_confirmed:
        # Never hand the PC back with a renter's disk or VRAM content still there.
        return Decision("refuse", "wipe_not_confirmed")
    if state.next_booking_within_seconds is not None and state.next_booking_within_seconds <= RETURN_LINGER_SECONDS:
        if state.card_used_since_boot:
            # The card already served a renter since this boot and a reset does not
            # erase its VRAM: restart GPUbnb OS itself before the next renter.
            return Decision("reboot", "vram_clear_before_next_renter")
        return Decision("refuse", "next_booking_soon")
    if state.seconds_since_rental_end is None and state.uptime_seconds < BOOT_GRACE_SECONDS:
        return Decision("refuse", "waiting_for_booking")
    if state.seconds_since_rental_end is not None and state.seconds_since_rental_end < RETURN_LINGER_SECONDS:
        return Decision("refuse", "linger")
    return Decision("switch", "idle_after_rental")


# ------------------------------------------------------------- user activity
def windows_user_idle_seconds() -> int | None:
    """Seconds since the last keyboard or mouse input of the interactive session.

    Only meaningful from the user's session (the Host app or this CLI): the
    Windows service runs in session 0, which sees no user input, so it gets None
    and must ask instead of assuming the PC is free.
    """
    import ctypes
    import os

    if os.name != "nt":
        return None

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):  # type: ignore[attr-defined]
        return None
    now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF  # type: ignore[attr-defined]
    return int(((now - info.dwTime) & 0xFFFFFFFF) // 1000)
