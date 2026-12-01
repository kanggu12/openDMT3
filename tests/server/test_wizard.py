"""SET-25: the wizard (web/wizard.py) the admin pages make their changes with, a step at a time: a flow's steps and the
ones a draft is not asked, the sheet's model of a step (its progress, Back, its main key, what was wrong), an answer
taken or refused, a step asked again, and the drafts kept between the steps (an admin's own, for a while, a few)."""

import unittest

from opendmt3.server.web import wizard


def words(key, **values):
    """The page's words, as the keys themselves (the model's words are its own to test)."""
    return key + ("(%s)" % ",".join("%s=%s" % kv for kv in sorted(values.items())) if values else "")


def make_flow():
    """Three questions: a choice, a server's address (not asked when the choice is the file), what will happen."""
    def kind_accept(ctx, form):
        if form.get("kind") not in ("file", "server"):
            return {"base": "choose"}
        ctx.values["kind"] = form["kind"]
        return {}

    def where_accept(ctx, form):
        if not form.get("host"):
            return {"host": "empty"}
        ctx.values["host"] = form["host"]
        return {}

    def where_skip(ctx):
        return ctx.values.get("kind") == "file"

    def review_accept(ctx, form):
        ctx.draft.results["kept"] = dict(ctx.values)
        return {}
    return wizard.Flow("thing", "title.thing", [
        wizard.Step("kind", "step.kind", "q.kind", "choose", accept=kind_accept,
                    content=lambda ctx: {"choices": ["file", "server"]}),
        wizard.Step("where", "step.where", "q.where", "fields", accept=where_accept, skip=where_skip),
        wizard.Step("review", "step.review", "q.review", "review", accept=review_accept,
                    main=lambda ctx: "keep it", waiting=lambda ctx: ctx.values.get("hold", False)),
        wizard.Step("done", "step.done", "q.done", "done"),
    ])


