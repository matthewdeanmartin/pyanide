"""The functions of Pyanide 1.0 and 1.1. New code can use the other modules, which do more."""

import os
import signal
import sys
import time

import psutil

from pyanide.limits import limit_memory
from pyanide.processes import Guard, describe


def kill_process_by_name(name: str, interval: float, max_cycles: int = 10) -> None:
    """
    Kills a process by name and periodically checks if it has come back.

    The name must match exactly. See pyanide.watch.Watcher for more control.

    Args:
        name (str): Name of the program
        interval (float): Seconds between checks
        max_cycles (int): How many times to check
    """
    guard = Guard()
    for cycle in range(max_cycles):
        if cycle:
            time.sleep(interval)
        for process in psutil.process_iter(["pid", "name"]):
            if process.info["name"] != name:
                continue
            try:
                info = describe(process) if isinstance(process, psutil.Process) else None
                if info and (reason := guard.reason(info)):
                    print(f"Left {info} alone, because {reason}")
                    continue
                process.kill()
                print(f"Killed process {name}")
            except psutil.NoSuchProcess:
                continue
            except psutil.AccessDenied:
                print(f"Not allowed to kill {name} ({process.info['pid']})")


def kill_current_process() -> None:
    """Kills the current process."""
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        process_terminate = 1
        handle = kernel32.OpenProcess(process_terminate, False, os.getpid())
        kernel32.TerminateProcess(handle, -1)
    else:
        os.kill(os.getpid(), signal.SIGTERM)


def kill_function_on_high_memory_usage(max_memory_usage: int):
    """
    Ends a function with MemoryError if it uses too many bytes of memory.

    This is limit_memory by its first name. Before 1.2 it let the function finish, then killed the
    whole program.
    """
    return limit_memory(max_memory_usage)
