# pyanide

[Product page](https://matthewdeanmartin.github.io/pyanide/)

Kill processes, find out what brings them back, and make them stay dead. On Windows, Linux and macOS.

<img src="https://raw.githubusercontent.com/matthewdeanmartin/pyanide/main/docs/images/window.png" width="800" alt="The Pyanide window: a list of processes with server.js on port 8080 selected, the chain of programs that started it, and server.js kept dead after coming back 3 times, each time started by supervisor.py">

For example, you might be able to exit vim by killing the process, but you may also want to keep it dead by periodically checking to see if it has come back to life and re-killing it.

More importantly, [it is a library that the people want](https://elk.zone/mastodon.social/@mergesort@macaw.social/110346638073185447).

## Installation

You need Python 3.11 or newer.

```shell
pipx install pyanide
```

## Usage

Port 8080 is taken, and killing what's on it doesn't help:

```console
$ pyanide watch :8080
NAME       PID    PORT   MEMORY  PROGRAM
server.js  12044  :8080  212 MB  node
Stop everything that matches :8080, now and whenever it appears? [y/N] y
Watching. Press Ctrl+C to end.
14:02:10  server.js (12044) was running; stopped
14:02:11  server.js (12101) came back after 0.4s, started by supervisor.py (8816); stopped
^C
:8080 came back once.
supervisor.py (8816) started it once.
To stop that too: pyanide kill 8816
```

| Command | What it does |
|---|---|
| `pyanide gui` | Opens the window |
| `pyanide kill node` | Stops processes, and what they started, after showing them and asking |
| `pyanide watch node` | Stops something whenever it comes back, and tells you what started it |
| `pyanide why :8080` | Shows what started a process, and which service it belongs to |
| `pyanide list --ports` | Lists processes |
| `pyanide run --memory 2GB --time 5m -- python train.py` | Runs a command, and stops it if it takes too much |

Say what you mean by name (`node`), script (`worker.py`), wildcard (`node*`), process ID (`1234`) or port (`:8080`).

All options are in the [usage guide](https://github.com/matthewdeanmartin/pyanide/blob/main/docs/usage.md). You can also [use it from Python](https://github.com/matthewdeanmartin/pyanide/blob/main/docs/python.md):

```python
import pyanide

for info in pyanide.find(pyanide.Target.parse(":8080")):
    print(pyanide.explain(info).starter)
    pyanide.stop([info])
```

## What it won't kill

- Itself, and the terminal it runs in
- Processes that the system or your desktop session can't do without
- Other people's processes, unless you use sudo or an administrator's terminal

It shows what it is about to stop and asks first, unless you add `--yes`. Programs get a chance to close by themselves before they are forced. Even so, unsaved work can be lost.

## Documentation

- [Usage](https://github.com/matthewdeanmartin/pyanide/blob/main/docs/usage.md)
- [Python API](https://github.com/matthewdeanmartin/pyanide/blob/main/docs/python.md)
- [TODO](https://github.com/matthewdeanmartin/pyanide/blob/main/docs/TODO.md)

## Project Links

- [GitHub](https://github.com/matthewdeanmartin/pyanide)
- [PyPI](https://pypi.org/project/pyanide/)
- [Bug Tracker](https://github.com/matthewdeanmartin/pyanide/issues)
- [Change Log](https://github.com/matthewdeanmartin/pyanide/blob/main/CHANGELOG.md)

The first version was created with help from ChatGPT.

## Prior Art

**Already on your computer**

- [`pkill`](https://man7.org/linux/man-pages/man1/pkill.1.html) and [`killall`](https://man7.org/linux/man-pages/man1/killall.1.html) kill by name on Linux and macOS.
- [`fuser -k`](https://man7.org/linux/man-pages/man1/fuser.1.html) on Linux kills what uses a port. [`lsof -i`](https://man7.org/linux/man-pages/man8/lsof.8.html) finds it on Linux and macOS.
- [`taskkill`](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/taskkill) and PowerShell's [`Stop-Process`](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.management/stop-process) do it on Windows.
- [`timeout`](https://man7.org/linux/man-pages/man1/timeout.1.html) limits how long a command runs on Linux. [`systemd-run`](https://man7.org/linux/man-pages/man1/systemd-run.1.html) can also limit its memory, and the kernel enforces that.

**Killing by name or port**

- [fkill](https://github.com/sindresorhus/fkill-cli) takes a name, process ID or port, or lets you pick from a list. Needs Node.js.
- [killport](https://github.com/jkfran/killport) frees ports, including those of containers.
- [kill-port](https://github.com/tiaanduplessis/kill-port) frees ports from the command line or from JavaScript. Needs Node.js.
- [kport](https://github.com/farman20ali/kport) inspects and frees ports. It can also watch a port and kill whatever takes it.

**Finding out why it runs**

- [witr](https://github.com/pranshuparmar/witr) explains what started a process, port or container, in more depth than `pyanide why`.
- [Process Explorer](https://learn.microsoft.com/en-us/sysinternals/downloads/process-explorer) and [System Informer](https://github.com/winsiderss/systeminformer) show the process tree, and much more, in a window on Windows.

**Watching everything**

- [htop](https://github.com/htop-dev/htop), [btop](https://github.com/aristocratos/btop) and [bottom](https://github.com/ClementTsang/bottom) monitor the system in a terminal, and can kill what you select.

**Keeping things from running**

- [Process Lasso](https://bitsum.com/) can terminate chosen programs whenever they start, among many other rules. Windows only.
- [Santa](https://github.com/northpolesec/santa) blocks programs on macOS before they start.
- [earlyoom](https://github.com/rfjakob/earlyoom) kills the greediest process when Linux runs low on memory.

**From Python**

- [psutil](https://github.com/giampaolo/psutil) is what Pyanide is built on. Use it directly if you want full control.
