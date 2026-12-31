"""Find processes, and stop them without stopping the wrong ones."""

from __future__ import annotations

import fnmatch
import os
import re
import sys
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

import psutil

WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"
LINUX = sys.platform.startswith("linux")

# Stopping one of these crashes the computer, or ends the desktop session and everything in it.
CRITICAL_NAMES = {
    "win32": {
        "system",
        "system idle process",
        "registry",
        "secure system",
        "memory compression",
        "smss.exe",
        "csrss.exe",
        "wininit.exe",
        "winlogon.exe",
        "services.exe",
        "lsass.exe",
        "lsaiso.exe",
        "svchost.exe",
        "dwm.exe",
        "fontdrvhost.exe",
    },
    "darwin": {
        "kernel_task",
        "launchd",
        "windowserver",
        "loginwindow",
        "opendirectoryd",
        "securityd",
        "configd",
    },
    "linux": {
        "systemd",
        "init",
        "kthreadd",
        "systemd-journald",
        "systemd-logind",
        "systemd-udevd",
        "dbus-daemon",
        "dbus-broker",
        "dbus-broker-launch",
        "login",
        "gdm",
        "gdm3",
        "sddm",
        "lightdm",
        "xorg",
        "xwayland",
        "gnome-shell",
        "kwin_x11",
        "kwin_wayland",
        "plasmashell",
        "sway",
        "hyprland",
    },
}

# For these, people know the script by name, not the program that runs it.
_INTERPRETER = re.compile(
    r"(python|pythonw|pypy|py|node|nodejs|bun|deno|ruby|perl|php|java|javaw)[\d.]*(\.exe)?",
    re.IGNORECASE,
)
_FLAGS_WITH_VALUE = {
    "python": {"-X", "-W", "--check-hash-based-pycs"},
    "node": {"-r", "--require", "--import", "--loader", "--experimental-loader"},
    "java": {"-cp", "-classpath", "--class-path", "-p", "--module-path"},
}


class TargetError(ValueError):
    """The target can't be used. The message says why."""


@dataclass(frozen=True)
class Target:
    """
    What to look for: a process ID, a TCP port, or a name.

    A name matches the program or, for interpreters, the script. Case doesn't matter, nor does a
    trailing .exe. It may contain * and ? wildcards.
    """

    text: str
    pid: int | None = None
    port: int | None = None

    @classmethod
    def parse(cls, text: str) -> Target:
        """
        >>> Target.parse(":8080").port, Target.parse("1234").pid, Target.parse("node").text
        (8080, 1234, 'node')
        """
        text = text.strip()
        if not text:
            raise TargetError("Say what to look for: a name, a process ID, or a :port.")
        if text.startswith(":"):
            if not text[1:].isdecimal() or not 0 < int(text[1:]) < 65536:
                raise TargetError(f"{text!r} is not a port. Ports go from :1 to :65535.")
            return cls(text, port=int(text[1:]))
        if text.isdecimal():
            return cls(text, pid=int(text))
        if not text.strip("*?. "):
            raise TargetError(f"{text!r} matches everything.")
        return cls(text)

    def matches_name(self, *names: str) -> bool:
        """
        >>> Target("Node").matches_name("node.exe"), Target("node").matches_name("nodemon")
        (True, False)
        """
        wanted = _plain(self.text)
        return any(fnmatch.fnmatchcase(_plain(name), wanted) for name in names if name)


def _plain(name: str) -> str:
    return name.lower().removesuffix(".exe")


def script_name(name: str, cmdline: list[str]) -> str:
    """
    The script or module an interpreter is running, or "" if it isn't one.

    >>> script_name("python3.12", ["python3.12", "-X", "dev", "/srv/app/worker.py", "--fast"])
    'worker.py'
    >>> script_name("python.exe", ["python.exe", "-m", "http.server"])
    'http.server'
    >>> script_name("java", ["java", "-Xmx1g", "-jar", "app.jar"])
    'app.jar'
    """
    match = _INTERPRETER.fullmatch(name)
    if not match or len(cmdline) < 2:
        return ""
    kind = match[1].lower()
    kind = {"pythonw": "python", "pypy": "python", "py": "python"}.get(kind, kind)
    kind = {"nodejs": "node", "bun": "node", "javaw": "java"}.get(kind, kind)
    arguments = iter(cmdline[1:])
    for argument in arguments:
        if argument in _FLAGS_WITH_VALUE.get(kind, ()):
            next(arguments, None)
        elif (kind, argument) in (("python", "-m"), ("java", "-jar")):
            return _basename(next(arguments, ""))
        elif argument in ("-c", "-e", "--eval", "-p", "--print"):
            return ""
        elif not argument.startswith("-"):
            return _basename(argument)
    return ""


