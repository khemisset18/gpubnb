"""Runs the Windows <-> GPUbnb OS switch from the agent's heartbeat loop.

``boot_switch.py`` holds the rules and the commands; this module feeds them with
what the agent knows and acts on the API's answer:

* Windows (service, session 0): reports ``bootSwitch.ready`` in each heartbeat;
  when the API answers with a ``bootSwitch`` instruction (a rental is due on the
  GPUbnb OS companion), asks the person through the Host app or, if nobody is
  there, reboots into GPUbnb OS on its own.
* GPUbnb OS: reports ``bootSwitch.companionMachineId``; once no rental is active,
  the VM is wiped and no booking is close, boots Windows again.

The service cannot see keyboard or mouse input (session 0). The Host app, running
in the person's session, writes ``user-presence.json`` (idle seconds, answer);
the service writes ``boot-switch-request.json`` for the app to show the prompt.
No presence file means nobody to ask: the timeout then counts as no answer.

Configuration: ``boot-switch.json`` next to ``config.json`` (written by the Host
app, read again at every heartbeat), over ``config.json``'s ``bootSwitch``::

    "bootSwitch": {
      "autoSwitch": true,                        # Windows: owner opted in
      "availability": [{"days": [0,1,2,3,4,5,6], "start": "00:00", "end": "24:00"}],
      "companionMachineId": "c...",              # GPUbnb OS: its Windows machine
      "stayOnGpubnbOs": false                    # GPUbnb OS: dedicated host
    }
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import boot_switch as bs

PRESENCE_FILE = "user-presence.json"
REQUEST_FILE = "boot-switch-request.json"
# Written by the Host app (owner's choices); read again at every heartbeat.
SETTINGS_FILE = "boot-switch.json"
PRESENCE_MAX_AGE_SECONDS = 90
ENTRY_CACHE_SECONDS = 600
_CUID = re.compile(r"^c[a-z0-9]{20,32}$")
_HHMM = re.compile(r"^([01]\d|2[0-4]):([0-5]\d)$")

Emit = Callable[[dict[str, Any]], None]


def _now_iso(now: float) -> str:
    return datetime.fromtimestamp(now, timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_iso(value: Any) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


@dataclass(frozen=True)
class Settings:
    auto_switch: bool
    availability: tuple[tuple[frozenset[int], int, int], ...]  # (weekdays, start minute, end minute)
    companion_machine_id: str | None
    stay_on_gpubnb_os: bool

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> "Settings | None":
        raw = config.get("bootSwitch")
        if not isinstance(raw, dict):
            return None
        windows: list[tuple[frozenset[int], int, int]] = []
        for item in raw.get("availability") or []:
            if not isinstance(item, dict):
                continue
            days = frozenset(d for d in item.get("days", range(7)) if isinstance(d, int) and 0 <= d <= 6)
            start, end = _HHMM.match(str(item.get("start", ""))), _HHMM.match(str(item.get("end", "")))
            if not days or not start or not end:
                continue
            windows.append((days, int(start[1]) * 60 + int(start[2]), int(end[1]) * 60 + int(end[2])))
        companion = raw.get("companionMachineId")
        return cls(
            auto_switch=raw.get("autoSwitch") is True,
            availability=tuple(windows),
            companion_machine_id=companion if isinstance(companion, str) and _CUID.match(companion) else None,
            stay_on_gpubnb_os=raw.get("stayOnGpubnbOs") is True,
        )

    def within_availability(self, local: datetime) -> bool:
        if not self.availability:
            return True  # no window set: always available
        minute = local.hour * 60 + local.minute
        return any(local.weekday() in days and start <= minute < end for days, start, end in self.availability)


def effective_config(config: dict[str, Any], data_dir: Path) -> dict[str, Any]:
    """config.json's bootSwitch, overridden by the Host app's boot-switch.json."""
    merged = dict(config.get("bootSwitch") or {}) if isinstance(config.get("bootSwitch"), dict) else {}
    try:
        app = json.loads((data_dir / SETTINGS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        app = None
    if isinstance(app, dict):
        for key in ("autoSwitch", "availability"):
            if key in app:
                merged[key] = app[key]
    if not merged:
        return config
    return {**config, "bootSwitch": merged}


def heartbeat_report(config: dict[str, Any], *, windows_ready: Callable[[], bool] | None = None) -> dict[str, Any] | None:
    """The ``bootSwitch`` object of the heartbeat body, or None when not configured."""
    settings = Settings.from_config(config)
    if settings is None:
        return None
    if os.name == "nt":
        ready = settings.auto_switch and settings.within_availability(datetime.now())
        if ready and windows_ready is not None:
            ready = windows_ready()
        return {"ready": ready}
    if settings.companion_machine_id:
        return {"companionMachineId": settings.companion_machine_id}
    return None


# ------------------------------------------------------------------ Windows
def active_windows_session() -> bool | None:
    """Is someone logged in at the console or over RDP? None if unknown."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class WTS_SESSION_INFO(ctypes.Structure):
        _fields_ = [("SessionId", wintypes.DWORD), ("pWinStationName", wintypes.LPWSTR), ("State", ctypes.c_int)]

    wtsapi = ctypes.windll.wtsapi32  # type: ignore[attr-defined]
    info = ctypes.POINTER(WTS_SESSION_INFO)()
    count = wintypes.DWORD()
    if not wtsapi.WTSEnumerateSessionsW(None, 0, 1, ctypes.byref(info), ctypes.byref(count)):
        return None
    try:
        # WTSActive == 0; session 0 is the services session.
        return any(info[i].State == 0 and info[i].SessionId != 0 for i in range(count.value))
    finally:
        wtsapi.WTSFreeMemory(info)


