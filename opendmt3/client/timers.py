"""The window's timers, all on its root, so that none outlives its widget as a command with nothing behind it."""


def later(widget, func, ms=None):
    """Run func() after `ms` milliseconds (at the window's next idle moment without), while `widget` is still there:
    scheduled on the window's root, never on `widget` itself. Returns the timer's id, which only cancel() stops (the
    root keeps the timer's command, and must be the one to let it go).

    A widget's own after() and after_idle() end with the widget: tkinter deletes their callback's Tcl command when the
    widget is destroyed, while Tcl's timer still names it. A page made again at once (the guide's step after Connect)
    made commands of its own, and Python, reusing the freed object's id that such a name is made of, could give one of
    them that very name: the old timer then called the new command with nothing, a link's handler that takes an event
    ("missing 1 required positional argument: 'e'"), and the launcher said "That did not work" (remote_play under
    Wine, 2026-11-19). On the root, the callback outlives the widget and finds it gone."""
    root = widget._root()

    def run():
        # The widget may be gone by now (its page made again): then nothing to do.
        if widget.winfo_exists():
            func()

    return root.after_idle(run) if ms is None else root.after(ms, run)


def cancel(widget, job):
    """Stop a timer later() set for `widget`: on the root that keeps its command. A widget's own after_cancel deletes
    the command but leaves its name in the root's list, and the root's end then failed on a command already gone
    ("can't delete Tcl command": the window could not close)."""
    widget._root().after_cancel(job)
