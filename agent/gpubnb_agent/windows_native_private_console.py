"""Fail-closed authorization for private Windows console capture.

Only an authenticated server-issued native desired session, a private local
opt-in, and the Agent's exact compiled source commit may select this backend.
The private Gaming test may use this backend; Creator/CAD and ordinary listings
may not. Never select console from a GPU model or an untrusted web request.
"""
from __future__ import annotations

import re
import threading
import weakref
from typing import Any, Mapping

from ._build_info import BUILD_COMMIT
from .private_console_consent import (
    private_console_environment_opt_in_enabled,
    private_gaming_workspace_local_opt_in_enabled,
)

_SHA40 = re.compile(r"^[0-9a-fA-F]{40}$")
CONSOLE_BACKEND = "console-dedicated"
IDDCX_BACKEND = "iddcx"

# A WTS session transition on the provider PC invalidates every console
# capture authorization in this Agent process. Clearing this fence requires
# an explicit service restart; never rearm on unlock/login alone.
_SESSION_CHANGE_FENCE = threading.Event()
# The fence can only ever trip when this process is the Windows service that
# registered SERVICE_ACCEPT_SESSIONCHANGE. Console capture is refused unless the
# service has explicitly armed it: an Agent started from a console, a script or
# a scheduled task never receives WTS notifications, so it must not be allowed
# to stream the physical console on the strength of a fence that cannot fire.
_FENCE_ARMED = threading.Event()
# WTS HandlerEx must not perform socket, API, or service operations. Wake the
# interested gateway supervisors; their guardian threads close channels and
# request physical STOP outside the SCM control callback.
_FENCE_WAKEUPS: weakref.WeakSet[threading.Event] = weakref.WeakSet()
_FENCE_WAKEUPS_LOCK = threading.Lock()


def register_console_fence_wakeup(wakeup: threading.Event) -> None:
    with _FENCE_WAKEUPS_LOCK:
        _FENCE_WAKEUPS.add(wakeup)
        if _SESSION_CHANGE_FENCE.is_set():
            wakeup.set()


def fence_console_on_session_change() -> None:
    _SESSION_CHANGE_FENCE.set()
    with _FENCE_WAKEUPS_LOCK:
        for wakeup in tuple(_FENCE_WAKEUPS):
            wakeup.set()


def console_session_change_fenced() -> bool:
    return _SESSION_CHANGE_FENCE.is_set()


def arm_console_session_fence() -> None:
    """Called once by the Windows service entry point (SvcDoRun) and nowhere else."""
    _FENCE_ARMED.set()


def console_session_fence_armed() -> bool:
    return _FENCE_ARMED.is_set()


def selected_capture_backend(
    desired_session: Mapping[str, Any],
    *,
    local_opt_in: bool | None = None,
    build_commit: str = BUILD_COMMIT,
    fence_armed: bool | None = None,
) -> str:
    backend = desired_session.get("captureBackend")
    if backend is None or backend == IDDCX_BACKEND:
        # Never accept a pin with a missing/legacy backend marker.
        if desired_session.get("consoleAgentCommit") is not None:
            raise RuntimeError("native_console_authority_malformed")
        return IDDCX_BACKEND

    if backend != CONSOLE_BACKEND:
        raise RuntimeError("native_capture_backend_unsupported")

    workspace_slug = desired_session.get("workspaceSlug")
    # The dedicated-console backend is the only current private Gaming capture
    # path. Keep the allowlist explicit: this must not turn into a general
    # fallback for Creator/CAD or a paid/public native workspace.
    if workspace_slug not in {"cloud-desktop", "gaming"}:
        raise RuntimeError("native_console_workspace_invalid")
    if desired_session.get("runtimeBackend") != "WINDOWS_NATIVE":
        raise RuntimeError("native_console_runtime_backend_invalid")
    if local_opt_in is None:
        # The persisted Host UI consent is scoped to Gaming and cannot silently
        # authorize a console session for a different workspace.
        local_opt_in = (
            private_gaming_workspace_local_opt_in_enabled()
            if workspace_slug == "gaming"
            else private_console_environment_opt_in_enabled()
        )
    if local_opt_in is not True:
        raise RuntimeError("native_console_local_opt_in_required")
    if console_session_change_fenced():
        raise RuntimeError("native_console_session_change_fenced")
    if fence_armed is None:
        fence_armed = console_session_fence_armed()
    if fence_armed is not True:
        raise RuntimeError("native_console_wts_fence_not_armed")

    pinned = desired_session.get("consoleAgentCommit")
    if (
        not isinstance(pinned, str)
        or not isinstance(build_commit, str)
        or not _SHA40.fullmatch(build_commit)
        or pinned != build_commit
    ):
        raise RuntimeError("native_console_release_mismatch")
    return CONSOLE_BACKEND