class WindowsCoordinator:
    def __init__(self, data_dir: Path, emit: Emit, *,
                 runner: bs.Runner | None = None,
                 session_probe: Callable[[], bool | None] = active_windows_session,
                 clock: Callable[[], float] = time.time) -> None:
        self.data_dir = data_dir
        self.emit = emit
        self.runner = runner or bs.default_runner
        self.session_probe = session_probe
        self.clock = clock
        self._entry: tuple[float, bs.FirmwareEntry | None] | None = None

    # -- files shared with the Host app
    def _read(self, name: str) -> dict[str, Any] | None:
        try:
            value = json.loads((self.data_dir / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return value if isinstance(value, dict) else None

    def _write_request(self, value: dict[str, Any]) -> None:
        path = self.data_dir / REQUEST_FILE
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(value), encoding="utf-8")
        os.replace(tmp, path)

    def _clear_request(self) -> None:
        try:
            (self.data_dir / REQUEST_FILE).unlink()
        except FileNotFoundError:
            pass

    # -- boot entry
    def gpubnb_os_entry(self) -> bs.FirmwareEntry | None:
        now = self.clock()
        if self._entry is not None and now - self._entry[0] < ENTRY_CACHE_SECONDS:
            return self._entry[1]
        entry: bs.FirmwareEntry | None = None
        listing = self.runner(["bcdedit", "/enum", "firmware"])
        if listing.returncode == 0:
            try:
                entry = bs.find_entry(bs.parse_bcdedit_firmware(listing.stdout), bs.GPUBNB_OS_LABEL)
            except RuntimeError:
                entry = None
        self._entry = (now, entry)
        return entry

    def ready(self) -> bool:
        return self.gpubnb_os_entry() is not None

    # -- the API asked for GPUbnb OS
    def on_heartbeat(self, result: dict[str, Any], settings: Settings) -> bs.Decision | None:
        instruction = result.get("bootSwitch")
        request = self._read(REQUEST_FILE)
        if not isinstance(instruction, dict) or instruction.get("target") != "gpubnb-os":
            if request and request.get("state") == "asking":
                self._clear_request()
            return None
        key = str(instruction.get("bookingId") or f"job:{instruction.get('companionMachineId')}")
        now = self.clock()
        presence = self._read(PRESENCE_FILE)
        if request and request.get("key") == key and request.get("state") == "switching":
            # The person pressed "Annuler" during the countdown: stop the restart and
            # remove the one-time boot entry, then treat it as a refusal.
            answer_now = presence.get("answer") if presence else None
            if isinstance(answer_now, dict) and answer_now.get("key") == key and answer_now.get("value") == "cancel":
                bs.execute(bs.plan_cancel_switch(), self.runner, tolerate_first_failure=True)
                self._write_request({"key": key, "bookingId": instruction.get("bookingId"), "state": "refused",
                                     "reason": "user_cancel", "at": _now_iso(now)})
                self.emit({"event": "boot_switch_decision", "target": "gpubnb-os", "action": "refuse",
                           "reason": "user_cancel", "key": key, "countdownSeconds": 0})
                return bs.Decision("refuse", "user_cancel")
            return None
        if request and request.get("key") == key and request.get("state") == "refused":
            return None
        presence_at = _parse_iso(presence.get("at")) if presence else None
        fresh = presence is not None and presence_at is not None and now - presence_at <= PRESENCE_MAX_AGE_SECONDS
        idle = presence.get("idleSeconds") if fresh and presence else None
        answer = None
        if fresh and presence and isinstance(presence.get("answer"), dict) and presence["answer"].get("key") == key:
            answer = presence["answer"].get("value")
        asked_at = _parse_iso(request.get("askedAt")) if request and request.get("key") == key else None
        session = self.session_probe()
        decision = bs.decide_switch(bs.SwitchRequest(
            auto_switch_enabled=settings.auto_switch,
            within_availability=settings.within_availability(datetime.now()),
            user_session=session is not False,
            user_idle_seconds=int(idle) if isinstance(idle, (int, float)) else None,
            user_answer=answer if answer in {"accept", "refuse", "postpone"} else None,
            asked_seconds_ago=int(now - asked_at) if asked_at is not None else None,
        ))
        base = {"key": key, "bookingId": instruction.get("bookingId"), "startsAt": instruction.get("startsAt")}
        if decision.action == "ask_user":
            self._write_request({**base, "state": "asking", "askedAt": _now_iso(now),
                                 "timeoutSeconds": bs.ASK_TIMEOUT_SECONDS})
        elif decision.action == "refuse":
            self._write_request({**base, "state": "refused", "reason": decision.reason, "at": _now_iso(now)})
        elif decision.action == "switch":
            entry = self.gpubnb_os_entry()
            if entry is None:
                decision = bs.Decision("refuse", "boot_entry_missing")
                self._write_request({**base, "state": "refused", "reason": decision.reason, "at": _now_iso(now)})
            else:
                self._write_request({**base, "state": "switching", "countdownSeconds": decision.countdown_seconds,
                                     "at": _now_iso(now)})
                bs.execute(bs.plan_switch_to_gpubnb_os(entry, decision.countdown_seconds), self.runner)
        self.emit({"event": "boot_switch_decision", "target": "gpubnb-os", "action": decision.action,
                   "reason": decision.reason, "key": key, "countdownSeconds": decision.countdown_seconds})
        return decision


# ---------------------------------------------------------------- GPUbnb OS
def _uptime_seconds() -> int:
    try:
        return int(float(Path("/proc/uptime").read_text().split()[0]))
    except (OSError, ValueError, IndexError):
        return 0


class GpubnbOsCoordinator:
    def __init__(self, config: dict[str, Any], emit: Emit, *,
                 runner: bs.Runner | None = None,
                 clock: Callable[[], float] = time.time,
                 uptime: Callable[[], int] = _uptime_seconds) -> None:
        from .vm_gpu_runtime import VmGpuSettings

        try:
            self.vm = VmGpuSettings.from_config(config) if isinstance(config.get("vmGpu"), dict) else None
        except (RuntimeError, ValueError):
            self.vm = None
        self.emit = emit
        self.runner = runner or bs.default_runner
        self.clock = clock
        self.uptime = uptime
        self.done = False

    def local_state(self) -> tuple[bool, bool, int | None, bool]:
        """(rental active, every VM wiped, seconds since the last rental ended, card used since boot)."""
        if self.vm is None:
            return False, True, None, False
        from .vm_gpu_runtime import RENTAL_MARK, VM_NAME_RE, used_mark

        vm_root = Path(self.vm.state_dir)
        session_dirs = [d for d in vm_root.iterdir()
                        if VM_NAME_RE.fullmatch(d.name) and (d / "vm.json").exists()] if vm_root.is_dir() else []
        active = any((d / RENTAL_MARK).exists() for d in session_dirs)
        mark = used_mark(self.vm)
        ended = int(self.clock() - mark.stat().st_mtime) if mark.exists() else None
        return active, not session_dirs, ended, mark.exists()

    def on_heartbeat(self, result: dict[str, Any], settings: Settings) -> bs.Decision | None:
        if self.done or settings.companion_machine_id is None:
            return None
        nxt = result.get("bootReturn") if isinstance(result.get("bootReturn"), dict) else {}
        starts = _parse_iso(nxt.get("nextBookingStartsAt")) if nxt else None
        now = self.clock()
        active, wiped, ended, used = self.local_state()
        if nxt and nxt.get("rentalActive") is True:
            active = True
        decision = bs.decide_return(bs.ReturnState(
            rental_active=active,
            wipe_confirmed=wiped,
            next_booking_within_seconds=max(0, int(starts - now)) if starts is not None else None,
            seconds_since_rental_end=ended,
            uptime_seconds=self.uptime(),
            stay_on_gpubnb_os=settings.stay_on_gpubnb_os,
            card_used_since_boot=used,
        ))
        if decision.action in {"switch", "reboot"}:
            listing = self.runner(["efibootmgr"])
            if listing.returncode != 0:
                raise RuntimeError("boot_entries_unreadable")
            if decision.action == "switch":
                plan = bs.plan_return_to_windows(bs.find_entry(bs.parse_efibootmgr(listing.stdout), bs.WINDOWS_LABEL))
            else:
                current = bs.parse_boot_current(listing.stdout)
                if current is None:
                    raise RuntimeError("boot_current_unknown")
                plan = bs.plan_reboot_gpubnb_os(current)
            self.emit({"event": "boot_switch_decision", "target": "windows" if decision.action == "switch" else "gpubnb-os",
                       "action": decision.action, "reason": decision.reason})
            self.done = True
            bs.execute(plan, self.runner)
        return decision


@dataclass
class Hooks:
    report: Callable[[], dict[str, Any] | None]
    on_heartbeat: Callable[[dict[str, Any]], None]


def make_hooks(config: dict[str, Any], data_dir: Path, emit: Emit) -> Hooks | None:
    """Heartbeat report and answer hook for the agent loop; None when not configured.

    On Windows the hooks always exist (the owner may turn the switch on in the Host
    app at any time); settings are read again at every heartbeat.
    """
    if os.name == "nt":
        windows = WindowsCoordinator(data_dir, emit)

        def windows_report() -> dict[str, Any] | None:
            return heartbeat_report(effective_config(config, data_dir), windows_ready=windows.ready)

        def windows_hook(result: dict[str, Any]) -> None:
            settings = Settings.from_config(effective_config(config, data_dir))
            if settings is not None:
                windows.on_heartbeat(result, settings)

        return Hooks(windows_report, windows_hook)
    settings = Settings.from_config(config)
    if settings is None or settings.companion_machine_id is None:
        return None
    gpubnb_os = GpubnbOsCoordinator(config, emit)

    def gpubnb_os_hook(result: dict[str, Any]) -> None:
        gpubnb_os.on_heartbeat(result, settings)

    return Hooks(lambda: heartbeat_report(config), gpubnb_os_hook)
