"""A change made a step at a time, in a sheet docked to the window's right edge: the admin pages' way to change what
their first screen shows as facts (the Server tab's database, ports, monitoring and trusted authorities: server_flows;
the sign-in providers' too). One question a step, the steps' progress over it, Back and the step's one main key under
it; each step's answer is checked here before the next step opens (or the same one comes back with what is wrong),
and what was typed is kept here between the steps (a Draft): a secret is never written back into a page.

A page that uses it:

- Its flows: Flow(name, title, steps), each step a Step(key, name, question, kind, ...). The kind says how
  templates/_wizard.html draws the step: "choose" (big cards, one of them chosen), "fields" (a few fields, the
  rarely needed ones folded under Advanced until the person opens it or a check asks for one of them), "checks" (a
  row a check, its lamp and its words, run here when the step opens), "job" (a long piece of work's progress),
  "review" (what will happen, the main key doing it) and "done" (the new state). A step's own work is the flow's,
  each function given the Context (the site, the reader's words, the draft, the admin, what was wrong):
    content(ctx)        the step's model for the template (its choices, fields, checks or lines: _wizard.html)
    accept(ctx, form)   {} once the step's answer is taken (the draft's values written), else what is wrong:
                        {field: words, "base": words for the step}; a review's accept makes the change itself
    skip(ctx)           True when the step is not asked of this draft (a file needs no server's address)
    main(ctx)           the step's main key's words (Next unless it says)
    waiting(ctx)        True while the step cannot go on (a job running): its main key is off; a "checks" step
                        that waits on a refusal (its content's passed false, its again words given) has Check again as
                        its main key instead, the one way on once the refusal's step is done
- Its drafts: Drafts() kept by the site (Site.drafts): start(flow, owner) makes one, get(id, owner) gives back the
  admin's own (none for another's, nor one left alone past DRAFT_SECONDS), end(id) forgets one.
- On GET (?flow=&step=&draft=, address() makes it): view(flow, ctx, step) is the sheet's model, which the page's
  template draws with {% from "_wizard.html" import sheet %}{{ sheet(v) }}.
- On POST (action=wizard with flow, step, draft and go: "next", or "again" for a step that runs its checks again):
  answer(flow, ctx, step, form) says where to go: ("step", key), ("same", what is wrong) or ("done", None).
"""

import secrets
import threading
import time
import urllib.parse

# Seconds a draft is kept after its last use (a person who leaves the sheet open over lunch starts it again), and the
# drafts kept at most (each admin's few: the oldest goes first).
DRAFT_SECONDS = 1800.0
DRAFTS_MOST = 64
# The step kinds the template draws.
KINDS = ("choose", "fields", "checks", "job", "review", "done")


class Step:
    """One question of a flow (see the module's words)."""

    def __init__(self, key, name, question, kind, content=None, accept=None, skip=None, main=None, waiting=None,
                 lead=None):
        if kind not in KINDS:
            raise ValueError("a step is one of %s" % ", ".join(KINDS))
        # Its key in the address, its name in the progress and its question over the step (strings.py keys), and the
        # one line under the question when it has one (a fact, never advice).
        self.key, self.name, self.question, self.kind, self.lead = key, name, question, kind, lead
        self.content, self.accept, self.skip, self.main, self.waiting = content, accept, skip, main, waiting


class Flow:
    """A change's steps, in order, under its title (a strings.py key: the words of the key that opens it; or a function
    of the Context giving them, for a change whose name depends on what it changes)."""

    def __init__(self, name, title, steps):
        self.name, self.title, self.steps = name, title, list(steps)
        keys = [s.key for s in self.steps]
        if len(set(keys)) != len(keys):
            raise ValueError("a flow's steps have keys of their own")

    def asked(self, ctx):
        """The steps this draft is asked, in order (those a step's skip() leaves out are not shown at all)."""
        return [s for s in self.steps if not (s.skip and s.skip(ctx))]

    def step(self, ctx, key):
        """The asked step of this key, else the first one (an address with a step the draft no longer asks)."""
        asked = self.asked(ctx)
        return next((s for s in asked if s.key == key), asked[0])


class Draft:
    """What one admin typed in one flow so far: values by field, the fields a check asked for (shown unfolded), and
    what the steps ran (a test's checks, a job's id)."""

    def __init__(self, flow, owner):
        self.id = secrets.token_urlsafe(12)
        self.flow, self.owner = flow, owner
        self.values, self.asked, self.results = {}, set(), {}
        self.used = time.monotonic()


