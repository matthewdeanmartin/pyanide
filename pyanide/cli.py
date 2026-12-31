"""The pyanide command"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable, Sequence
from importlib.metadata import version

from pyanide.limits import run_limited
from pyanide.main import kill_process_by_name
from pyanide.processes import (
    Guard,
    Outcome,
    ProcessInfo,
    ProcessTable,
    Target,
    TargetError,
    find,
    my_username,
    only_roots,
    stop,
    with_children,
)
from pyanide.units import format_duration, format_size, parse_duration, parse_size
from pyanide.watch import Sighting, Watcher
from pyanide.why import Explanation, explain

FAILED, USAGE_ERROR, TIMED_OUT, OUT_OF_MEMORY, INTERRUPTED = 1, 2, 124, 137, 130

TARGET_HELP = "a program or script name (may contain * and ?), a process ID, or a :port"

EXAMPLES = """\
examples:
  pyanide kill :8080                 free a port
  pyanide kill worker.py --dry-run   see what would be stopped
  pyanide watch node                 keep it dead, and see what restarts it
  pyanide why :8080                  see what started it
  pyanide run --memory 2GB --time 5m -- python train.py
"""


def _argument(parse: Callable[[str], object]) -> Callable[[str], object]:
    """Let argparse show the message of a ValueError"""

    def convert(text: str) -> object:
        try:
            return parse(text)
        except ValueError as error:
            raise argparse.ArgumentTypeError(str(error)) from None

    return convert


def build_parser() -> argparse.ArgumentParser:
    """Define the command line"""
    parser = argparse.ArgumentParser(
        prog="pyanide",
        description="Kill processes, find out what brings them back, and make them stay dead.",
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"pyanide {version('pyanide')}")
    commands = parser.add_subparsers(dest="command", metavar="command", required=True)

    def add(name: str, function: Callable, summary: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=summary, description=summary)
        command.set_defaults(function=function)
        return command

    def add_stop_options(command: argparse.ArgumentParser) -> None:
        command.add_argument("-y", "--yes", action="store_true", help="don't ask first")
        command.add_argument(
            "-f",
            "--force",
            action="store_true",
            help="kill at once, without letting programs close by themselves",
        )

    duration, target = _argument(parse_duration), _argument(Target.parse)

    kill = add("kill", _kill, "Stop processes and everything they started.")
    kill.add_argument("targets", nargs="+", type=target, metavar="target", help=TARGET_HELP)
    add_stop_options(kill)
    kill.add_argument(
        "-n", "--dry-run", action="store_true", help="only show what would be stopped"
    )
    kill.add_argument(
        "--grace",
        type=duration,
        default=3.0,
        metavar="TIME",
        help="how long programs may take to close (default: 3s)",
    )
    kill.add_argument("--no-children", action="store_true", help="leave what they started running")

    watch = add("watch", _watch, "Stop something whenever it comes back, until Ctrl+C.")
    watch.add_argument("target", type=target, help=f"{TARGET_HELP}; an ID can't come back")
    add_stop_options(watch)
    watch.add_argument(
        "--every",
        type=duration,
        default=1.0,
        metavar="TIME",
        help="time between looks (default: 1s)",
    )
    watch.add_argument("--for", dest="duration", type=duration, metavar="TIME", help="when to end")
    watch.add_argument("--stop-starter", action="store_true", help="also stop what brings it back")

    why = add("why", _why, "Show what started a process, and how to stop it for good.")
    why.add_argument("target", type=target, help=TARGET_HELP)
    why.add_argument("--json", action="store_true", help="print JSON")

    listing = add("list", _list, "List processes, those using the most memory first.")
    listing.add_argument("text", nargs="?", default="", help="only those containing this")
    listing.add_argument("--mine", action="store_true", help="only your own")
    listing.add_argument("--ports", action="store_true", help="only those with a port")
    listing.add_argument("--json", action="store_true", help="print JSON")

    run = add("run", _run, "Run a command, and stop it if it takes too much.")
    run.add_argument("--memory", type=_argument(parse_size), metavar="SIZE", help="such as 500MB")
    run.add_argument("--time", type=duration, metavar="TIME", help="such as 30s or 5m")
    run.add_argument("arguments", nargs=argparse.REMAINDER, metavar="-- command ...")

    add("gui", _gui, "Open the window.")
    return parser


def main(argv: Sequence[str] | None = None, allow_old_style: bool = False) -> int:
    """Run the command line, and return its exit code"""
    arguments = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        # Process names can hold characters that the terminal's encoding lacks.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = build_parser()
    if not arguments:
        parser.print_help()
        return USAGE_ERROR
    try:
        if allow_old_style and _is_old_style(arguments):
            return _old_style(arguments)
        args = parser.parse_args(arguments)
        return args.function(args)
    except (TargetError, FileNotFoundError, PermissionError) as error:
        return _fail(str(error))
    except KeyboardInterrupt:
        return INTERRUPTED


def _fail(message: str) -> int:
    print(f"pyanide: {message}", file=sys.stderr)
    return FAILED


SERVICE_MANAGERS = {"services.exe", "systemd", "launchd", "init"}

COMMANDS = {"kill", "watch", "why", "list", "run", "gui"}


def _is_old_style(arguments: list[str]) -> bool:
    first = arguments[0]
    return first not in COMMANDS and first not in ("-h", "--help", "--version")


def _old_style(arguments: list[str]) -> int:
    """Before 1.2 the only command was `python -m pyanide NAME [-i SECONDS]`"""
    parser = argparse.ArgumentParser(prog="pyanide")
    parser.add_argument("process_name", help=f"or a command: {', '.join(sorted(COMMANDS))}")
    parser.add_argument("-i", "--interval", type=int, default=60)
    args = parser.parse_args(arguments)
    print(
        f"Checking for {args.process_name} 10 times, every {args.interval} seconds. "
        f"There is a newer way: pyanide watch {args.process_name}",
        file=sys.stderr,
    )
    kill_process_by_name(args.process_name, args.interval)
    return 0


def _find_all(targets: Sequence[Target]) -> list[ProcessInfo]:
    found: dict[ProcessInfo, None] = {}
    for target in targets:
        matches = find(target)
        if not matches:
            print(f"Nothing matches {target.text}.", file=sys.stderr)
        found.update(dict.fromkeys(matches))
    return list(found)


def _confirm(question: str) -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        print("Add --yes to do this without being asked.", file=sys.stderr)
        return False
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def _kill(args: argparse.Namespace) -> int:
    found = _find_all(args.targets)
    if not found:
        return FAILED
    guard = Guard()
    everything = found if args.no_children else with_children(found, guard)
    allowed = [info for info in everything if not guard.reason(info)]
    _print_table(allowed)
    for info in everything:
        if reason := guard.reason(info):
            print(f"Leaving {info} alone, because {reason}.")
    if not allowed:
        return FAILED
    if args.dry_run:
        print("Nothing was stopped, because of --dry-run.")
        return 0
    count = "it" if len(allowed) == 1 else f"these {len(allowed)}"
    if not args.yes and not _confirm(f"Stop {count}?"):
        return FAILED
    outcomes = stop(allowed, force=args.force, grace=args.grace, guard=guard)
    for outcome in outcomes:
        print(_outcome_text(outcome))
    complete = all(o.dead for o in outcomes) and len(allowed) == len(everything)
    return 0 if complete else FAILED


def _outcome_text(outcome: Outcome) -> str:
    detail = f", {outcome.detail}" if outcome.detail else ""
    return f"{outcome.info}: {outcome.result}{detail}"


def _watch(args: argparse.Namespace) -> int:
    def report(sighting: Sighting) -> None:
        info = sighting.explanation.info
        if sighting.back_after is None:
            text = f"{info} was running"
        else:
            text = f"{info} came back after {format_duration(sighting.back_after)}"
            text += f", {started_by(sighting.explanation)}"
        problems = [o for o in sighting.outcomes if not o.dead]
        text += "; " + ("stopped" if not problems else _outcome_text(problems[0]))
        print(f"{time.strftime('%H:%M:%S')}  {text}", flush=True)
        for outcome in sighting.starter_outcomes:
            print(f"          started it: {_outcome_text(outcome)}", flush=True)

    watcher = Watcher(
        args.target,
        every=args.every,
        force=args.force,
        stop_starter=args.stop_starter,
        on_sighting=report,
        on_problem=lambda problem: print(f"pyanide: {problem}", file=sys.stderr),
    )
    found = find(args.target)
    if found:
        _print_table(with_children(found))
    else:
        print(f"Nothing matches {args.target.text} now.")
    if not args.yes and not _confirm(
        f"Stop everything that matches {args.target.text}, now and whenever it appears?"
    ):
        return FAILED
    print("Watching. Press Ctrl+C to end.", flush=True)
    try:
        watcher.run(args.duration)
    except KeyboardInterrupt:
        print()
    print(watch_summary(watcher))
    return 0


def watch_summary(watcher: Watcher) -> str:
    """How often it came back, and what was behind that"""
    if not watcher.returns:
        return f"{watcher.target.text} did not come back."
    lines = [f"{watcher.target.text} came back {_times(watcher.returns)}."]
    for starter, count in watcher.starters.most_common(3):
        lines.append(f"{starter} started it {_times(count)}.")
        if service := explain(starter).service:
            lines.append(f"That is a service. To stop it: {service.stop_command}")
        elif starter.process.is_running():
            lines.append(f"To stop that too: pyanide kill {starter.pid}")
    return "\n".join(lines)


def _times(count: int) -> str:
    return {1: "once", 2: "twice"}.get(count, f"{count} times")


def started_by(explanation: Explanation) -> str:
    """One line on what started it"""
    starter, service = explanation.starter, explanation.service
    if service and (starter is None or starter.name.lower() in SERVICE_MANAGERS):
        return f"started by the service {service.name}"
    if starter:
        return f"started by {starter}"
    return "and what started it has already exited"


def _why(args: argparse.Namespace) -> int:
    found = only_roots(find(args.target))
    if not found:
        return _fail(f"Nothing matches {args.target.text}.")
    explanations = [explain(info) for info in found]
    if args.json:
        print(json.dumps([_explanation_json(e) for e in explanations], indent=2))
        return 0
    for number, explanation in enumerate(explanations):
        if number:
            print()
        _print_explanation(explanation)
    return 0


def _print_explanation(explanation: Explanation) -> None:
    info = explanation.info
    print(info)
    if info.cmdline:
        print(f"  command  {' '.join(info.cmdline)}")
    running = format_duration(time.time() - info.started) if info.started else "?"
    print(f"  user     {info.username or '?'}")
    print(f"  running  {running}, using {format_size(info.memory)}")
    print("  started by")
    for depth, ancestor in enumerate(explanation.ancestors):
        print(f"  {'  ' * depth}  {ancestor}")
    if not explanation.ancestors:
        print("    something that has already exited")
    if service := explanation.service:
        print(f"  It belongs to the service {service.name}, which may restart it.")
        print(f"  To stop it for good: {service.stop_command}")


def _info_json(info: ProcessInfo) -> dict[str, object]:
    return {
        "pid": info.pid,
        "name": info.name,
        "script": info.script or None,
        "command": list(info.cmdline),
        "user": info.username or None,
        "started": info.started or None,
        "memory": info.memory,
        "ports": list(info.ports),
    }


def _explanation_json(explanation: Explanation) -> dict[str, object]:
    service = explanation.service
    return {
        **_info_json(explanation.info),
        "ancestors": [_info_json(ancestor) for ancestor in explanation.ancestors],
        "service": service and {"name": service.name, "stop": service.stop_command},
    }


def matches_text(info: ProcessInfo, text: str) -> bool:
    """Does any part of a process contain this text? A :port must match exactly."""
    text = text.strip().lower()
    if text.startswith(":") and text[1:].isdecimal():
        return int(text[1:]) in info.ports
    return text in f"{info.label} {info.name} {info.pid} {' '.join(info.cmdline)}".lower()


def _list(args: argparse.Namespace) -> int:
    infos = [i for i in ProcessTable().refresh() if matches_text(i, args.text)]
    if args.mine:
        me = my_username()
        infos = [info for info in infos if info.username == me]
    if args.ports:
        infos = [info for info in infos if info.ports]
    infos.sort(key=lambda info: -info.memory)
    if args.json:
        print(json.dumps([_info_json(info) for info in infos], indent=2))
    else:
        _print_table(infos)
    return 0 if infos else FAILED


def _print_table(infos: Sequence[ProcessInfo]) -> None:
    if not infos:
        return
    rows = [("NAME", "PID", "PORT", "MEMORY", "PROGRAM")]
    for info in infos:
        ports = " ".join(f":{port}" for port in info.ports) or "-"
        memory = format_size(info.memory)
        rows.append((info.label, str(info.pid), ports, memory, info.name))
    widths = [min(40, max(len(row[i]) for row in rows)) for i in range(4)]
    for row in rows:
        cells = [cell.ljust(width) for cell, width in zip(row, widths, strict=False)]
        print("  ".join([*cells, row[4]]).rstrip())


def _run(args: argparse.Namespace) -> int:
    command = args.arguments
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        print("pyanide: say what to run, after --", file=sys.stderr)
        return USAGE_ERROR
    result = run_limited(command, memory=args.memory, seconds=args.time)
    used = f"{format_size(result.peak_memory)} at most, in {format_duration(result.seconds)}"
    if result.stopped_by == "memory":
        limit = format_size(args.memory)
        print(f"pyanide: stopped, over the limit of {limit} ({used})", file=sys.stderr)
        return OUT_OF_MEMORY
    if result.stopped_by == "time":
        limit = format_duration(args.time)
        print(f"pyanide: stopped after {limit} ({used})", file=sys.stderr)
        return TIMED_OUT
    # A negative code is the signal that ended it. Shells report that as 128 and up.
    return 128 - result.exit_code if result.exit_code < 0 else result.exit_code


def _gui(args: argparse.Namespace) -> int:
    try:
        from pyanide.gui import main as gui_main
    except ImportError as error:
        if "tkinter" not in str(error).lower() and "_tkinter" not in str(error):
            raise
        return _fail(
            "The window needs Tk, which this Python doesn't have. On Debian and Ubuntu, "
            "install python3-tk. With Homebrew, install python-tk."
        )
    return gui_main()
