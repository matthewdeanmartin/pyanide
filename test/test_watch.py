import threading

import pytest
from conftest import LISTEN, free_port, wait_for

from pyanide import processes, watch
from pyanide.processes import Outcome, Target, TargetError, find
from pyanide.watch import Watcher


def test_ids_cannot_be_watched():
    with pytest.raises(TargetError, match="new ID"):
        Watcher(Target.parse("123"))


def test_names_what_brings_it_back(lab):
    child, supervisor = lab.supervisor()
    wait_for(lambda: find(Target.parse(child)))
    sightings = []
    watcher = Watcher(Target.parse(child), every=0.1, on_sighting=sightings.append)
    thread = threading.Thread(target=watcher.run)
    thread.start()
    wait_for(lambda: watcher.returns >= 2)
    watcher.cancel()
    thread.join(10)

    assert not thread.is_alive()
    assert sightings[0].back_after is None
    assert sightings[1].back_after > 0
    assert all(sighting.dead for sighting in sightings)
    [(starter, count)] = watcher.starters.most_common()
    assert starter.label == supervisor
    assert count == watcher.returns


def test_stop_starter_ends_it(lab):
    child, supervisor = lab.supervisor()
    wait_for(lambda: find(Target.parse(child)))
    watcher = Watcher(Target.parse(child), every=0.1, stop_starter=True)
    watcher.run(duration=4)
    assert watcher.returns >= 1
    assert find(Target.parse(supervisor)) == []
    assert find(Target.parse(child)) == []


def test_watch_a_port(lab):
    port = free_port()
    watcher = Watcher(Target.parse(f":{port}"))
    assert watcher.look() == []
    lab.start(LISTEN, port)
    [sighting] = wait_for(watcher.look)
    assert sighting.dead
    assert watcher.returns == 0


def test_shell_is_left_alone(lab, monkeypatch):
    name, _ = lab.sleeper()
    [info, *_] = wait_for(lambda: find(Target.parse(name)))
    monkeypatch.setattr(watch, "stop", lambda *a, **k: pytest.fail("stopped"))
    shell = type(info)(info.process, info.pid, "bash")
    [outcome] = Watcher(Target.parse("x"))._stop_starter(shell)
    assert outcome.result == processes.PROTECTED


def test_gives_up_on_what_it_cannot_stop(lab, monkeypatch):
    name, _ = lab.sleeper()
    wait_for(lambda: find(Target.parse(name)))
    monkeypatch.setattr(
        watch, "stop", lambda infos, **k: [Outcome(i, processes.DENIED) for i in infos]
    )
    watcher = Watcher(Target.parse(name))
    assert not watcher.look()[0].dead
    remaining = watcher.look()
    # On Windows a virtual environment's python.exe has a second process, now on its own.
    assert len(remaining) <= 1
    assert watcher.look() == []
    assert watcher.returns == 0


def test_problems_are_reported_once(monkeypatch):
    def fail(target):
        raise TargetError("won't say")

    monkeypatch.setattr(watch, "find", fail)
    problems = []
    Watcher(Target.parse(":80"), every=0.01, on_problem=problems.append).run(0.1)
    assert problems == ["won't say"]
