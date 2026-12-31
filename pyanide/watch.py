"""Keep something dead: stop it whenever it appears, and find out what brings it back."""

from __future__ import annotations

import threading
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

import psutil

from pyanide.processes import (
    PROTECTED,
    Guard,
    Outcome,
    ProcessInfo,
    Target,
    TargetError,
    find,
    is_used_by_people,
    only_roots,
    stop,
    with_children,
)
from pyanide.why import Explanation, explain


@dataclass(frozen=True)
class Sighting:
    """One time that the target was found running"""

    explanation: Explanation
    outcomes: list[Outcome]
    # Seconds since it was last stopped, or None if it was there from the start
    back_after: float | None
    # What became of the process that started it, if that was to be stopped too
    starter_outcomes: list[Outcome] = field(default_factory=list)

    @property
    def dead(self) -> bool:
        """Was it stopped?"""
        return all(outcome.dead for outcome in self.outcomes)


class Watcher:
    """
    Stops every process that matches a target, again and again.

    Args:
        target (Target): A name or port. A process ID can't come back.
        every (float): Seconds between looks
        force (bool): Don't ask processes to close first
        stop_starter (bool): Also stop what starts it again
        on_sighting (Callable[[Sighting], None]): Called each time it is found
        on_problem (Callable[[str], None]): Called when looking fails. It keeps trying.
    """

    def __init__(
        self,
        target: Target,
        *,
        every: float = 1.0,
        force: bool = False,
        stop_starter: bool = False,
        on_sighting: Callable[[Sighting], None] = lambda sighting: None,
        on_problem: Callable[[str], None] = lambda problem: None,
    ) -> None:
        if target.pid is not None:
            raise TargetError(
                "A process gets a new ID when it comes back. Use its name or :port instead."
            )
        self.target = target
        self.every = every
        self.force = force
        self.stop_starter = stop_starter
        self.on_sighting = on_sighting
        self.on_problem = on_problem
        self.returns = 0
        self.starters: Counter[ProcessInfo] = Counter()
        self._guard = Guard()
        self._last_stopped: float | None = None
        # Reported once, since they can't be stopped
        self._given_up: set[psutil.Process] = set()
        self._last_problem = ""
        self._done = threading.Event()

    def look(self) -> list[Sighting]:
        """Look once, and stop what is found"""
        found = [i for i in find(self.target) if i.process not in self._given_up]
        sightings = []
        for info in only_roots(found):
            # First of all, or the trail goes cold.
            explanation = explain(info)
            outcomes = stop(with_children([info], self._guard), force=self.force, guard=self._guard)
            back_after = None
            if self._last_stopped is not None:
                back_after = max(0.0, time.time() - self._last_stopped)
            if not outcomes[0].dead:
                self._given_up.add(info.process)
            starter_outcomes: list[Outcome] = []
            if back_after is not None:
                self.returns += 1
                if starter := explanation.starter:
                    self.starters[starter] += 1
                    if self.stop_starter:
                        starter_outcomes = self._stop_starter(starter)
            sighting = Sighting(explanation, outcomes, back_after, starter_outcomes)
            sightings.append(sighting)
            self.on_sighting(sighting)
        if any(sighting.dead for sighting in sightings):
            self._last_stopped = time.time()
        return sightings

    def _stop_starter(self, starter: ProcessInfo) -> list[Outcome]:
        if is_used_by_people(starter):
            reason = "people work in it, so stop it yourself if you mean to"
            return [Outcome(starter, PROTECTED, reason)]
        return stop(with_children([starter], self._guard), force=self.force, guard=self._guard)

    def run(self, duration: float | None = None) -> None:
        """Keep looking until the time is up or cancel is called"""
        end = None if duration is None else time.monotonic() + duration
        while not self._done.is_set():
            try:
                self.look()
                self._last_problem = ""
            except (TargetError, psutil.Error, OSError) as error:
                if str(error) != self._last_problem:
                    self._last_problem = str(error)
                    self.on_problem(str(error))
            pause = self.every
            if end is not None:
                pause = min(pause, end - time.monotonic())
                if pause <= 0:
                    return
            self._done.wait(pause)

    def cancel(self) -> None:
        """End run, from any thread"""
        self._done.set()
