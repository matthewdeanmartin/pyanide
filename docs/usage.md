# Usage

## Targets

`kill`, `watch` and `why` take a target:

| Target | Matches |
|---|---|
| `node` | Programs called `node` or `node.exe`, in upper or lower case |
| `worker.py` | Python, Node.js, Java, Ruby, Perl or PHP running that script |
| `http.server` | Python running that module |
| `node*` | Names that start with `node`. In a shell, put quotes around it. |
| `1234` | The process with that ID |
| `:8080` | Whatever listens on that TCP port |

## pyanide kill

Shows what it found, asks, and stops it, along with everything it started.

```shell
pyanide kill worker.py :8080
```

| Option | Effect |
|---|---|
| `-n`, `--dry-run` | Only show what would be stopped |
| `-y`, `--yes` | Don't ask. Needed in scripts. |
| `-f`, `--force` | Kill at once |
| `--grace 10s` | Wait longer than 3 seconds for programs to close by themselves |
| `--no-children` | Leave what they started running |

Unless you use `--force`, programs are asked to close first. On Linux and macOS that is the TERM signal. On Windows it is the same as clicking X, so programs without a window are killed at once.

The exit code is 0 if everything was stopped, and 1 if nothing matched, you said no, or something is still running.

## pyanide watch

Stops something whenever it appears, until you press Ctrl+C. It then tells you how often it came back and what started it.

| Option | Effect |
|---|---|
| `--every 5s` | Look less often than every second |
| `--for 10m` | End after a while |
| `--stop-starter` | When it comes back, also stop what started it |
| `-y`, `-f` | As for `kill` |

`--stop-starter` leaves shells, terminals and the desktop alone, because your other work runs in them.

It matches everything with that name. `pyanide watch python` stops every Python program you start.

## pyanide why

Shows what started a process, what started that, and so on.

If it belongs to a service, it also shows the command that stops it for good. It knows Windows services, systemd units and launchd jobs. Add `--json` for use in scripts.

## pyanide list

Lists processes, those using the most memory first.

```shell
pyanide list server --mine --ports
```

This shows your own processes with "server" anywhere in their name or command, that listen on a port. Add `--json` for use in scripts.

## pyanide run

Runs a command, and stops it and everything it started if it goes over a limit.

```shell
pyanide run --memory 2GB --time 5m -- python train.py
```

| Exit code | Meaning |
|---|---|
| 124 | It took too long |
| 137 | It used too much memory |
| Others | That of the command |

Memory is checked 20 times a second, so a greedy command can briefly go over the limit. The memory of all its processes is added up, and memory that they share counts for each.

## pyanide gui

Opens the window. You can also start `pyanide-gui`, which doesn't need a terminal.

- **Find** filters by any part of the name or command, by process ID or by `:port`.
- **Stop** does what `pyanide kill` does.
- **Stop and keep dead** does what `pyanide watch` does, until you choose **Let it live** or close the window.
- **Stop what started it** goes for the cause.

Keys: `Ctrl+F` to find, `Down` to go to the list, `Delete` to stop, `F5` to refresh.

The window needs Tk. Python for Windows and from python.org includes it. On Debian and Ubuntu, install `python3-tk`. With Homebrew, install `python-tk`.

## What each system allows

| | Windows | Linux | macOS |
|---|---|---|---|
| Stop your own processes | Yes | Yes | Yes |
| Stop those of others | As administrator | With sudo | With sudo |
| See who uses a port | Yes | Your own, or with sudo | Your own, or with sudo |

## Protected processes

Pyanide never stops itself, the programs it runs in, or processes like `csrss.exe`, `systemd` and `WindowServer`, because that would crash the system or end your session. There is no option to change that. What a protected process started is only stopped if it matches too.

## Coming from version 1.1

`python -m pyanide vim -i 60` still works: it checks for exactly `vim` 10 times, without asking. `pyanide watch vim` does more.