def _basename(path: str) -> str:
    return re.split(r"[\\/]", path.rstrip("\\/"))[-1]


# Shells, terminals and desktops. What they start, a person started.
_PEOPLE_USE_THESE = re.compile(
    r"-?(ba|z|fi|da|k|tc|c|nu)?sh|cmd|powershell|pwsh|explorer|finder|dock|login"
    r"|windowsterminal|conhost|openconsole|terminal|iterm2|tmux.*|screen|sshd.*"
    r"|konsole|gnome-terminal.*|xterm|alacritty|kitty|wezterm.*",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ProcessInfo:
    """A process as it was when we looked. Fields the system hides from us are empty."""

    process: psutil.Process = field(compare=True, repr=False)
    pid: int = field(compare=False)
    name: str = field(compare=False)
    script: str = field(default="", compare=False)
    cmdline: tuple[str, ...] = field(default=(), compare=False, repr=False)
    username: str = field(default="", compare=False)
    started: float = field(default=0.0, compare=False)
    memory: int = field(default=0, compare=False)
    ports: tuple[int, ...] = field(default=(), compare=False)

    @property
    def label(self) -> str:
        """What to call it: the script if there is one, otherwise the program"""
        return self.script or self.name

    def __str__(self) -> str:
        return f"{self.label} ({self.pid})"


def describe(process: psutil.Process, ports: tuple[int, ...] = ()) -> ProcessInfo | None:
    """Look at a process. None if it has ended, or is a zombie: dead, but not yet collected."""

    def read(function, default):
        try:
            return function()
        except (psutil.AccessDenied, OSError, NotImplementedError):
            return default

    try:
        with process.oneshot():
            if read(process.status, "") == psutil.STATUS_ZOMBIE:
                return None
            name = read(process.name, "")
            cmdline = read(process.cmdline, [])
            return ProcessInfo(
                process,
                process.pid,
                name or "(unknown)",
                script_name(name, cmdline),
                tuple(cmdline),
                read(process.username, ""),
                read(process.create_time, 0.0),
                read(lambda: process.memory_info().rss, 0),
                ports,
            )
    except psutil.NoSuchProcess:
        return None


def listening_ports() -> dict[int, set[int]]:
    """The TCP ports each process listens on, by process ID. ID 0 has those of unknown owner."""
    owners: dict[int, set[int]] = {}
    try:
        connections: list[tuple[int | None, Any]] = [
            (connection.pid, connection) for connection in psutil.net_connections("tcp")
        ]
    except psutil.AccessDenied:
        # macOS only allows this for our own processes.
        connections = []
        for process in psutil.process_iter():
            try:
                connections += [(process.pid, c) for c in process.net_connections("tcp")]
            except (psutil.Error, OSError):
                continue
    for pid, connection in connections:
        if connection.status == psutil.CONN_LISTEN:
            owners.setdefault(pid or 0, set()).add(connection.laddr.port)
    return owners


def find(target: Target) -> list[ProcessInfo]:
    """
    Find the processes that match a target.

    Raises:
        TargetError: When the port is in use, but the system won't say by what
    """
    if target.port is not None:
        ports = listening_ports()
        pids = [pid for pid, listening in ports.items() if target.port in listening]
        if pids == [0]:
            raise TargetError(
                f"Something is using port {target.port}, but the system won't say what. "
                f"Try again {elevation_hint()}."
            )
        found = [
            describe(process, tuple(sorted(ports[process.pid])))
            for process in _processes(pid for pid in pids if pid)
        ]
    elif target.pid is not None:
        found = [describe(process) for process in _processes([target.pid])]
    else:
        found = [describe(process) for process in _named(target)]
    return sorted((info for info in found if info), key=lambda info: info.pid)


def _processes(pids: Iterable[int]) -> Iterator[psutil.Process]:
    for pid in pids:
        try:
            yield psutil.Process(pid)
        except (psutil.Error, ValueError, OverflowError):
            continue


def _named(target: Target) -> Iterator[psutil.Process]:
    # Command lines are slow to read, so only read those of interpreters.
    for process in psutil.process_iter(["name"]):
        name = process.info["name"] or ""
        if target.matches_name(name):
            yield process
        elif _INTERPRETER.fullmatch(name):
            try:
                if target.matches_name(script_name(name, process.cmdline())):
                    yield process
            except (psutil.Error, OSError):
                continue


def elevation_hint() -> str:
    """How to get more rights on this system"""
    return "in a terminal run as administrator" if WINDOWS else "with sudo"


def is_used_by_people(info: ProcessInfo) -> bool:
    """Is it a shell, terminal or desktop, rather than a program that starts things by itself?"""
    # A shell running a script does work by itself, but can't be told apart safely.
    return bool(_PEOPLE_USE_THESE.fullmatch(info.name.lower().removesuffix(".exe")))


class Guard:
    """Knows what must not be stopped: this program, what it runs in, and the system itself"""

    def __init__(self) -> None:
        own = psutil.Process()
        self.own = {own}
        try:
            self.own |= set(own.parents())
        except psutil.Error:
            pass

    def reason(self, info: ProcessInfo) -> str | None:
        """Why this process must be left alone, or None if it may be stopped"""
        if info.pid == os.getpid():
            return "it is Pyanide itself"
        if info.process in self.own:
            return "Pyanide is running inside it"
        if info.pid in ((0, 4) if WINDOWS else (0, 1)):
            return "the system needs it"
        critical = CRITICAL_NAMES.get("linux" if LINUX else sys.platform, set())
        if info.name.lower() in critical:
            return "the system needs it"
        if LINUX and _is_kernel_thread(info):
            return "it is part of the kernel"
        return None


def _is_kernel_thread(info: ProcessInfo) -> bool:
    try:
        return info.pid == 2 or info.process.ppid() == 2
    except psutil.Error:
        return False


# Everything opened from the desktop is a child of one of these.
_DESKTOPS = {"explorer.exe", "finder", "dock"}


def with_children(infos: Iterable[ProcessInfo], guard: Guard | None = None) -> list[ProcessInfo]:
    """
    Add everything these processes started. Parents come before their children.

    The children of a protected process are left out, as are those of the desktop: they are all the
    programs that the user has open.
    """
    guard = guard or Guard()
    result: dict[psutil.Process, ProcessInfo] = {}
    for info in infos:
        result.setdefault(info.process, info)
        if info.name.lower() in _DESKTOPS or guard.reason(info):
            continue
        try:
            children = info.process.children(recursive=True)
        except psutil.Error:
            continue
        for child in children:
            if child not in result and (child_info := describe(child)):
                result[child] = child_info
    return list(result.values())


def only_roots(infos: list[ProcessInfo]) -> list[ProcessInfo]:
    """Leave out those that another one on the list started"""
    listed = {info.process for info in infos}
    roots = []
    for info in infos:
        try:
            if listed.isdisjoint(info.process.parents()):
                roots.append(info)
        except psutil.Error:
            roots.append(info)
    return roots


STOPPED, FORCED, GONE, DENIED, PROTECTED, SURVIVED = (
    "stopped",
    "forced",
    "already gone",
    "not allowed",
    "protected",
    "still running",
)


@dataclass(frozen=True)
class Outcome:
    """What became of one process"""

    info: ProcessInfo
    result: str
    detail: str = ""

    @property
    def dead(self) -> bool:
        """Is it no longer running?"""
        return self.result in (STOPPED, FORCED, GONE)


def stop(
    infos: Iterable[ProcessInfo],
    *,
    force: bool = False,
    grace: float = 3.0,
    guard: Guard | None = None,
) -> list[Outcome]:
    """
    Stop processes: ask them to close, wait, then force those that are left.

    On Windows only programs with a window can be asked. Others are forced at once.

    Args:
        infos (Iterable[ProcessInfo]): What to stop. Children aren't added, see with_children.
        force (bool): Don't ask first
        grace (float): Seconds to wait after asking
        guard (Guard | None): Decides what is protected
    """
    guard = guard or Guard()
    outcomes: dict[psutil.Process, Outcome] = {}
    waiting: list[ProcessInfo] = []
    to_force: list[ProcessInfo] = []
    infos = list(dict.fromkeys(infos))

    for info in infos:
        if reason := guard.reason(info):
            outcomes[info.process] = Outcome(info, PROTECTED, reason)
        elif force or not _ask_to_close(info, outcomes):
            if info.process not in outcomes:
                to_force.append(info)
        else:
            waiting.append(info)

    # Force the ones that can't be asked right away, or a supervisor among them could restart things.
    _force(to_force, outcomes, STOPPED if not force else FORCED)
    left = _wait_until_gone(waiting, grace)
    for info in waiting:
        if info not in left:
            outcomes[info.process] = Outcome(info, STOPPED)
    _force(left, outcomes, FORCED)
    return [outcomes[info.process] for info in infos]


def _ask_to_close(info: ProcessInfo, outcomes: dict[psutil.Process, Outcome]) -> bool:
    """Ask politely. False if that isn't possible; the outcome is set if the matter is settled."""
    try:
        if WINDOWS:
            if not info.process.is_running():
                raise psutil.NoSuchProcess(info.pid)
            return _close_windows(info.pid)
        # psutil makes sure that the ID hasn't been reused by another process.
        info.process.terminate()
        return True
    except psutil.NoSuchProcess:
        outcomes[info.process] = Outcome(info, GONE)
    except psutil.AccessDenied:
        outcomes[info.process] = _denied(info)
    return False


def _denied(info: ProcessInfo) -> Outcome:
    return Outcome(info, DENIED, f"try again {elevation_hint()}")


def _force(infos: list[ProcessInfo], outcomes: dict[psutil.Process, Outcome], result: str) -> None:
    killed = []
    for info in infos:
        try:
            info.process.kill()
            killed.append(info)
        except psutil.NoSuchProcess:
            outcomes[info.process] = Outcome(info, STOPPED)
        except psutil.AccessDenied:
            # Windows also says this about a process that is just ending.
            if _wait_until_gone([info], 0.5):
                outcomes[info.process] = _denied(info)
            else:
                outcomes[info.process] = Outcome(info, result)
    left = _wait_until_gone(killed, 5.0)
    for info in killed:
        survived = info in left
        outcomes[info.process] = Outcome(info, SURVIVED if survived else result)


def _is_gone(process: psutil.Process) -> bool:
    try:
        return not process.is_running() or process.status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True
    except psutil.AccessDenied:
        return False


def _wait_until_gone(infos: list[ProcessInfo], timeout: float) -> list[ProcessInfo]:
    """Wait, and return those still running. Zombies count as gone, unlike in psutil.wait_procs."""
    deadline = time.monotonic() + timeout
    left = [info for info in infos if not _is_gone(info.process)]
    while left and time.monotonic() < deadline:
        time.sleep(0.02)
        left = [info for info in left if not _is_gone(info.process)]
    return left


def _close_windows(pid: int) -> bool:
    """Do what clicking X does, for each window of a process. False if it has none."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.PostMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    closed = []

    def visit(window, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(window):
            wm_close = 0x0010
            if user32.PostMessageW(window, wm_close, 0, 0):
                closed.append(window)
        return True

    user32.EnumWindows(callback_type(visit), 0)
    return bool(closed)


class ProcessTable:
    """Lists all processes. Remembers what can't change, since some of it is slow to read."""

    def __init__(self) -> None:
        self._known: dict[psutil.Process, ProcessInfo] = {}

    def refresh(self) -> list[ProcessInfo]:
        """The processes running now"""
        ports = listening_ports()
        current: dict[psutil.Process, ProcessInfo] = {}
        for process in psutil.process_iter():
            listening = tuple(sorted(ports.get(process.pid, ())))
            known = self._known.get(process)
            info: ProcessInfo | None
            if known is None:
                info = describe(process, listening)
            else:
                try:
                    memory = process.memory_info().rss
                except psutil.NoSuchProcess:
                    continue
                except (psutil.AccessDenied, OSError):
                    memory = known.memory
                if not memory and _is_gone(process):
                    continue  # a zombie
                info = ProcessInfo(
                    process,
                    known.pid,
                    known.name,
                    known.script,
                    known.cmdline,
                    known.username,
                    known.started,
                    memory,
                    listening,
                )
            if info:
                current[process] = info
        self._known = current
        return list(current.values())


def my_username() -> str:
    """The user running this program, in the form that ProcessInfo has"""
    try:
        return psutil.Process().username()
    except (psutil.Error, OSError, KeyError):
        return ""