class WizardTest(unittest.TestCase):

    def setUp(self):
        self.flow = make_flow()
        self.drafts = wizard.Drafts()
        self.draft = self.drafts.start("thing", owner=1)

    def ctx(self, errors=None):
        return wizard.Context(None, words, self.draft, {"id": 1}, errors)

    def test_a_flow_is_walked_a_step_at_a_time_its_progress_and_keys_said(self):
        # SET-25
        view = wizard.view(self.flow, self.ctx(), None, "/admin/x")
        # The first step: its question, the steps with the one now lit, no Back, Next as its main key.
        self.assertEqual((view["step"]["key"], view["step"]["kind"], view["step"]["question"]), ("kind", "choose",
                                                                                                 "q.kind"))
        self.assertEqual([(s["n"], s["state"]) for s in view["steps"]], [(1, "now"), (2, "later"), (3, "later"),
                                                                          (4, "later")])
        self.assertEqual((view["back"], view["main"], view["now"], view["of"]), (None, "wizard.next", 1, 4))
        self.assertEqual(view["step"]["choices"], ["file", "server"])
        self.assertEqual((view["title"], view["close"], view["draft"]), ("title.thing", "/admin/x", self.draft.id))
        # Refused: the same step with what was wrong; taken: the next asked step.
        self.assertEqual(wizard.answer(self.flow, self.ctx(), "kind", {}), ("same", {"base": "choose"}))
        self.assertEqual(wizard.answer(self.flow, self.ctx(), "kind", {"kind": "server"}), ("step", "where"))
        self.assertEqual(wizard.answer(self.flow, self.ctx(), "where", {}), ("same", {"host": "empty"}))
        view = wizard.view(self.flow, self.ctx({"host": "empty"}), "where", "/admin/x")
        self.assertEqual(view["errors"], {"host": "empty"})
        self.assertEqual(view["back"], wizard.address("/admin/x", "thing", "kind", self.draft.id))
        self.assertEqual(wizard.answer(self.flow, self.ctx(), "where", {"host": "db"}), ("step", "review"))
        # The review's own main key, off while it waits; then the done step closes (no Back).
        self.draft.values["hold"] = True
        view = wizard.view(self.flow, self.ctx(), "review", "/admin/x")
        self.assertEqual((view["main"], view["waiting"]), ("keep it", True))
        self.draft.values["hold"] = False
        self.assertEqual(wizard.answer(self.flow, self.ctx(), "review", {}), ("step", "done"))
        self.assertEqual(self.draft.results["kept"], {"kind": "server", "host": "db", "hold": False})
        view = wizard.view(self.flow, self.ctx(), "done", "/admin/x")
        self.assertEqual((view["back"], view["main"], [s["state"] for s in view["steps"]]),
                         (None, "wizard.close", ["done", "done", "done", "now"]))
        self.assertEqual(wizard.answer(self.flow, self.ctx(), "done", {}), ("done", None))
        # A step asked again (go=again) comes back as itself once its answer is taken.
        self.assertEqual(wizard.answer(self.flow, self.ctx(), "where", {"host": "db", "go": "again"}),
                         ("step", "where"))

    def test_a_step_the_draft_is_not_asked_is_not_shown_and_an_unknown_one_opens_the_first(self):
        # SET-25
        self.assertEqual(wizard.answer(self.flow, self.ctx(), "kind", {"kind": "file"}), ("step", "review"))
        view = wizard.view(self.flow, self.ctx(), "review", "/admin/x")
        self.assertEqual([s["key"] for s in view["steps"]], ["kind", "review", "done"])
        self.assertEqual((view["now"], view["of"]), (2, 3))
        self.assertEqual(view["back"], wizard.address("/admin/x", "thing", "kind", self.draft.id))
        # The address names a step the draft no longer asks (or none): the first one.
        self.assertEqual(wizard.view(self.flow, self.ctx(), "where", "/admin/x")["step"]["key"], "kind")
        self.assertEqual(wizard.address("/admin/x", "thing"), "/admin/x?flow=thing#sheet")
        with self.assertRaises(ValueError):
            wizard.Step("x", "n", "q", "carousel")
        with self.assertRaises(ValueError):
            wizard.Flow("y", "t", [wizard.Step("a", "n", "q", "done"), wizard.Step("a", "n", "q", "done")])

    def test_a_draft_is_its_admins_own_for_a_while_and_a_few_are_kept(self):
        # SET-25
        now = [0.0]
        drafts = wizard.Drafts(seconds=60, most=3, clock=lambda: now[0])
        mine = drafts.start("thing", owner=1)
        self.assertIs(drafts.get(mine.id, 1), mine)
        # Another admin's, another flow's, an id there is none of: none.
        self.assertIsNone(drafts.get(mine.id, 2))
        self.assertIsNone(drafts.get(mine.id, 1, flow="other"))
        self.assertIsNone(drafts.get("nothing", 1))
        self.assertIsNone(drafts.get(None, 1))
        # Each use keeps it a while longer; left alone past its seconds, gone.
        now[0] = 50
        self.assertIs(drafts.get(mine.id, 1), mine)
        now[0] = 100
        self.assertIs(drafts.get(mine.id, 1), mine)
        now[0] = 161
        self.assertIsNone(drafts.get(mine.id, 1))
        # Past the most kept, the one used longest ago goes first.
        first = drafts.start("thing", owner=1)
        now[0] += 1
        second = drafts.start("thing", owner=1)
        now[0] += 1
        third = drafts.start("thing", owner=1)
        now[0] += 1
        drafts.get(first.id, 1)
        drafts.start("thing", owner=1)
        self.assertIsNone(drafts.get(second.id, 1))
        self.assertIs(drafts.get(first.id, 1), first)
        self.assertIs(drafts.get(third.id, 1), third)
        drafts.end(first.id)
        self.assertIsNone(drafts.get(first.id, 1))


    def test_checks_refused_have_check_again_as_the_main_key_and_next_once_they_pass(self):
        # SET-40: a refused check's one way on is to check again once its step is done (a command run, a right
        # given): Check again is the foot's main key where Next stands once the checks pass, never a Next that is off
        # with the key that goes on below the fold of a long refusal.
        def content(ctx):
            return {"checks": [], "passed": ctx.values.get("passed", False), "again": "check again"}
        flow = wizard.Flow("thing", "title.thing", [
            wizard.Step("check", "step.check", "q.check", "checks", content=content,
                        waiting=lambda ctx: not ctx.values.get("passed", False)),
            wizard.Step("done", "step.done", "q.done", "done"),
        ])
        refused = wizard.view(flow, self.ctx(), "check", "/admin/x")
        self.assertEqual((refused["waiting"], refused["again"]), (True, "check again"))
        self.draft.values["passed"] = True
        passed = wizard.view(flow, self.ctx(), "check", "/admin/x")
        self.assertEqual((passed["waiting"], passed["again"], passed["main"]), (False, None, "wizard.next"))
        # The foot as the template draws it: Back, then the one main key.
        sheet = _sheet_macro()
        if sheet is None:
            self.skipTest("needs jinja2")
        foot = _foot(str(sheet(refused)))
        self.assertIn('<button class="btn primary" name="go" value="again">check again</button>', foot)
        self.assertNotIn('value="next"', foot)
        foot = _foot(str(sheet(passed)))
        self.assertIn('<button class="btn primary" name="go" value="next">wizard.next</button>', foot)
        self.assertNotIn('value="again"', foot)
        # Waiting on anything else (a job running, a review held) keeps Next, off: only checks refused check again.
        self.draft.values["hold"] = True
        held = wizard.view(self.flow, self.ctx(), "review", "/admin/x")
        self.assertIsNone(held["again"])
        self.assertIn('<button class="btn primary" name="go" value="next" disabled>keep it</button>',
                      _foot(str(sheet(held))))


def _sheet_macro():
    """The sheet's macro from templates/_wizard.html, with the page's globals made up (None without jinja2)."""
    try:
        import jinja2
    except ImportError:
        return None
    import os
    from opendmt3.server.web import strings
    folder = os.path.join(os.path.dirname(__file__), "..", "..", "opendmt3", "server", "web", "templates")
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(folder), autoescape=True)
    env.globals.update(w=strings.words("en"), csrf="made-up")
    return env.get_template("_wizard.html").module.sheet


def _foot(html):
    """The sheet's foot: its keys."""
    return html[html.index('<footer class="sheet-foot">'):html.index("</footer>")]

if __name__ == "__main__":
    unittest.main()
