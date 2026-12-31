import sys
import threading
import time

import pytest

from pyanide import limit_memory, run_limited
from pyanide.units import parse_duration, parse_size

MB = 1024 * 1024
HOG = "import time\nx = []\nwhile True: x.append(bytearray(5_000_000)); time.sleep(0.01)"


def python(code):
    return [sys.executable, "-c", code]


def test_command_within_limits():
    result = run_limited(python("raise SystemExit(3)"), memory=500 * MB, seconds=30)
    assert (result.exit_code, result.stopped_by) == (3, None)


def test_too_much_memory():
    result = run_limited(python(HOG), memory=150 * MB)
    assert result.stopped_by == "memory"
    assert result.peak_memory > 150 * MB
    assert result.seconds < 20


def test_memory_of_children_counts():
    code = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {HOG!r}])"
    assert run_limited(python(code), memory=200 * MB, seconds=30).stopped_by == "memory"


def test_too_much_time():
    result = run_limited(python("import time; time.sleep(60)"), seconds=0.5)
    assert result.stopped_by == "time"
    assert result.seconds < 15


def test_no_such_program():
    with pytest.raises(FileNotFoundError, match="no-such-program"):
        run_limited(["no-such-program"])


def test_function_within_limit():
    @limit_memory(200 * MB)
    def add(a, b=1):
        """Add"""
        return a + b

    assert add(1, b=2) == 3
    assert add.__doc__ == "Add"


def test_function_is_ended_while_it_runs():
    progress = []

    @limit_memory(60 * MB)
    def greedy():
        kept = []
        for i in range(2000):
            try:
                kept.append(bytearray(b"x") * MB)
                progress.append(i)
                time.sleep(0.002)
            except Exception:
                pytest.fail("the function could catch it")

    with pytest.raises(MemoryError, match="greedy used more than 60 MB"):
        greedy()
    assert len(progress) < 1500
    # The program carries on, with nothing left over that goes off later.
    time.sleep(0.2)
    assert sum(range(1000)) == 499500


def test_function_that_was_too_quick_to_catch():
    @limit_memory(20 * MB)
    def quick():
        return bytearray(b"x") * (100 * MB)

    with pytest.raises(MemoryError):
        quick()


def test_errors_of_the_function_pass_through():
    @limit_memory(200 * MB)
    def fail():
        raise KeyError("mine")

    with pytest.raises(KeyError):
        fail()


def test_function_that_catches_everything():
    @limit_memory(60 * MB)
    def stubborn():
        kept = []
        for _ in range(300):
            try:
                kept.append(bytearray(b"x") * MB)
                time.sleep(0.002)
            except BaseException:
                break

    with pytest.raises(MemoryError):
        stubborn()


def test_works_while_being_traced():
    """Python 3.11 had trouble with this. See limit_memory."""

    @limit_memory(200 * MB)
    def add(a, b):
        return a + b

    before = sys.gettrace()
    sys.settrace(lambda *_: None)
    try:
        assert [add(i, 1) for i in range(20)] == list(range(1, 21))
    finally:
        sys.settrace(before)


def test_limit_works_in_another_thread():
    caught = []

    @limit_memory(60 * MB)
    def greedy():
        kept = []
        while True:
            kept.append(bytearray(b"x") * MB)
            time.sleep(0.002)

    def work():
        try:
            greedy()
        except MemoryError as error:
            caught.append(error)

    thread = threading.Thread(target=work)
    thread.start()
    thread.join(30)
    assert len(caught) == 1


@pytest.mark.parametrize("text", ["", "MB", "-1", "5 parsecs", "1.2.3GB"])
def test_bad_sizes_and_durations(text):
    with pytest.raises(ValueError, match="Try"):
        parse_size(text)
    with pytest.raises(ValueError, match="Try"):
        parse_duration(text)


def test_sizes():
    assert parse_size("1 GiB") == parse_size("1024mb") == 1024 * MB
    assert parse_size("10") == 10