class Drafts:
    """The drafts of one site, shared by every worker thread (one lock, held only to look up and store)."""

    def __init__(self, seconds=DRAFT_SECONDS, most=DRAFTS_MOST, clock=time.monotonic):
        self.seconds, self.most, self.clock = seconds, most, clock
        self._drafts = {}
        self._lock = threading.Lock()

    def _forget_old(self):
        # (Under the lock.) Those left alone too long go, then the oldest past the most kept.
        now = self.clock()
        for key in [k for k, d in self._drafts.items() if now - d.used > self.seconds]:
            del self._drafts[key]
        while len(self._drafts) >= self.most:
            del self._drafts[min(self._drafts, key=lambda k: self._drafts[k].used)]

    def start(self, flow, owner):
        """A new draft of `flow` for the admin `owner` (an account's id)."""
        draft = Draft(flow, owner)
        draft.used = self.clock()
        with self._lock:
            self._forget_old()
            self._drafts[draft.id] = draft
        return draft

    def get(self, key, owner, flow=None):
        """The admin's own draft of this id (of `flow` when named), or None."""
        with self._lock:
            draft = self._drafts.get(key or "")
            if draft is None or draft.owner != owner or (flow is not None and draft.flow != flow):
                return None
            if self.clock() - draft.used > self.seconds:
                del self._drafts[draft.id]
                return None
            draft.used = self.clock()
            return draft

    def end(self, key):
        with self._lock:
            self._drafts.pop(key, None)


class Context:
    """What a step's functions are given: the site, the reader's words, the draft, the admin, and what was wrong with
    the step's last answer ({field or "base": words})."""

    def __init__(self, site, w, draft, user, errors=None):
        self.site, self.w, self.draft, self.user = site, w, draft, user
        self.errors = errors or {}

    @property
    def values(self):
        return self.draft.values


def address(base, flow, step=None, draft=None):
    """The page's address with the sheet of `flow` open at `step` (its first when None), and the sheet's place."""
    query = {"flow": flow}
    if step:
        query["step"] = step
    if draft:
        query["draft"] = draft
    return "%s?%s#sheet" % (base, urllib.parse.urlencode(query))


def view(flow, ctx, key, base):
    """The sheet's model for the step `key` of `flow` (its first when the draft no longer asks it): the title, every
    asked step with its state (done, now, later) and number, the step itself (its kind, question, lead and the flow's
    content), what was wrong, Back's address, the main key's words and whether it is off (or, for checks refused,
    the words of Check again, the main key then), and the close's address."""
    w = ctx.w
    asked = flow.asked(ctx)
    step = flow.step(ctx, key)
    at = asked.index(step)
    shown = [{"key": s.key, "name": w(s.name), "n": i + 1, "state": "done" if i < at else ("now" if i == at else "later")}
             for i, s in enumerate(asked)]
    model = {"key": step.key, "kind": step.kind, "question": w(step.question),
             "lead": w(step.lead) if step.lead else None}
    if step.content:
        model.update(step.content(ctx))
    # Back to the step before (none from the first, nor once the change is made: its done step is the end).
    back = address(base, flow.name, asked[at - 1].key, ctx.draft.id) if at > 0 and step.kind != "done" else None
    title = flow.title(ctx) if callable(flow.title) else w(flow.title)
    waiting = bool(step.waiting and step.waiting(ctx))
    # Checks refused: the one way on is to check again once the refusal's step is done (its command run, its right
    # given), so Check again is the main key, where Next stands once they pass (never a Next that is off, with the
    # key that goes on below the fold of a long refusal).
    again = model.get("again") if waiting and step.kind == "checks" and not model.get("passed") else None
    return {"flow": flow.name, "title": title, "draft": ctx.draft.id, "steps": shown, "now": at + 1,
            "of": len(asked), "step": model, "errors": ctx.errors, "back": back,
            "main": step.main(ctx) if step.main else w("wizard.close" if step.kind == "done" else "wizard.next"),
            "waiting": waiting, "again": again, "close": base}


def answer(flow, ctx, key, form):
    """A step's answer posted: ("step", the next asked step's key) once it is taken, ("same", what is wrong) when it is
    not, or ("done", None) past the last step. A step whose checks are asked again (go=again) comes back as itself."""
    step = flow.step(ctx, key)
    errors = step.accept(ctx, form) if step.accept else {}
    if errors:
        return "same", errors
    if form.get("go") == "again":
        return "step", step.key
    # The steps asked now (an answer may change them: the kind chosen decides whether an address is asked).
    asked = flow.asked(ctx)
    at = next((i for i, s in enumerate(asked) if s.key == step.key), len(asked) - 1)
    if at + 1 < len(asked):
        return "step", asked[at + 1].key
    return "done", None
