"""Run something, and stop it if it takes too much memory or time."""

from __future__ import annotations

import ctypes
import functools
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

import psutil

from pyanide.processes import describe, stop
from pyanide.units import format_size

CHECK_EVERY = 0.05


@dataclass(frozen=True)
class LimitedRun:
    """How a command ended"""

    exit_code: int
    # "memory", "time", or None if it ended by itself
    stopped_by: str | None
    peak_memory: int
    seconds: float


def run_limited(
    command: Sequence[str], *, memory: int | None = None, seconds: float | None = None
) -> LimitedRun:
    """
    Run a command, and stop it and everything it started if it goes over a limit.

    Memory is that of the command and everything it started, added up. It is checked 20 times a second,
    so a greedy command can briefly go over.

    Args:
        command (Sequence[str]): The program and its arguments
        memory (int | None): Most bytes to use
        seconds (float | None): Longest time to run

    Raises:
        FileNotFoundError: When there is no such program
    """
    program = shutil.which(command[0])
    if program is None:
        raise FileNotFoundError(f"There is no program called {command[0]!r}.")
    started = time.monotonic()
    child = subprocess.Popen([program, *command[1:]])
    # Remember everything it starts, in case the process in between exits.
    family = {psutil.Process(child.pid)} if psutil.pid_exists(child.pid) else set()
    peak = 0
    stopped_by = None
    try:
        while child.poll() is None:
            used = _memory_of(family)
            peak = max(peak, used)
            if memory is not None and used > memory:
                stopped_by = "memory"
            elif seconds is not None and time.monotonic() - started > seconds:
                stopped_by = "time"
            if stopped_by:
                break
            time.sleep(CHECK_EVERY)
    finally:
        # Also on Ctrl+C
        if child.poll() is None:
            # A memory hog gets no chance to take more.
            _stop_all(family, force=stopped_by == "memory")
            child.wait()
    return LimitedRun(child.returncode, stopped_by, peak, time.monotonic() - started)


def _memory_of(family: set[psutil.Process]) -> int:
    for process in list(family):
        try:
            family.update(process.children(recursive=True))
        except psutil.Error:
            family.discard(process)
    total = 0
    for process in family:
        try:
            total += process.memory_info().rss
        except psutil.Error:
            continue
    return total


def _stop_all(family: set[psutil.Process], force: bool) -> None:
    _memory_of(family)
    stop([info for process in family if (info := describe(process))], force=force)


class _OverLimit(BaseException):
    """Raised inside the function. Not an Exception, so that the function doesn't catch it."""


Function = TypeVar("Function", bound=Callable[..., Any])


def limit_memory(max_bytes: int) -> Callable[[Function], Function]:
    """
    Make a decorator that ends a function with MemoryError when it uses too much memory.

    The program carries on. Memory is measured for the whole process, as growth since the call. A
    single long call into C code, such as creating one huge list, can only be ended afterwards.
    """

    def decorator(function: Function) -> Function:
        @functools.wraps(function)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            process = psutil.Process()
            before = process.memory_info().rss
            caller = ctypes.c_ulong(threading.get_ident())
            raise_in_thread = ctypes.pythonapi.PyThreadState_SetAsyncExc
            lock = threading.Lock()
            finished = threading.Event()
            raised = threading.Event()

            def over_limit() -> bool:
                return process.memory_info().rss - before > max_bytes

            def monitor() -> None:
                while not finished.wait(CHECK_EVERY):
                    if over_limit():
                        with lock:
                            if not finished.is_set():
                                raised.set()
                                raise_in_thread(caller, ctypes.py_object(_OverLimit))
                        return

            def finish() -> None:
                with lock:
                    finished.set()
                if raised.is_set():
                    # Let it arrive here rather than in the caller's code. Python can also take it
                    # back, but 3.11 then loops forever while a debugger or coverage is active.
                    for _ in range(10):
                        time.sleep(0.001)
                    # The function caught it.
                    raise _OverLimit

            try:
                threading.Thread(target=monitor, daemon=True).start()
                try:
                    result = function(*args, **kwargs)
                    exceeded = over_limit()
                except _OverLimit:
                    raise
                except BaseException:
                    finish()
                    raise
                finish()
            except _OverLimit:
                exceeded = True
            finally:
                finished.set()
            if exceeded:
                limit = format_size(max_bytes)
                raise MemoryError(f"{function.__name__} used more than {limit} of memory")
            return result

        return wrapper  # type: ignore[return-value]

    return decorator
