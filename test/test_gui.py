"""Uses real windows, and real processes that the test started."""

import time
from types import SimpleNamespace

import pytest
from conftest import LISTEN, free_port, is_gone, wait_for

from pyanide.processes import DENIED, Outcome, Target, find

tk = pytest.importorskip("tkinter", exc_type=ImportError)
from pyanide import gui  # noqa: E402


class LabTable:
    """Lists only the processes of the test"""

    def __init__(self, *names):
        self.names = names

    def refresh(self):
        return [info for name in self.names for info in find(Target.parse(name))]


@pytest.fixture()
def answers(monkeypatch):
    """Answers questions, and collects them"""

    answers = SimpleNamespace(ok=True, asked=[], warned=[])

    def ask(title, message, **options):
        answers.asked.append(message)
        return answers.ok

    def warn(title, message, **options):
        answers.warned.append(message)

    monkeypatch.setattr(gui.messagebox, "askokcancel", ask)
    monkeypatch.setattr(gui.messagebox, "showwarning", warn)
    monkeypatch.setattr(gui.messagebox, "showerror", warn)
    return answers


@pytest.fixture()
def open_app(answers):
    apps = []

    def open_app(*names):
        try:
            app = gui.create_window(LabTable(*names))
        except tk.TclError as error:
            pytest.skip(f"no display: {error}")
        apps.append(app)
        return app

    yield open_app
    answers.ok = True
    for app in apps:
        try:
            app.close()
        except tk.TclError:
            pass  # closed by the test


def pump(app, condition, timeout=20):
    """Run the window until this is true"""
    deadline = time.monotonic() + timeout
    while not (result := condition()):
        assert time.monotonic() < deadline, "waited too long"
        app.root.update()
        time.sleep(0.01)
    return result


def enabled(button):
    return not button.instate(["disabled"])


def select(app, name):
    """Select a process by name, and wait for its explanation"""

    def row():
        rows = [i for i in app.tree.get_children() if app.infos[i].label == name]
        return rows and rows[-1]

    chosen = pump(app, row)
    app.tree.selection_set(chosen)
    pump(app, lambda: app.explanation and str(app.explanation.info.pid) == chosen)
    return app.infos[chosen]


def test_shows_why_and_stops(lab, open_app, answers):
    child, supervisor = lab.supervisor()
    wait_for(lambda: find(Target.parse(child)))
    app = open_app(child, supervisor)
    assert not enabled(app.stop_button)
    info = select(app, child)
    assert supervisor in app.why_text.get()
    assert enabled(app.starter_button)

    answers.ok = False
    app.stop_button.invoke()
    assert str(info) in answers.asked[-1]
    app.root.update()
    assert not is_gone(info.pid)

    answers.ok = True
    app.starter_button.invoke()
    assert supervisor in answers.asked[-1]
    pump(app, lambda: app.status.get().startswith("Stopped"))
    assert is_gone(info.pid)
    assert find(Target.parse(supervisor)) == []


def test_keep_dead_and_let_live(lab, open_app, answers):
    child, supervisor = lab.supervisor()
    wait_for(lambda: find(Target.parse(child)))
    app = open_app(child)
    select(app, child)
    app.keep_button.invoke()
    assert child in answers.asked[-1]
    kept = app.kept_dead[child]
    pump(app, lambda: kept.watcher.returns >= 1 and "started by" in kept.note)
    assert supervisor in kept.note
    assert app.kept_tree.item(child, "values")[1] >= "1"

    app.kept_tree.selection_set(child)
    pump(app, lambda: enabled(app.release_button))
    app.release_button.invoke()
    assert app.kept_dead == {}
    time.sleep(1.5)
    survivor = wait_for(lambda: find(Target.parse(child)))[0]
    time.sleep(1.5)
    assert not is_gone(survivor.pid)


def test_search_sort_and_only_mine(lab, open_app):
    port = free_port()
    sleeper, _ = lab.sleeper()
    listener, _ = lab.start(LISTEN, port)
    wait_for(lambda: find(Target.parse(f":{port}")))
    wait_for(lambda: find(Target.parse(sleeper)))
    app = open_app(sleeper, listener, f":{port}")

    def labels():
        return {app.infos[row].label for row in app.tree.get_children()}

    pump(app, lambda: labels() == {sleeper, listener})
    app.search.set(sleeper[:20].upper())
    assert labels() == {sleeper}
    app.search.set(f":{port}")
    assert labels() == {listener}
    app.search.set("nothing like this")
    assert labels() == set()
    app.me = "someone else"
    app.search.set("")
    assert labels() == set()
    assert "Only mine" in app.status.get()
    app.only_mine.set(False)

    app.sort_by("name")
    up = [app.infos[row].label for row in app.tree.get_children()]
    app.sort_by("name")
    down = [app.infos[row].label for row in app.tree.get_children()]
    assert up == sorted(up) and down == sorted(up, reverse=True)
    assert app.tree.heading("name", "text") == "Name ▼"
    for column in gui.COLUMNS:
        app.sort_by(column)


def test_selection_survives_refresh(lab, open_app):
    name, _ = lab.sleeper()
    wait_for(lambda: find(Target.parse(name)))
    app = open_app(name)
    info = select(app, name)
    app.refresh()
    pump(app, lambda: not app._refreshing)
    assert app.selected == info
    assert app.explanation is not None


def test_protected_process_cannot_be_stopped(open_app, answers):
    import os

    app = open_app(str(os.getpid()))
    app.only_mine.set(False)
    pump(app, app.tree.get_children)
    app.tree.selection_set(str(os.getpid()))
    pump(app, lambda: app.explanation)
    assert "Pyanide itself" in app.why_text.get()
    assert not enabled(app.stop_button)
    app.stop_selected()
    app.keep_selected_dead()
    assert answers.asked == []


def test_says_what_did_not_stop(lab, open_app, answers):
    name, _ = lab.sleeper()
    wait_for(lambda: find(Target.parse(name)))
    app = open_app(name)
    info = select(app, name)
    app._stopped([Outcome(info, DENIED, "try again as somebody else")])
    assert "somebody else" in answers.warned[0]


def test_problem_in_the_background(open_app):
    app = open_app()
    pump(app, lambda: not app._refreshing)

    def fail():
        raise OSError("no luck")

    app._in_background(fail, lambda result: None)
    pump(app, lambda: "no luck" in app.status.get())


def test_close_asks_when_something_is_kept_dead(open_app, answers):
    app = open_app()
    app.keep_dead("no-such-program-anywhere")
    watcher = app.kept_dead["no-such-program-anywhere"].watcher
    app.keep_dead("no-such-program-anywhere")
    assert len(app.kept_dead) == 1
    app.keep_dead("123")
    assert "new ID" in answers.warned[0]
    answers.ok = False
    app.close()
    assert not watcher._done.is_set()
    answers.ok = True
    app.close()
    assert watcher._done.is_set()
    assert "no-such-program-anywhere" in answers.asked[-1]
    app.kept_dead = {}


def test_no_display(monkeypatch, capsys):
    def fail():
        raise tk.TclError("no display name")

    monkeypatch.setattr(gui, "create_window", fail)
    assert gui.main() == 1
    assert "no display name" in capsys.readouterr().err
