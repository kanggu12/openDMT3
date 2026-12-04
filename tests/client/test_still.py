"""A window kept as it looks while what is in it is made again (opendmt3/client/still.py), on a window of these tests'
own with no screen: when the old picture goes over it, what is done under it, and when it goes."""
import importlib
import unittest
from unittest import mock

try:
    importlib.import_module("tkinter")
except ImportError as e:
    raise unittest.SkipTest("needs Tk, the launcher's window toolkit (%s)" % e)

from opendmt3.client import still  # noqa: E402


class Top:
    """A window that keeps its timers and its idle functions, and runs them when told, as Tk does: the idle ones after the
    timers that are due, and all of them at once, with those they add, at an update_idletasks()."""

    def __init__(self, viewable=True):
        self.viewable, self.timers, self.now, self.bound, self.idle, self.there = viewable, [], 0, {}, [], True

    def winfo_toplevel(self):
        return self

    def _root(self):
        return self

    def winfo_viewable(self):
        return self.viewable

    def winfo_exists(self):
        return self.there

    def update_idletasks(self):
        self.did.append("drawn")
        while self.idle:
            self.idle.pop(0)()

    def bind(self, event, func, add=None):
        self.bound[event] = func

    def tell(self, event):
        """What Windows tells the window, to what is bound to it."""
        self.bound[event](mock.Mock(widget=self))

    def after(self, ms, func=None):
        self.timers.append((self.now + int(ms), len(self.timers), func))
        return "after#%d" % (len(self.timers) - 1)

    def after_idle(self, func):
        self.idle.append(func)
        return "idle"

    def after_cancel(self, timer):
        number = int(timer.split("#")[1])
        self.timers = [(t, n, None if n == number else f) for t, n, f in self.timers]

    def run(self, until=10000, most=10000):
        """The timers in their order, up to that time."""
        while most:
            due = sorted((t, n) for t, n, f in self.timers if f is not None and t <= until)
            if self.idle and not (due and due[0][0] <= self.now):
                # Nothing due now: the window is idle.
                self.idle.pop(0)()
                most -= 1
                continue
            if not due:
                break
            t, number = due[0]
            func = [f for _, n, f in self.timers if n == number][0]
            self.timers = [(a, n, None if n == number else f) for a, n, f in self.timers]
            self.now = max(self.now, t)
            func()
            most -= 1
        self.now = until


class Picture:
    """The old picture, in a list of what is done with it."""

    fades = True
    made = 0

    def __init__(self, top):
        Picture.made += 1
        self.number, self.top = Picture.made, top
        top.did.append("picture %d over" % self.number)

    def follow(self):
        pass

    def show(self, share):
        self.top.did.append("picture %d at %.2f" % (self.number, share))

    def drop(self):
        self.top.did.append("picture %d away" % self.number)


class Held(Picture):
    fades = False


