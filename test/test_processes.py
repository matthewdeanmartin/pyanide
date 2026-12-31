import os
import sys
from dataclasses import replace

import psutil
import pytest
from conftest import LISTEN, free_port, is_gone, wait_for

from pyanide import processes
from pyanide.processes import (
    DENIED,
    FORCED,
    GONE,
    PROTECTED,
    STOPPED,
    Guard,
    ProcessTable,
    Target,
    TargetError,
    describe,
    find,
    is_used_by_people,
    only_roots,
    stop,
    with_children,
)

POSIX = os.name == "posix"


def found(name):
    return wait_for(lambda: find(Target.parse(name)))


@pytest.mark.parametrize("text", ["", "  ", "*", "?*", ".", ":", ":http", ":0", ":65536"])
def test_bad_targets(text):
    with pytest.raises(TargetError):
        Target.parse(text)


def test_wildcards_in_names():
    assert Target.parse("node*").matches_name("nodemon")
    assert not Target.parse("node").matches_name("nodemon", "")


@pytest.mark.parametrize(
    ("name", "command", "script"),
    [
        ("python", "python -c pass", ""),
        ("python", "python", ""),
        ("Python", "Python -W error /a/b.py", "b.py"),
        ("python.exe", r"python.exe C:\app\b.py", "b.py"),
        ("node", "node --require x.js server.js", "server.js"),
        ("node", "node -e 1", ""),
        ("java", "java -cp lib com.example.Main", "com.example.Main"),
        ("bash", "bash script.sh", ""),
    ],
)
def test_script_names(name, command, script):
    assert processes.script_name(name, command.split(" ")) == script


def test_find_by_script_name_and_id(lab):
    name, process = lab.sleeper()
    infos = found(name)
    assert infos[0].label == name
    assert process.pid in [info.pid for info in infos]
    assert [i.pid for i in find(Target.parse(str(process.pid)))] == [process.pid]
    # In other cases, and with a wildcard
    for text in (name.upper(), name[:-3] + "*"):
        assert process.pid in [info.pid for info in find(Target.parse(text))]


def test_nothing_found():
    assert find(Target.parse("no-such-program-anywhere")) == []
    assert find(Target.parse(str(2**31 - 5))) == []
    assert find(Target.parse(f":{free_port()}")) == []


def test_find_by_port_and_stop(lab):
    port = free_port()
    name, _ = lab.start(LISTEN, port)
    [info] = found(f":{port}")
    assert info.label == name
    assert info.ports == (port,)
    assert stop([info])[0].dead
    assert find(Target.parse(f":{port}")) == []


def test_port_of_unknown_owner(monkeypatch):
    monkeypatch.setattr(processes, "listening_ports", lambda: {0: {80}})
    with pytest.raises(TargetError, match="won't say what"):
        find(Target.parse(":80"))


def test_ports_without_permission_to_see_all(lab, monkeypatch):
    """As on macOS"""
    port = free_port()
    lab.start(LISTEN, port)
    found(f":{port}")

    def refuse(kind):
        raise psutil.AccessDenied

    monkeypatch.setattr(psutil, "net_connections", refuse)
    assert len(find(Target.parse(f":{port}"))) == 1


def test_stop_includes_children(lab):
    child, supervisor = lab.supervisor()
    pids = [info.pid for info in found(child)]
    outcomes = stop(with_children(found(supervisor)), grace=5)
    assert all(outcome.dead for outcome in outcomes)
    assert set(pids) <= {outcome.info.pid for outcome in outcomes}
    assert all(is_gone(pid) for pid in pids)
    assert find(Target.parse(child)) == []


def test_only_roots(lab):
    child, supervisor = lab.supervisor()
    found(child)
    family = with_children(only_roots(found(supervisor)))
    assert len(family) >= 2
    assert only_roots(family) == family[:1]


@pytest.mark.skipif(not POSIX, reason="needs signals")
def test_stubborn_process_is_forced(lab):
    ready = lab.folder / "ready"
    name, _ = lab.start(
        "import signal, sys, time, pathlib\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "pathlib.Path(sys.argv[1]).touch()\n"
        "time.sleep(60)",
        ready,
    )
    wait_for(ready.exists)
    assert [o.result for o in stop(found(name), grace=0.3)] == [FORCED]


