"""
The tests stop real processes, but only ones they started: every script gets a name that nothing
else on the computer can have.
"""

import socket
import subprocess
import sys
import time
import uuid

import psutil
import pytest

from pyanide.processes import _is_gone


class Lab:
    """Starts processes for a test"""

    def __init__(self, folder):
        self.folder = folder
        self.started = []

    def start(self, code, *arguments, name="victim"):
        """Run a script. Returns its unique name and its Popen."""
        script = self.folder / f"{name}-{uuid.uuid4().hex}.py"
        script.write_text(code, encoding="utf-8")
        process = subprocess.Popen([sys.executable, str(script), *map(str, arguments)])
        self.started.append(psutil.Process(process.pid))
        return script.name, process

    def sleeper(self):
        """Run a script that does nothing"""
        return self.start("import time; time.sleep(60)")

    def supervisor(self, child_code="import time; time.sleep(60)"):
        """Run a script that starts another one again whenever it ends. Returns both names."""
        child = self.folder / f"child-{uuid.uuid4().hex}.py"
        child.write_text(child_code, encoding="utf-8")
        name, _ = self.start(
            "import subprocess, sys, time\n"
            "while True:\n"
            "    subprocess.run([sys.executable, sys.argv[1]])\n"
            "    time.sleep(0.1)\n",
            child,
            name="supervisor",
        )
        return child.name, name

    def clean_up(self):
        for process in self.started:
            try:
                family = [process, *process.children(recursive=True)]
            except psutil.NoSuchProcess:
                continue
            for member in family:
                try:
                    member.kill()
                except psutil.NoSuchProcess:
                    pass


@pytest.fixture()
def lab(tmp_path):
    lab = Lab(tmp_path)
    yield lab
    lab.clean_up()


def wait_for(condition, timeout=20):
    """Wait until this is true, and return its value"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := condition():
            return result
        time.sleep(0.05)
    raise AssertionError("waited too long")


def is_gone(pid):
    try:
        return _is_gone(psutil.Process(pid))
    except psutil.NoSuchProcess:
        return True


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


LISTEN = """
import socket, sys, time
listener = socket.socket()
listener.bind(("127.0.0.1", int(sys.argv[1])))
listener.listen()
time.sleep(60)
"""
