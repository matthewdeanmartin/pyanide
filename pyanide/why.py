"""Explain why a process is running: what started it, and what would start it again."""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import psutil

from pyanide.processes import (
    LINUX,
    MACOS,
    WINDOWS,
    ProcessInfo,
    describe,
    is_used_by_people,
)


@dataclass(frozen=True)
class Service:
    """A background service, which the system restarts by itself"""

    name: str
    stop_command: str


@dataclass(frozen=True)
class Explanation:
    """Why a process is running"""

    info: ProcessInfo
    # What started it, what started that, and so on. Ends early if one of them has exited.
    ancestors: tuple[ProcessInfo, ...]
    service: Service | None = None

    @property
    def starter(self) -> ProcessInfo | None:
        """What started it, or None if that has exited"""
        return find_starter(self.info, self.ancestors)


def explain(info: ProcessInfo) -> Explanation:
    """Find out why a process is running"""
    ancestors = find_ancestors(info)
    return Explanation(info, ancestors, find_service(info, ancestors))


def find_ancestors(info: ProcessInfo) -> tuple[ProcessInfo, ...]:
    """The parent, its parent, and so on"""
    try:
        parents = info.process.parents()
    except psutil.Error:
        return ()
    return tuple(parent for process in parents if (parent := describe(process)))


def find_starter(info: ProcessInfo, ancestors: tuple[ProcessInfo, ...]) -> ProcessInfo | None:
    """
    The nearest ancestor that isn't just a launcher. In a virtual environment on Windows, python.exe
    starts another python.exe with the same arguments.
    """
    for ancestor in ancestors:
        same_command = ancestor.cmdline[1:] == info.cmdline[1:] and info.cmdline[1:]
        if not (same_command and ancestor.label == info.label):
            return ancestor
    return None


def find_service(info: ProcessInfo, ancestors: tuple[ProcessInfo, ...]) -> Service | None:
    """The service that a process belongs to, if any"""
    chain = (info, *ancestors)
    if any(is_used_by_people(link) for link in chain):
        # Terminals can descend from a service, but what people start in them doesn't belong to it.
        return None
    try:
        if WINDOWS:
            return _windows_service(chain)
        if LINUX:
            return _systemd_service(info.pid)
        if MACOS:
            return _launchd_service(chain)
    except (OSError, psutil.Error, subprocess.SubprocessError):
        pass
    return None


def _windows_service(chain: tuple[ProcessInfo, ...]) -> Service | None:
    if sys.platform != "win32":
        return None
    # Every service is started by services.exe, so look at the one just below it.
    for info, parent in pairwise(chain):
        if parent.name.lower() == "services.exe":
            if info is not chain[0] and info.name.lower() == "svchost.exe":
                # It also starts ordinary apps on behalf of others.
                return None
            for service in psutil.win_service_iter():
                try:
                    if service.pid() == info.pid:
                        name = service.name()
                        return Service(name, f'Stop-Service "{name}"')
                except (psutil.Error, OSError):
                    continue
    return None


def _systemd_service(pid: int) -> Service | None:
    return parse_cgroup(Path(f"/proc/{pid}/cgroup").read_text(encoding="utf-8"))


def parse_cgroup(text: str) -> Service | None:
    """
    Find the systemd unit in a process's control group.

    >>> parse_cgroup("0::/system.slice/nginx.service").stop_command
    'sudo systemctl stop nginx.service'
    >>> parse_cgroup("0::/user.slice/user-1000.slice/user@1000.service/app.slice/sync.service").name
    'sync.service'
    >>> parse_cgroup("0::/user.slice/user-1000.slice/session-2.scope") is None
    True
    """
    units = re.findall(r"/([^/\n]+\.(?:service|scope))(?=[/\n]|$)", text)
    # Desktops give apps units called app-*, and scopes are for what people start.
    if not units or not units[-1].endswith(".service") or units[-1].startswith(("app-", "user@")):
        return None
    by_user = any(unit.startswith("user@") for unit in units)
    command = "systemctl --user stop" if by_user else "sudo systemctl stop"
    return Service(units[-1], f"{command} {units[-1]}")


def _launchd_service(chain: tuple[ProcessInfo, ...]) -> Service | None:
    # launchd is process 1. The one just below it is the job.
    job = next((a for a, b in pairwise(chain) if b.pid == 1), None)
    if job is None:
        return None
    listing = subprocess.run(
        ["launchctl", "list"], capture_output=True, text=True, timeout=5, check=True
    )
    return parse_launchctl(listing.stdout, job.pid)


def parse_launchctl(listing: str, pid: int) -> Service | None:
    """
    Find a job in the output of launchctl list. Apps opened by the user aren't restarted.

    >>> parse_launchctl("PID\\tStatus\\tLabel\\n12\\t0\\tcom.example.sync", 12).name
    'com.example.sync'
    """
    for line in listing.splitlines():
        fields = line.split("\t")
        if len(fields) == 3 and fields[0] == str(pid):
            if fields[2].startswith("application."):
                return None
            return Service(fields[2], f"launchctl bootout gui/$(id -u)/{fields[2]}")
    return None
