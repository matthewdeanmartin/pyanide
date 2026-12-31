import io
import json
import re
import subprocess
import sys

import pytest
from conftest import is_gone, wait_for

from pyanide import cli
from pyanide.processes import Target, find


def found(name):
    return wait_for(lambda: find(Target.parse(name)))


def test_kill(lab, capsys):
    name, process = lab.sleeper()
    found(name)
    assert cli.main(["kill", name, "--yes"]) == 0
    out = capsys.readouterr().out
    assert name in out
    assert "stopped" in out
    process.wait(5)
    assert cli.main(["kill", name, "--yes"]) == 1
    assert f"Nothing matches {name}" in capsys.readouterr().err


def test_dry_run_stops_nothing(lab, capsys):
    name, process = lab.sleeper()
    found(name)
    assert cli.main(["kill", name, "--dry-run"]) == 0
    assert "Nothing was stopped" in capsys.readouterr().out
    assert process.poll() is None


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.mark.parametrize(("answer", "code"), [("y\n", 0), ("n\n", 1), ("\n", 1)])
def test_asks_first(lab, monkeypatch, answer, code):
    name, process = lab.sleeper()
    found(name)
    monkeypatch.setattr(sys, "stdin", Terminal(answer))
    assert cli.main(["kill", name]) == code
    assert is_gone(process.pid) == (code == 0)


def test_needs_yes_when_it_cannot_ask(lab, monkeypatch, capsys):
    name, process = lab.sleeper()
    found(name)
    monkeypatch.setattr(sys, "stdin", io.StringIO("y\n"))
    assert cli.main(["kill", name]) == 1
    assert "--yes" in capsys.readouterr().err
    assert process.poll() is None


def test_kill_leaves_itself_alone(capsys):
    import os

    assert cli.main(["kill", str(os.getpid()), "--yes", "--no-children"]) == 1
    assert "Pyanide itself" in capsys.readouterr().out


def test_watch(lab, capsys):
    child, supervisor = lab.supervisor()
    found(child)
    assert cli.main(["watch", child, "--yes", "--every", "100ms", "--for", "4s"]) == 0
    out = capsys.readouterr().out
    assert f"{child} (" in out
    assert re.search(
        rf"came back after .*, started by {re.escape(supervisor)} \(\d+\); stopped", out
    )
    assert re.search(rf"{re.escape(child)} came back (once|twice|\d+ times)\.", out)
    assert "To stop that too: pyanide kill" in out


def test_watch_something_that_stays_away(capsys):
    assert cli.main(["watch", "no-such-program", "--yes", "--for", "0.1"]) == 0
    out = capsys.readouterr().out
    assert "Nothing matches no-such-program now." in out
    assert "did not come back" in out


def test_why(lab, capsys):
    child, supervisor = lab.supervisor()
    found(child)
    assert cli.main(["why", child]) == 0
    assert supervisor in capsys.readouterr().out
    assert cli.main(["why", child, "--json"]) == 0
    [explanation] = json.loads(capsys.readouterr().out)
    assert explanation["script"] == child
    assert supervisor in [ancestor["script"] for ancestor in explanation["ancestors"]]
    assert cli.main(["why", "no-such-program"]) == 1


def test_list(lab, capsys):
    name, _ = lab.sleeper()
    found(name)
    assert cli.main(["list", name, "--mine"]) == 0
    assert name in capsys.readouterr().out
    assert cli.main(["list", name, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["script"] == name
    assert cli.main(["list", name, "--ports"]) == 1


def test_run(capsys):
    assert cli.main(["run", "--", sys.executable, "-c", "raise SystemExit(5)"]) == 5
    sleep = [sys.executable, "-c", "import time; time.sleep(60)"]
    assert cli.main(["run", "--time", "0.3", "--", *sleep]) == cli.TIMED_OUT
    assert "stopped after 0.3s" in capsys.readouterr().err
    assert cli.main(["run", "--memory", "1MB", *sleep]) == cli.OUT_OF_MEMORY
    assert "over the limit of 1 MB" in capsys.readouterr().err
    assert cli.main(["run"]) == cli.USAGE_ERROR
    assert cli.main(["run", "no-such-program"]) == 1


@pytest.mark.parametrize(
    "arguments",
    [["kill", ":0"], ["watch", "x", "--every", "soon"], ["kil", "x"], ["run", "--memory", "lots"]],
)
def test_usage_errors(arguments, capsys):
    with pytest.raises(SystemExit) as error:
        cli.main(arguments)
    assert error.value.code == 2
    assert "error:" in capsys.readouterr().err


def test_help(capsys):
    assert cli.main([]) == 2
    assert "pyanide kill :8080" in capsys.readouterr().out


def test_old_style_only_with_python_m(monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "kill_process_by_name", lambda *a: calls.append(a))
    assert cli.main(["vim", "-i", "5"], allow_old_style=True) == 0
    assert calls == [("vim", 5)]
    with pytest.raises(SystemExit):
        cli.main(["vim"])
    assert len(calls) == 1


def test_python_m():
    command = [sys.executable, "-m", "pyanide", "--version"]
    assert subprocess.check_output(command, text=True).startswith("pyanide ")


def test_without_tk(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "tkinter", None)
    monkeypatch.delitem(sys.modules, "pyanide.gui", raising=False)
    assert cli.main(["gui"]) == 1
    assert "python3-tk" in capsys.readouterr().err
