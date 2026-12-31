"""
Kill processes and make them stay dead.
"""

from pyanide.limits import LimitedRun, limit_memory, run_limited
from pyanide.main import (
    kill_current_process,
    kill_function_on_high_memory_usage,
    kill_process_by_name,
)
from pyanide.processes import (
    Outcome,
    ProcessInfo,
    Target,
    TargetError,
    find,
    stop,
    with_children,
)
from pyanide.watch import Sighting, Watcher
from pyanide.why import Explanation, Service, explain

__all__ = [
    "Explanation",
    "LimitedRun",
    "Outcome",
    "ProcessInfo",
    "Service",
    "Sighting",
    "Target",
    "TargetError",
    "Watcher",
    "explain",
    "find",
    "kill_current_process",
    "kill_function_on_high_memory_usage",
    "kill_process_by_name",
    "limit_memory",
    "run_limited",
    "stop",
    "with_children",
]
