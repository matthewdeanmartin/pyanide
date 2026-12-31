"""The window. It shows what the other modules find, and does the slow work in other threads."""

from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
from collections.abc import Callable
from functools import partial
from tkinter import messagebox, ttk
from typing import Any

import psutil

from pyanide.cli import matches_text, started_by
from pyanide.processes import (
    Guard,
    Outcome,
    ProcessInfo,
    ProcessTable,
    Target,
    TargetError,
    my_username,
    stop,
    with_children,
)
from pyanide.units import format_size
from pyanide.watch import Sighting, Watcher
from pyanide.why import Explanation, explain

REFRESH_EVERY = 5_000
COLUMNS = {
    "name": ("Name", 230),
    "pid": ("PID", 70),
    "ports": ("Port", 90),
    "memory": ("Memory", 90),
    "user": ("User", 150),
    "program": ("Program", 150),
}
PADDING = 10


class KeptDead:
    """One line of the list of things being kept dead"""

    def __init__(self, target: Target, watcher: Watcher) -> None:
        self.target = target
        self.watcher = watcher
        self.note = "watching"


class App(ttk.Frame):
    """The main window's contents"""

    def __init__(self, root: tk.Tk, table: ProcessTable | None = None) -> None:
        super().__init__(root, padding=PADDING)
        self.root = root
        self.table = table or ProcessTable()
        self.guard = Guard()
        self.me = my_username()
        self.infos: dict[str, ProcessInfo] = {}
        self.explanation: Explanation | None = None
        self.kept_dead: dict[str, KeptDead] = {}
        self.sort_column = "memory"
        self.sort_descending = True
        self._events: queue.Queue[Callable[[], None]] = queue.Queue()
        self._refreshing = False
        self._selected: psutil.Process | None = None

        self.search = tk.StringVar()
        self.only_mine = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Looking for processes…")
        self.why_text = tk.StringVar(value="Select a process to see what started it.")

        self._build()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.search.trace_add("write", lambda *_: self.show())
        self._poll_id = root.after(50, self._run_events)
        self._refresh_id = root.after(0, self._refresh_regularly)

    # Layout

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        bar = ttk.Frame(self)
        bar.grid(row=0, sticky="ew", pady=(0, PADDING))
        bar.columnconfigure(1, weight=1)
        ttk.Label(bar, text="Find", underline=0).grid(row=0, column=0, padx=(0, 6))
        self.search_box = ttk.Entry(bar, textvariable=self.search)
        self.search_box.grid(row=0, column=1, sticky="ew")
        ttk.Label(bar, text="name, command, PID or :port").grid(row=0, column=2, padx=8)
        ttk.Checkbutton(bar, text="Only mine", variable=self.only_mine, command=self.show).grid(
            row=0, column=3, padx=8
        )
        ttk.Button(bar, text="Refresh", command=self.refresh).grid(row=0, column=4)

        self.tree = self._scrolled_tree(self, COLUMNS, row=1, height=14)
        for column in COLUMNS:
            self.tree.heading(column, command=partial(self.sort_by, column))
        self.tree.bind("<<TreeviewSelect>>", lambda _: self._selection_changed())

        why = ttk.LabelFrame(self, text="Why it is running", padding=PADDING)
        why.grid(row=2, sticky="ew", pady=PADDING)
        why.columnconfigure(0, weight=1)
        self.why_label = ttk.Label(why, textvariable=self.why_text, justify="left")
        self.why_label.grid(sticky="ew")
        why.bind(
            "<Configure>",
            lambda event: self.why_label.configure(wraplength=event.width - 30),
        )

        buttons = ttk.Frame(self)
        buttons.grid(row=3, sticky="ew")
        self.stop_button = ttk.Button(buttons, text="Stop", command=self.stop_selected)
        self.keep_button = ttk.Button(
            buttons, text="Stop and keep dead", command=self.keep_selected_dead
        )
        self.starter_button = ttk.Button(
            buttons, text="Stop what started it", command=self.stop_starter
        )
        for button in (self.stop_button, self.keep_button, self.starter_button):
            button.pack(side="left", padx=(0, 8))
            button.state(["disabled"])

        kept = ttk.LabelFrame(self, text="Kept dead", padding=PADDING)
        kept.grid(row=4, sticky="ew", pady=PADDING)
        kept.columnconfigure(0, weight=1)
        columns = {
            "target": ("Name", 230),
            "returns": ("Came back", 90),
            "note": ("Last seen", 480),
        }
        self.kept_tree = self._scrolled_tree(kept, columns, row=0, height=3)
        self.release_button = ttk.Button(kept, text="Let it live", command=self.release_selected)
        self.release_button.grid(row=1, sticky="w", pady=(8, 0))
        self.release_button.state(["disabled"])
        self.kept_tree.bind("<<TreeviewSelect>>", lambda _: self._kept_selection_changed())

        ttk.Label(self, textvariable=self.status).grid(row=5, sticky="ew")

        self.root.bind("<F5>", lambda _: self.refresh())
        self.root.bind("<Control-f>", lambda _: self.search_box.focus_set())
        self.tree.bind("<Delete>", lambda _: self.stop_selected())
        self.search_box.bind("<Down>", lambda _: self._focus_first_row())
        self.search_box.bind("<Escape>", lambda _: self.search.set(""))
        self.search_box.focus_set()

    @staticmethod
    def _scrolled_tree(
        parent: tk.Misc, columns: dict[str, tuple[str, int]], row: int, height: int
    ) -> ttk.Treeview:
        frame = ttk.Frame(parent)
        frame.grid(row=row, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        tree = ttk.Treeview(
            frame,
            columns=list(columns),
            show="headings",
            height=height,
            selectmode="browse",
        )
        for name, (title, width) in columns.items():
            anchor: Any = "e" if name in ("pid", "memory", "returns") else "w"
            tree.heading(name, text=title, anchor=anchor)
            tree.column(name, width=width, minwidth=50, anchor=anchor)
        scrollbar = ttk.Scrollbar(frame, command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        return tree

    # Work in other threads. Tk may only be used from the main one.

    def _in_background(self, work: Callable[[], Any], then: Callable[[Any], None]) -> None:
        def run() -> None:
            try:
                result = work()
            except Exception as error:
                message = f"That didn't work: {error}"
                self._events.put(lambda: self.status.set(message))
                self._events.put(self._refresh_failed)
            else:
                self._events.put(lambda: then(result))

        threading.Thread(target=run, daemon=True).start()

    def _refresh_failed(self) -> None:
        self._refreshing = False

    def _run_events(self) -> None:
        try:
            while True:
                self._events.get_nowait()()
        except queue.Empty:
            pass
        self._poll_id = self.root.after(50, self._run_events)

    # The list

    def _refresh_regularly(self) -> None:
        self.refresh()
        self._refresh_id = self.root.after(REFRESH_EVERY, self._refresh_regularly)

    def refresh(self) -> None:
        """Look at the processes again"""
        if not self._refreshing:
            self._refreshing = True
            self._in_background(self.table.refresh, self._refreshed)

    def _refreshed(self, infos: list[ProcessInfo]) -> None:
        self._refreshing = False
        self.infos = {str(info.pid): info for info in infos}
        self.show()

    def show(self) -> None:
        """Fill the list, keeping the selection and the scroll position"""
        shown = [
            info
            for info in self.infos.values()
            if matches_text(info, self.search.get())
            and (not self.only_mine.get() or info.username == self.me)
        ]
        shown.sort(key=self._sort_key, reverse=self.sort_descending)
        position = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        for info in shown:
            values = (
                info.label,
                info.pid,
                " ".join(f":{port}" for port in info.ports),
                format_size(info.memory),
                info.username.rsplit("\\", 1)[-1],
                info.name,
            )
            self.tree.insert("", "end", iid=str(info.pid), values=values)
            if info.process == self._selected:
                self.tree.selection_set(str(info.pid))
        self.tree.yview_moveto(position)
        for column, (title, _) in COLUMNS.items():
            arrow = (" ▼" if self.sort_descending else " ▲") * (column == self.sort_column)
            self.tree.heading(column, text=title + arrow)
        count = f"{len(shown)} of {len(self.infos)} processes"
        if self.infos:
            self.status.set(count if shown else f"{count}. {self._empty_hint()}")
        if not self.tree.selection():
            self._selection_changed()

    def _empty_hint(self) -> str:
        if self.only_mine.get():
            return "Turn off “Only mine” to see those of other users and the system."
        return "Nothing matches."

    def _sort_key(self, info: ProcessInfo) -> Any:
        return {
            "name": info.label.lower(),
            "pid": info.pid,
            "ports": info.ports,
            "memory": info.memory,
            "user": info.username.lower(),
            "program": info.name.lower(),
        }[self.sort_column]

    def sort_by(self, column: str) -> None:
        """Sort by a column, or turn the order around if it already is"""
        if column == self.sort_column:
            self.sort_descending = not self.sort_descending
        else:
            self.sort_column = column
            self.sort_descending = column in ("memory", "ports")
        self.show()

    def _focus_first_row(self) -> None:
        if rows := self.tree.get_children():
            self.tree.focus_set()
            self.tree.focus(rows[0])
            self.tree.selection_set(rows[0])

    # The selected process

    @property
    def selected(self) -> ProcessInfo | None:
        """The process selected in the list"""
        selection = self.tree.selection()
        return self.infos.get(selection[0]) if selection else None

    def _selection_changed(self) -> None:
        info = self.selected
        process = info.process if info else None
        if process == self._selected and process is not None:
            return
        self._selected = process
        self.explanation = None
        reason = self.guard.reason(info) if info else ""
        for button in (self.stop_button, self.keep_button):
            button.state(["disabled" if info is None or reason else "!disabled"])
        self.starter_button.state(["disabled"])
        if info is None:
            self.why_text.set("Select a process to see what started it.")
            return
        self.why_text.set(f"Looking at {info}…")
        self._in_background(lambda: explain(info), self._explained)

    def _explained(self, explanation: Explanation) -> None:
        if explanation.info.process != self._selected:
            return
        self.explanation = explanation
        info = explanation.info
        chain = [str(a) for a in reversed(explanation.ancestors)] + [str(info)]
        lines = [" › ".join(chain)]
        if not explanation.ancestors:
            lines.append("What started it has already exited.")
        if info.cmdline:
            command = " ".join(info.cmdline)
            lines.append(f"Command: {command[:300]}{'…' if len(command) > 300 else ''}")
        if service := explanation.service:
            lines.append(
                f"It belongs to the service {service.name}, which may restart it. "
                f"To stop it for good: {service.stop_command}"
            )
        if reason := self.guard.reason(info):
            lines.append(f"It can't be stopped here, because {reason}.")
        self.why_text.set("\n".join(lines))
        starter = explanation.starter
        allowed = starter is not None and not self.guard.reason(starter)
        self.starter_button.state(["!disabled" if allowed else "disabled"])

    # Stopping

    def stop_selected(self) -> None:
        """Stop the selected process, after asking"""
        info = self.selected
        if info and not self.guard.reason(info):
            self._ask_and_stop(info, "Stop")

    def stop_starter(self) -> None:
        """Stop what started the selected process, after asking"""
        if self.explanation and self.explanation.starter:
            self._ask_and_stop(self.explanation.starter, "Stop what started it")

    def _ask_and_stop(self, info: ProcessInfo, title: str) -> None:
        everything = [i for i in with_children([info], self.guard) if not self.guard.reason(i)]
        if self._ask(title, f"Stop {info}?", everything):
            self._stop(everything)

    def _ask(self, title: str, question: str, infos: list[ProcessInfo]) -> bool:
        names = [str(info) for info in infos[1:9]]
        if len(infos) > 9:
            names.append(f"and {len(infos) - 9} more")
        if names:
            question += "\n\nThis also stops what it started:\n" + "\n".join(names)
        question += "\n\nUnsaved work in it can be lost."
        return messagebox.askokcancel(title, question, parent=self.root, default="cancel")

    def _stop(self, infos: list[ProcessInfo]) -> None:
        self.status.set(f"Stopping {infos[0]}…")
        self._in_background(lambda: stop(infos, guard=self.guard), self._stopped)

    def _stopped(self, outcomes: list[Outcome]) -> None:
        # refresh sets the status, so say this after it.
        failed = [o for o in outcomes if not o.dead]
        if failed:
            details = "\n".join(f"{o.info}: {o.result}. {o.detail}" for o in failed[:8])
            messagebox.showwarning("Not everything stopped", details, parent=self.root)
        for outcome in outcomes:
            if outcome.dead:
                self.infos.pop(str(outcome.info.pid), None)
        self.show()
        count = sum(o.dead for o in outcomes)
        self.status.set(f"Stopped {count} process{'' if count == 1 else 'es'}.")

    # Keeping things dead

    def keep_selected_dead(self) -> None:
        """Stop every process called this, now and whenever one appears, after asking"""
        info = self.selected
        if info is None or self.guard.reason(info):
            return
        # The name is taken literally, so escape wildcards.
        name = "".join(f"[{c}]" if c in "*?[" else c for c in info.label)
        question = (
            f"Stop every process called {info.label}, now and whenever one appears?\n\n"
            "This lasts until you choose “Let it live” or close this window. "
            "Unsaved work in them can be lost."
        )
        if messagebox.askokcancel(
            "Stop and keep dead", question, parent=self.root, default="cancel"
        ):
            self.keep_dead(name)

    def keep_dead(self, name: str) -> None:
        """Start keeping something dead"""
        if name in self.kept_dead:
            return
        try:
            target = Target.parse(name)
            watcher = Watcher(
                target,
                on_sighting=lambda s: self._events.put(lambda: self._seen(name, s)),
                on_problem=lambda p: self._events.put(lambda: self._note(name, p)),
            )
        except TargetError as error:
            messagebox.showerror("Stop and keep dead", str(error), parent=self.root)
            return
        self.kept_dead[name] = KeptDead(target, watcher)
        self.kept_tree.insert("", "end", iid=name, values=(name, 0, "watching"))
        threading.Thread(target=watcher.run, daemon=True).start()

    def _seen(self, name: str, sighting: Sighting) -> None:
        text = str(sighting.explanation.info)
        if sighting.back_after is not None:
            text += f" {started_by(sighting.explanation)}"
        problems = [o for o in sighting.outcomes if not o.dead]
        text += f": {problems[0].result}" if problems else ": stopped"
        self._note(name, text)
        self.refresh()

    def _note(self, name: str, text: str) -> None:
        # Its last message can arrive after it was released.
        if kept := self.kept_dead.get(name):
            kept.note = text
            self.kept_tree.item(name, values=(name, kept.watcher.returns, text))

    def _kept_selection_changed(self) -> None:
        chosen = bool(self.kept_tree.selection())
        self.release_button.state(["!disabled" if chosen else "disabled"])

    def release_selected(self) -> None:
        """Stop keeping the selected ones dead"""
        for name in self.kept_tree.selection():
            self.kept_dead.pop(name).watcher.cancel()
            self.kept_tree.delete(name)

    def close(self) -> None:
        """Close the window, after asking if that lets something live"""
        if self.kept_dead:
            names = ", ".join(self.kept_dead)
            if not messagebox.askokcancel(
                "Close Pyanide",
                f"Closing this window stops keeping these dead: {names}.",
                parent=self.root,
            ):
                return
        for kept in self.kept_dead.values():
            kept.watcher.cancel()
        self.root.after_cancel(self._poll_id)
        self.root.after_cancel(self._refresh_id)
        self.root.destroy()


def create_window(table: ProcessTable | None = None) -> App:
    """Make the window, without running it"""
    if sys.platform == "win32":
        import ctypes

        try:
            # Otherwise Windows scales the window up, and text is blurry.
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    root = tk.Tk()
    root.title("Pyanide")
    scale = root.winfo_fpixels("1i") / 96 if sys.platform == "win32" else 1.0
    style = ttk.Style(root)
    if style.theme_use() == "default":
        # What Linux gets. clam looks less dated.
        style.theme_use("clam")
    style.configure("Treeview", rowheight=int(22 * scale))
    root.geometry(f"{int(960 * scale)}x{int(700 * scale)}")
    root.minsize(int(700 * scale), int(520 * scale))
    app = App(root, table)
    app.pack(fill="both", expand=True)
    return app


def main() -> int:
    """Open the window, and wait until it is closed"""
    try:
        app = create_window()
    except tk.TclError as error:
        print(f"pyanide: can't open a window: {error}", file=sys.stderr)
        return 1
    app.root.mainloop()
    return 0
