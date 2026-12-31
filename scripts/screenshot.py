"""
Take the screenshot in the README and on the website. Run with `make screenshot`.

The window is real, but the processes in it are made up, so that nobody's own ones are on show.
Needs Windows or macOS, or X11 on Linux.
"""

import shutil
import sys
import time
from pathlib import Path

from PIL import ImageGrab

import pyanide.gui as gui
from pyanide.processes import STOPPED, Outcome, ProcessInfo
from pyanide.watch import Sighting
from pyanide.why import Explanation

ROOT = Path(__file__).parent.parent
TARGET = ROOT / "docs/images/window.png"
# GitHub Pages publishes only the homepage folder.
COPY = ROOT / "homepage/window.png"
MB = 1024 * 1024


class Actor:
    """Stands in for a psutil.Process"""

    def ppid(self) -> int:
        """What Pyanide asks on Linux"""
        return 1


def role(pid: int, name: str, script: str, memory: int, command: str = "", *ports: int):
    """Make up a process"""
    return ProcessInfo(
        Actor(), pid, name, script, tuple(command.split()), "ann", 1.0, memory * MB, ports
    )


SUPERVISOR = role(8816, "python.exe", "supervisor.py", 21, "python supervisor.py --respawn")
SERVER = role(12044, "node.exe", "server.js", 212, "node server.js --port 8080", 8080)
CAST = [
    role(9120, "chrome.exe", "", 684),
    role(7312, "Code.exe", "", 421),
    SERVER,
    role(10388, "postgres.exe", "", 96, "postgres -D data", 5432),
    role(11560, "node.exe", "vite.js", 143, "node vite.js", 5173),
    role(6204, "python.exe", "worker.py", 58, "python worker.py"),
    role(5532, "explorer.exe", "", 178),
    role(7740, "WindowsTerminal.exe", "", 64),
    SUPERVISOR,
]


class Stage:
    """Stands in for the ProcessTable"""

    def refresh(self) -> list[ProcessInfo]:
        """The made-up processes"""
        return CAST


def main() -> None:
    """Set the scene and photograph it"""
    explanation = Explanation(SERVER, (SUPERVISOR, CAST[7], CAST[6]))
    gui.explain = lambda info: explanation
    gui.Watcher.run = lambda self: None  # type: ignore[method-assign]
    app = gui.create_window(Stage())  # type: ignore[arg-type]
    app.me = "ann"
    app.root.attributes("-topmost", True)

    def run_for(seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.root.update()
            time.sleep(0.01)

    run_for(0.5)
    app.keep_dead("server.js")
    kept = app.kept_dead["server.js"]
    kept.watcher.returns = 3
    app._seen("server.js", Sighting(explanation, [Outcome(SERVER, STOPPED)], 0.4))
    app.tree.selection_set(str(SERVER.pid))
    run_for(1.0)
    left, top = app.root.winfo_rootx(), app.root.winfo_rooty()
    box = (left, top, left + app.root.winfo_width(), top + app.root.winfo_height())
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        # Also works when the window is covered
        image = ImageGrab.grab(window=app.root.winfo_id())
    else:
        image = ImageGrab.grab(box)
    image.save(TARGET, optimize=True)
    shutil.copyfile(TARGET, COPY)
    app.kept_dead.clear()
    app.close()
    print(TARGET, COPY, sep="\n")


if __name__ == "__main__":
    main()
