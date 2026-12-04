"""A window of its own (the installer's, the uninstaller's, a question before the launcher is there) moved by its header
while its progress bar goes on, as a person moves a window that is in their way: it goes where it is put, its work goes on,
and the program with it. Run by run_wine.sh: Windows' Python and Tk under Wine, the press and the moves made by Windows.

    python drag.py"""
import ctypes
import os
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
# Nothing of the person's own is read or written.
HOME = tempfile.mkdtemp()
os.environ["HOME"], os.environ["OPENDMT3_CONFIG_DIR"] = HOME, os.path.join(HOME, "config")

from opendmt3.client import art, dialogs  # noqa: E402

user = ctypes.WinDLL("user32")
root, question = dialogs.window("info", "A question", "A question?", "Its words.", [("OK", 1, "info")], default=1, cancel=0)
# The installer's: the question answered, its progress in the same window.
question.on_close = None
question.close(None)
progress = dialogs.Dialog(root, question.ui, "info", "Installing", "Installing openDMT3", None, progress=True,
                          window=lambda w, h: art.shards(w, h, seed=29))
dialogs.fit(root, question.ui, progress)
turns = []


def work():
    """What the window does meanwhile: a turn every 20 ms, counted, with the time of each."""
    turns.append(time.monotonic())
    root.after(20, work)


def seconds(n):
    root.after(int(1000 * n), root.quit)
    root.mainloop()


work()
seconds(1.5)
head = root.opendmt3_head
x, y = head.winfo_rootx() + 260, head.winfo_rooty() + 12
start = root.winfo_rootx(), root.winfo_rooty()
moving = []


def hand():
    # The left button down on the header, ten steps, then up.
    user.SetCursorPos(x, y)
    time.sleep(.2)
    moving.append(time.monotonic())
    user.mouse_event(2, 0, 0, 0, 0)
    time.sleep(.2)
    for i in range(1, 11):
        user.SetCursorPos(x + 8 * i, y + 5 * i)
        time.sleep(.05)
    user.mouse_event(4, 0, 0, 0, 0)
    moving.append(time.monotonic())


threading.Thread(target=hand).start()
seconds(2.5)
moved = root.winfo_rootx() - start[0], root.winfo_rooty() - start[1]
meanwhile = len([t for t in turns if moving[0] < t < moving[1]])
good = moved[0] > 40 and moved[1] > 25 and meanwhile > 5
print("a window of its own moved by its header: by %d, %d pixels, %d turns of its work meanwhile: %s" % (
    *moved, meanwhile, "PASS" if good else "FAIL"), flush=True)
root.destroy()
sys.exit(0 if good else 1)
