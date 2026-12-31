import subprocess
import sys
from unittest.mock import Mock, patch

import psutil
import pytest

from pyanide import kill_process_by_name


@pytest.fixture()
def mock_process_list():
    mock_process_list = [
        Mock(info={"pid": 1, "name": "vim"}),
        Mock(info={"pid": 2, "name": "notepad"}),
    ]
    return mock_process_list


@patch("psutil.process_iter")
def test_kill_process(mock_process_iter, mock_process_list):
    # Mock the process list
    mock_process_iter.return_value = mock_process_list

    # Call the function
    kill_process_by_name("vim", 0, max_cycles=1)

    # Assert that the process was killed
    mock_process_list[0].kill.assert_called_once()


@patch("psutil.process_iter")
def test_not_kill_process(mock_process_iter, mock_process_list):
    # Mock the process list
    mock_process_iter.return_value = mock_process_list

    # Call the function
    kill_process_by_name("fake_process", 0, max_cycles=1)

    # Assert that the process was not killed
    mock_process_list[0].kill.assert_not_called()
    mock_process_list[1].kill.assert_not_called()


@patch("psutil.process_iter")
def test_carries_on_when_not_allowed(mock_process_iter, capsys):
    stubborn = Mock(info={"pid": 1, "name": "vim"})
    stubborn.kill.side_effect = psutil.AccessDenied(1)
    gone = Mock(info={"pid": 2, "name": "vim"})
    gone.kill.side_effect = psutil.NoSuchProcess(2)
    other = Mock(info={"pid": 3, "name": "vim"})
    mock_process_iter.return_value = [stubborn, gone, other]
    kill_process_by_name("vim", 0, max_cycles=1)
    other.kill.assert_called_once()
    assert "Not allowed to kill vim (1)" in capsys.readouterr().out


def test_does_not_kill_itself(monkeypatch, capsys):
    monkeypatch.setattr(psutil.Process, "kill", lambda self: pytest.fail("killed"))
    own = psutil.Process()
    monkeypatch.setattr(psutil, "process_iter", lambda attrs: iter([own]))
    own.info = {"pid": own.pid, "name": own.name()}
    kill_process_by_name(own.name(), 0, max_cycles=1)
    assert "Pyanide itself" in capsys.readouterr().out


def test_kill_current_process():
    code = "import pyanide; pyanide.kill_current_process(); print('alive')"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True)
    assert result.returncode != 0
    assert b"alive" not in result.stdout
