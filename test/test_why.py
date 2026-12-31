import os
import subprocess
import sys
from types import SimpleNamespace

import psutil
import pytest
from conftest import wait_for

from pyanide import why
from pyanide.processes import ProcessInfo, Target, describe, find
from pyanide.why import explain, find_service, parse_cgroup, parse_launchctl


def test_explains_who_started_it(lab):
    child, supervisor = lab.supervisor()
    for info in wait_for(lambda: find(Target.parse(child))):
        explanation = explain(info)
        assert explanation.starter.label == supervisor
        assert os.getpid() in [ancestor.pid for ancestor in explanation.ancestors]
        assert find_service(info, explanation.ancestors) == explanation.service


def test_process_that_has_ended(lab):
    name, process = lab.sleeper()
    info = wait_for(lambda: find(Target.parse(name)))[0]
    lab.clean_up()
    process.wait()
    wait_for(lambda: not info.process.is_running())
    explanation = explain(info)
    assert explanation.ancestors == ()
    assert explanation.starter is None


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_windows_service():
    spooler = psutil.win_service_get("Spooler")
    if spooler.status() != "running":
        pytest.skip("no print spooler here")
    explanation = explain(describe(psutil.Process(spooler.pid())))
    assert explanation.service.name == "Spooler"


def chain(*names):
    return tuple(ProcessInfo(psutil.Process(), n, name) for n, name in enumerate(names))


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_what_people_start_does_not_belong_to_a_service(monkeypatch):
    services = [SimpleNamespace(pid=lambda: 1, name=lambda: "Host")]
    monkeypatch.setattr(psutil, "win_service_iter", lambda: services)

    def service(*names):
        info, *ancestors = chain(*names)
        return find_service(info, tuple(ancestors))

    assert service("node.exe", "nssm.exe", "services.exe").name == "Host"
    assert service("node.exe", "svchost.exe", "services.exe") is None
    assert service("node.exe", "sshd.exe", "services.exe") is None


def test_cgroups():
    assert parse_cgroup("0::/init.scope\n") is None
    unit = "0::/user.slice/user-1.slice/user@1.service/app.slice/a.service"
    assert parse_cgroup(unit).stop_command == "systemctl --user stop a.service"
    app = "0::/user.slice/user-1.slice/user@1.service/app.slice/app-code@2f.service"
    assert parse_cgroup(app) is None
    terminal = "0::/user.slice/user@1.service/app.slice/term.service/spawn-1.scope"
    assert parse_cgroup(terminal) is None
    # The older version, with a line for each controller
    assert parse_cgroup("2:cpu:/\n1:name=systemd:/system.slice/b.service").name == "b.service"


def test_launchd(monkeypatch):
    listing = "PID\tStatus\tLabel\n-\t0\tcom.off\n7\t0\tapplication.com.app.1\n8\t0\tcom.job\n"
    assert parse_launchctl(listing, 7) is None
    assert parse_launchctl(listing, 9) is None
    chain = tuple(SimpleNamespace(pid=pid) for pid in (30, 8, 1))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=listing))
    assert why._launchd_service(chain).name == "com.job"
    assert why._launchd_service(chain[:1]) is None