class StillTest(unittest.TestCase):
    def setUp(self):
        Picture.made = 0
        self.top = Top()
        self.top.did = self.did = []
        for what, value in ((("sys", "platform"), "win32"), (("Veil",), Picture), (("Hold",), Held)):
            patch = mock.patch.object(still, what[0], mock.Mock(platform=value)) if what[0] == "sys" else \
                mock.patch.object(still, what[0], value)
            patch.start()
            self.addCleanup(patch.stop)
        motion = mock.patch.object(still, "animations", lambda: True)
        motion.start()
        self.addCleanup(motion.stop)
        self.still = still.Still(self.top)

    def order(self, *things):
        """The places of these in what was done: in that order."""
        at = [self.did.index(thing) for thing in things]
        self.assertEqual(at, sorted(at), self.did)

    def test_a_change_is_made_under_the_old_picture_which_fades_once_it_is_drawn(self):
        self.still.change(lambda: self.did.append("made"), lambda: self.did.append("settled"))
        self.top.run()
        self.order("drawn", "picture 1 over", "made", "settled", "picture 1 at 0.77", "picture 1 away")
        shares = [float(d.rsplit(" ", 1)[1]) for d in self.did if " at " in d]
        self.assertEqual(shares, sorted(shares, reverse=True))
        self.assertIsNone(self.still.veil)

    def test_with_animations_off_the_new_one_is_there_at_once(self):
        with mock.patch.object(still, "animations", lambda: False):
            self.still.change(lambda: self.did.append("made"))
            self.top.run()
        self.assertFalse([d for d in self.did if " at " in d])
        self.order("picture 1 over", "made", "picture 1 away")

    def test_a_change_inside_another_shows_with_it(self):
        self.still.change(lambda: self.still.change(lambda: self.did.append("made inside")))
        self.top.run()
        self.assertEqual(Picture.made, 1)
        self.order("picture 1 over", "made inside", "picture 1 away")

    def test_a_change_before_the_last_one_is_drawn_stays_under_the_same_picture(self):
        """What lies under the picture may not be drawn yet: a picture of that would show half a page."""
        self.still.change(lambda: self.did.append("first"))
        # Settled, its drawing under way.
        while self.still.held:
            self.top.run(self.top.now, most=1)
        self.still.change(lambda: self.did.append("second"))
        self.assertEqual(Picture.made, 1)
        self.top.run()
        self.assertEqual([d for d in self.did if "away" in d], ["picture 1 away"])
        self.order("picture 1 over", "first", "second", "picture 1 at 0.77", "picture 1 away")

    def test_changes_one_after_another_are_seen_all_the_same(self):
        """Changed again and again before it is drawn: after the longest time, what is there by then."""
        now = [100.0]
        with mock.patch.object(still, "monotonic", lambda: now[0]):
            for _ in range(30):
                self.still.change(lambda: self.did.append("made"))
                while self.still.held:
                    self.top.run(self.top.now, most=1)
                now[0] += 0.1
        self.assertEqual(Picture.made, 2)

    def test_a_change_while_the_old_picture_fades_takes_a_new_one(self):
        self.still.change(lambda: self.did.append("first"))
        while not self.still.fading:
            self.top.run(self.top.now, most=1)
        self.still.change(lambda: self.did.append("second"))
        self.top.run()
        self.order("first", "picture 1 away", "picture 2 over", "second", "picture 2 away")

    def test_a_layout_that_never_settles_shows_all_the_same(self):
        heights = iter(range(100000))
        self.still.heights.append((self.top, lambda: next(heights)))
        self.still.change(lambda: self.did.append("made"))
        self.top.run()
        self.assertFalse(self.still.held)
        self.assertIn("picture 1 away", self.did)

    def test_where_no_picture_can_be_laid_over_it_the_window_is_held(self):
        with mock.patch.object(still, "Veil", side_effect=OSError("none here")), \
                mock.patch.object(still.Still, "told", True):
            self.still.change(lambda: self.did.append("made"))
            self.assertIsInstance(self.still.veil, Held)
            self.top.run()
        self.order("picture 1 over", "made", "picture 1 away")
        self.assertFalse([d for d in self.did if " at " in d])

    def test_a_page_waits_for_what_is_read_for_it(self):
        came = []
        self.still.change(lambda: came.append(self.still.wait()))
        self.top.run(200)
        self.assertTrue(self.still.held)
        self.still.change(lambda: self.did.append("what was read"))
        came[0]()
        self.top.run()
        self.assertEqual(Picture.made, 1)
        self.order("picture 1 over", "what was read", "picture 1 at 0.77", "picture 1 away")

    def test_a_page_whose_reading_takes_long_shows_without_it(self):
        came = []
        self.still.change(lambda: came.append(self.still.wait()))
        self.top.run(still.WAIT - 1)
        self.assertTrue(self.still.held)
        self.top.run(still.WAIT + 500)
        self.assertFalse(self.still.held)
        self.assertIn("picture 1 away", self.did)
        # It comes after all: a change of its own.
        self.still.change(lambda: self.did.append("what was read"))
        came[0]()
        self.top.run()
        self.assertEqual(Picture.made, 2)
        self.assertFalse(self.still.held)

    def test_nothing_is_waited_for_outside_a_change(self):
        self.still.wait()()
        self.assertFalse(self.still.waits)

    def test_a_window_not_on_the_screen_is_changed_as_it_is(self):
        self.top.viewable = False
        self.still.change(lambda: self.did.append("made"), lambda: self.did.append("settled"))
        self.assertEqual(self.did, ["made", "settled"])

    def test_a_change_that_fails_leaves_the_window_free(self):
        def fail():
            raise ValueError("no such page")
        with self.assertRaises(ValueError):
            self.still.change(fail)
        self.top.run()
        self.assertFalse(self.still.held)
        self.assertIsNone(self.still.veil)

    def test_an_end_that_fails_does_not_leave_the_old_picture(self):
        """The window made again twice in a row: the first one's page is gone by the time it would be settled."""
        def gone():
            raise ValueError("no such widget")
        self.still.change(lambda: self.did.append("made"), gone)
        self.still.then(lambda: self.did.append("the next one"))
        with self.assertLogs("opendmt3.launcher", "ERROR"):
            self.top.run()
        self.assertFalse(self.still.held)
        self.assertIsNone(self.still.veil)
        self.order("made", "the next one", "picture 1 away")

    def test_the_picture_goes_only_after_turns_of_the_window(self):
        """Idle functions run all at once when something is laid out; the new widgets are drawn by the window's turns."""
        self.still.change(lambda: self.did.append("made"))
        while self.still.held:
            self.top.run(self.top.now, most=1)
        for _ in range(5):
            self.top.update_idletasks()
        self.assertFalse([d for d in self.did if " at " in d or "away" in d], self.did)
        self.top.run()
        self.order("made", "picture 1 at 0.77", "picture 1 away")

    def test_an_error_said_during_a_change_is_not_under_the_picture(self):
        def make():
            self.still.give_up()
            self.did.append("said")
        self.still.change(make, lambda: self.did.append("settled"))
        self.order("picture 1 over", "picture 1 away", "said", "settled")
        self.assertFalse(self.still.held)
        self.top.run()
        self.assertEqual(Picture.made, 1)

    def test_on_wine_a_new_window_is_left_as_it_is(self):
        """A window once see-through keeps that style, and Wine then draws its frame in the window manager's place."""
        window = mock.Mock()
        with mock.patch.object(still.sys, "platform", "win32"), mock.patch.object(still, "on_wine", lambda: True):
            curtain = still.Curtain(window)
            curtain.lift()
        self.assertEqual(window.mock_calls, [])

    def test_an_error_before_the_window_is_seen_lifts_its_curtain(self):
        """The launcher's first picture: a dialog inside a window nobody sees would never be answered."""
        curtain = still.Curtain.__new__(still.Curtain)
        curtain.top, curtain.down, curtain._cloak = self.top, True, lambda on: self.did.append("cloaked" if on else "seen")
        with mock.patch.object(still, "still_of", lambda top: self.still):
            self.still.curtain, self.still.unseen, self.still.drawn = curtain, True, False
            self.still.change(lambda: self.did.append("made"))
            self.still.then(curtain.lift)
            self.assertNotIn("seen", self.did)
            self.still.give_up()
            self.assertEqual(self.did.count("seen"), 1)
            self.top.run()
        self.assertEqual(self.did.count("seen"), 1)
        self.assertFalse(self.still.unseen)

    def test_what_is_made_takes_the_window_for_long(self):
        """A dialog inside what is made: the window shows all the same."""
        def make():
            self.top.run(still.LONGEST + 500)
            self.did.append("answered")
        self.still.change(make)
        self.order("picture 1 over", "picture 1 away", "answered")
        self.assertFalse(self.still.held)

    def test_a_window_back_on_the_screen_is_drawn_before_a_picture_is_taken(self):
        self.top.tell("<Unmap>")
        self.top.viewable = False
        self.top.viewable = True
        self.top.tell("<Map>")
        self.still.change(lambda: self.did.append("made"))
        self.assertEqual(Picture.made, 0)
        self.top.run()
        self.still.change(lambda: self.did.append("made again"))
        self.assertEqual(Picture.made, 1)

    def test_a_page_left_while_it_is_read_does_not_hold_the_next(self):
        page = Top()
        self.still.change(lambda: self.still.wait(page))
        self.top.run(still.WAIT // 4)
        self.assertTrue(self.still.held)

        def next_page():
            page.there = False
            self.did.append("next page")
        self.still.change(next_page)
        self.top.run(still.WAIT // 2)
        self.assertFalse(self.still.held)
        self.order("picture 1 over", "next page", "picture 1 away")

    def test_what_waits_for_the_layout_runs_once_it_is_there(self):
        self.still.then(lambda: self.did.append("at once"))
        self.assertEqual(self.did, ["at once"])
        self.still.change(lambda: self.still.then(lambda: self.did.append("later")))
        self.assertNotIn("later", self.did)
        self.top.run()
        self.order("picture 1 over", "later", "picture 1 away")


if __name__ == "__main__":
    unittest.main()