@pytest.mark.skipif(not POSIX, reason="needs signals")
def test_process_gets_to_clean_up(lab):
    ready, cleaned = lab.folder / "ready", lab.folder / "cleaned"
    name, _ = lab.start(
        "import signal, sys, time, pathlib\n"
        "def end(*_):\n"
        "    pathlib.Path(sys.argv[2]).touch(); sys.exit()\n"
        "signal.signal(signal.SIGTERM, end)\n"
        "pathlib.Path(sys.argv[1]).touch()\n"
        "time.sleep(60)",
        ready,
        cleaned,
    )
    wait_for(ready.exists)
    assert [o.result for o in stop(found(name))] == [STOPPED]
    assert cleaned.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_window_is_closed_like_a_user_would(lab):
    ready, cleaned = lab.folder / "ready", lab.folder / "cleaned"
    name, _ = lab.start(
        "import sys, tkinter, pathlib\n"
        "root = tkinter.Tk()\n"
        "def end():\n"
        "    pathlib.Path(sys.argv[2]).touch(); root.destroy()\n"
        "root.protocol('WM_DELETE_WINDOW', end)\n"
        "root.after(300, pathlib.Path(sys.argv[1]).touch)\n"
        "root.mainloop()",
        ready,
        cleaned,
    )
    wait_for(ready.exists)
    outcomes = stop([i for i in found(name) if processes._close_windows(i.pid)])
    assert [o.result for o in outcomes] in ([STOPPED], [GONE])
    assert cleaned.exists()


def test_stopping_what_has_ended(lab):
    name, process = lab.sleeper()
    infos = found(name)
    stop(infos, force=True)
    process.wait()
    assert {o.result for o in stop(infos)} == {GONE}


def test_denied(lab, monkeypatch):
    name, _ = lab.sleeper()
    infos = found(name)

    def refuse(self):
        raise psutil.AccessDenied(self.pid)

    monkeypatch.setattr(psutil.Process, "terminate", refuse)
    monkeypatch.setattr(psutil.Process, "kill", refuse)
    outcomes = stop(infos)
    assert {o.result for o in outcomes} == {DENIED}
    assert not any(o.dead for o in outcomes)


def test_never_stops_itself_or_what_it_runs_in(monkeypatch):
    monkeypatch.setattr(psutil.Process, "kill", lambda self: pytest.fail("killed"))
    monkeypatch.setattr(psutil.Process, "terminate", lambda self: pytest.fail("killed"))
    own = psutil.Process()
    family = [info for p in [own, *own.parents()] if (info := describe(p))]
    outcomes = stop(family, force=True)
    assert {o.result for o in outcomes} == {PROTECTED}
    assert outcomes[0].detail == "it is Pyanide itself"


@pytest.mark.parametrize(
    ("platform", "name"),
    [("win32", "CSRSS.exe"), ("linux", "systemd"), ("darwin", "WindowServer")],
)
def test_critical_processes_are_protected(lab, monkeypatch, platform, name):
    script, _ = lab.sleeper()
    info = replace(found(script)[0], name=name)
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(processes, "LINUX", platform == "linux")
    assert Guard().reason(info) == "the system needs it"


def test_table_sees_processes_come_and_go(lab):
    table = ProcessTable()
    own = next(info for info in table.refresh() if info.pid == os.getpid())
    assert own.memory > 0
    name, _ = lab.sleeper()
    infos = wait_for(lambda: [i for i in table.refresh() if i.label == name])
    stop(infos, force=True)
    assert name not in [info.label for info in table.refresh()]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("bash", True),
        ("-zsh", True),
        ("Explorer.EXE", True),
        ("sshd-session", True),
        ("node", False),
        ("supervisord", False),
        ("bashful", False),
    ],
)
def test_used_by_people(name, expected):
    assert is_used_by_people(processes.ProcessInfo(psutil.Process(), 1, name)) == expected


def test_children_of_protected_processes_are_left_alone(lab):
    """Or `pyanide kill 1` would take everything along"""
    name, _ = lab.sleeper()
    found(name)
    own = describe(psutil.Process())
    assert own.process.children()
    assert with_children([own]) == [own]


def test_closing_the_desktop_does_not_close_every_program(lab):
    child, supervisor = lab.supervisor()
    found(child)
    desktop = replace(only_roots(found(supervisor))[0], name="explorer.exe")
    assert with_children([desktop]) == [desktop]
