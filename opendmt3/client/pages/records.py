"""RECORDS: the chosen player's numbers, weeks, recent plays and best scores, on cards as the other pages have
theirs."""

import threading
import time
import tkinter as tk

from PIL import ImageTk

from opendmt3.client import actions, art, theme, widgets

from opendmt3.client.pages.common import CARD_GAP, TITLES, Pair, card, pair_card, play_line


def build_records(app, parent):
    """The chosen player's records: numbers, the last 12 weeks, recent plays and best scores (actions.records), read
    on a thread (another server answers over the network); the site's DJ page has the rest."""
    ui, w = app.ui, app.words
    box = tk.Frame(parent, bg=theme.BG)
    box.pack(fill="both", expand=True)
    # Until the records come, the page's card says they are being read (an empty page says nothing).
    waiting = card(box, ui, last=True, kind="info")
    widgets.label(waiting.body, ui, w("records.loading"), fg=theme.MUTED).pack(anchor="w")
    state, host = app.state, app.host
    # The page shows with its records when they come soon enough.
    still = widgets.still_of(box)
    came = still.wait(box)

    def shown(draw, what):
        # The page may have been left while they were read.
        if box.winfo_exists():
            still.change(lambda: draw(app, box, what))
        came()

    def work():
        try:
            found = actions.records(state, host)
        except Exception as e:  # noqa: BLE001  (shown in the page, never a silent stop)
            if actions.unreachable(e):
                # The server did not answer: NET goes out and the ready check says it, as at PLAY.
                app.post(lambda: app.server_reached(False))
            if getattr(e, "code", None) == "sign_in":
                # The server no longer takes the sign-in: forgotten, as everywhere a call is refused so; the card
                # under says so with the way to ONLINE's sign-in.
                app.post(app.token_refused)
            app.post(lambda e=e: shown(_records_failed, e))
            return
        if state.mode == "server":
            app.post(lambda: app.server_reached(True))
        app.post(lambda: shown(_records_drawn, found))

    threading.Thread(target=work, daemon=True, name="records").start()


def _records_failed(app, box, error):
    """Why there are no records to show, on the page's card, and the way to what fixes it."""
    ui, w = app.ui, app.words
    for child in box.winfo_children():
        child.destroy()
    why = card(box, ui, last=True, kind="info")
    key = getattr(error, "key", None)
    # Something still to do (sign in, choose a player, play on a server) in amber; what went wrong (a server that does
    # not answer, a file that does not read) in the pink that reads, as on every page.
    todo = key in ("error.records.signin", "error.records.offline", "error.records.guest")
    if key == "error.records.signin" and app.state.mode == "server" and not app.state.server_url:
        words = w("records.connect_first")
    else:
        words = w.error(error)
    widgets.label(why.body, ui, words, fg=theme.AMBER if todo else theme.BAD_INK, wrap_margin=0).pack(fill="x")
    if getattr(error, "key", None) in ("error.records.signin", "error.records.offline", "error.api.sign_in"):
        # The page that fixes it, by the menu's own name, as HELP's lines name theirs.
        widgets.link(why.body, ui, TITLES["online"], lambda: app.go("online")).pack(anchor="w", pady=(ui.px(10), 0))
    elif getattr(error, "key", None) == "error.records.guest":
        # A guest has no records: the player is chosen on the PLAY page.
        widgets.link(why.body, ui, TITLES["play"], lambda: app.go("play")).pack(anchor="w", pady=(ui.px(10), 0))
    else:
        # A server that did not answer may answer now: Try again; on another server, beside it the page that has its
        # address and its connection test (a card for one key said little but the key).
        ways = tk.Frame(why.body, bg=why.body.cget("bg"))
        ways.pack(fill="x", pady=(ui.px(10), 0))
        widgets.Button(ways, ui, w("records.again"), lambda: app.go("records")).pack(side="left")
        if app.state.mode == "server":
            widgets.link(ways, ui, TITLES["online"], lambda: app.go("online")).pack(side="left", padx=(ui.px(16), 0))


def _records_open_site(app, player):
    """The site's DJ page: on this PC signed in at once (a one-use link), on another server where the player signs in."""
    if app.state.mode == "this_pc":
        app.open_records()
    else:
        actions.open_link("%s/dj/%d" % (app.state.server_url.rstrip("/"), player))


def chart_words(w, item):
    """A play's chart in the page's words: its mode, pattern and level; a CLUB set's mode alone, its stages being of a
    chart each."""
    if not item["pattern"]:
        return item["mode_name"]
    if item.get("level"):
        return w("records.chart.level", mode=item["mode_name"], n=item["pattern"], level=item["level"])
    return w("records.chart", mode=item["mode_name"], n=item["pattern"])


def _records_drawn(app, box, dj):
    ui, w = app.ui, app.words
    for child in box.winfo_children():
        child.destroy()
    # ---- the DJ: name, numbers
    head = widgets.Card(box, ui, kind="member")
    head.pack(fill="x", pady=(0, ui.px(CARD_GAP)))
    top = tk.Frame(head.body, bg=head.body.cget("bg"))
    top.pack(fill="x")
    # The name in the face of its own letters: a Latin name in the wide face in both languages.
    name_font = ui.fonts.by_script(dj["dj_name"], ui.fonts.title_wide, ui.fonts.title_hangul)
    tk.Label(top, text=dj["dj_name"], font=name_font, fg=theme.TEXT, bg=top.cget("bg")).pack(side="left")
    # The DJ card's level, as the game shows it (an older server sends no card).
    card = dj.get("dj_card") or {}
    if card.get("level"):
        # The level as the game's level badge shows it: its tier's gem (a tier every ten levels), then "Lv n".
        gem = art.level_gem(theme.level_tier(card["level"]), ui.scale)
        badge = tk.Label(top, bg=top.cget("bg"), bd=0, padx=0, pady=0)
        badge.image = ImageTk.PhotoImage(gem, master=badge)
        badge.opendmt3_picture = gem
        badge.configure(image=badge.image)
        badge.pack(side="left", padx=(ui.px(12), ui.px(6)))
        tk.Label(top, text="Lv %d" % card["level"], font=ui.fonts.body_bold, fg=theme.TEXT, bg=top.cget("bg")).pack(
            side="left")
    # At the card's top right, out of its cut corner by the cut (the body's own padding is the rest of the room).
    widgets.Button(top, ui, w("records.site"), lambda: _records_open_site(app, dj["player"])).pack(
        side="right", padx=(0, ui.px(head.cut)))
    if card.get("comment"):
        # The comment over the plate in the game.
        widgets.label(head.body, ui, card["comment"], fg=theme.MUTED, bg=head.body.cget("bg"), wrap_margin=0).pack(
            fill="x", pady=(ui.px(4), 0))
    summary, done = dj["summary"], dj["activity"]
    seconds = done["seconds"]
    played = (w("common.hours", h=seconds // 3600, m=(seconds % 3600) // 60) if seconds >= 3600
              else w("common.minutes", m=seconds // 60))
    numbers = tk.Frame(head.body, bg=head.body.cget("bg"))
    numbers.pack(fill="x", pady=(ui.px(14), 0))
    for i, (value, key) in enumerate(((summary["plays"], "records.plays"), (summary["songs"], "records.songs"),
                                      (summary["charts"], "records.charts"), (done["sessions"], "records.sessions"),
                                      (played, "records.time"))):
        # The numbers on one line's foot and their names on the next, whichever face a number is in.
        bg = numbers.cget("bg")
        # Digits and their units in one face ("1시간 3분" whole in Pretendard, "1 h 3 min" in the wide face).
        tk.Label(numbers, text=str(value), font=ui.fonts.by_script(str(value), ui.fonts.display_big,
                                                                     ui.fonts.display_big_hangul),
                 fg=theme.TEXT, bg=bg).grid(row=0, column=i, sticky="sw", padx=(0, ui.px(28)))
        tk.Label(numbers, text=w(key), font=ui.fonts.small, fg=theme.MUTED, bg=bg).grid(row=1, column=i, sticky="w",
                                                                                          padx=(0, ui.px(28)))
    # ---- the last 12 weeks: one bar a week, this week last; the chosen week's number under the chart. A week is
    # chosen by a click or a tap on it, or with the arrow keys once Tab has reached the chart (a cyan ring), never by
    # the pointer alone: a touch screen has no pointer resting over a bar. The pointer over a bar shows its number
    # until it leaves, and the chosen week's comes back.
    weeks = done["weeks"]
    most = max([wk["plays"] for wk in weeks] or [0])
    widgets.section(head.body, ui, w("records.weeks"), bg=head.body.cget("bg")).pack(fill="x",
                                                                                     pady=(ui.px(20), ui.px(12)))
    chart_height = ui.px(88)
    ring = max(1, ui.px(2))
    # Its keyboard ring goes round the week the keys are on, as a list's does, not round the whole chart (a frame with
    # the bars against its edges).
    chart = tk.Canvas(head.body, height=chart_height, bg=head.body.cget("bg"), bd=0, takefocus=1, cursor="hand2",
                      highlightthickness=0)
    chart.pack(fill="x")
    # What it is to the UI run (tests/e2e/ui/shots.py), which chooses its weeks as a person does.
    chart.opendmt3_weeks = True
    readout = tk.Label(head.body, text=w("records.most", n=most), font=ui.fonts.small, fg=theme.MUTED,
                       bg=head.body.cget("bg"))
    readout.pack(anchor="w", pady=(ui.px(8), 0))
    day = lambda t: time.strftime("%m/%d", time.localtime(t))  # noqa: E731  (a week's ends as month/day)
    # The week chosen (None: none yet, the line says the most in a week and how to choose one), the one the pointer is
    # over, and whether the chart has the keyboard.
    picked = {"week": None, "over": None, "keys": False}

    def say():
        shown = picked["over"] if picked["over"] is not None else picked["week"]
        if shown is None:
            readout.configure(text=w("records.most", n=most), fg=theme.MUTED)
            return
        wk = weeks[shown]
        readout.configure(text=w("records.week", start=day(wk["from"]), end=day(wk["to"]), n=wk["plays"]),
                          fg=theme.TEXT)

    def draw(_event=None):
        chart.delete("all")
        width = chart.winfo_width()
        if width < 50:
            return
        slot = width / len(weeks)
        bar = min(ui.px(22), slot * 0.5)
        # The line the bars stand on, and the room over the tallest of them, inside the chosen week's slab.
        base, over_bar = chart_height - ui.px(4), ui.px(10)
        chart.create_line(0, base, width, base, fill=theme.LINE)
        # The week the keys are on: the chosen one, or this week before any is.
        on = picked["week"] if picked["week"] is not None else len(weeks) - 1
        for i, wk in enumerate(weeks):
            x = i * slot + (slot - bar) / 2
            # A week's slab keeps a step either side of its bar.
            room = min(ui.px(10), (slot - bar) / 2)
            if i == picked["week"]:
                # The chosen week: a slab of the cards' lighter colour, the chart's height, behind its bar.
                chart.create_rectangle(x - room, 0, x + bar + room, base, fill=theme.PANEL_HI, outline="")
            if i == on and picked["keys"]:
                chart.create_rectangle(x - room + ring // 2, ring // 2, x + bar + room - ring // 2, base - ring // 2,
                                       outline=theme.CYAN, width=ring)
            if not wk["plays"] or not most:
                continue
            top_y = base - (base - over_bar) * wk["plays"] / most
            # Its own bar in the section's bright colour once chosen, the others in its light.
            colour = ui.section["accent"] if i == picked["week"] else ui.section["light"]
            chart.create_rectangle(x, top_y, x + bar, base, fill=colour, outline="")

    def week_at(x):
        return min(len(weeks) - 1, max(0, int(x / max(1, chart.winfo_width()) * len(weeks))))

    def choose(i):
        picked["week"], picked["over"] = i, None
        draw()
        say()

    def move(by):
        start = picked["week"] if picked["week"] is not None else len(weeks) - 1 + (1 if by < 0 else 0)
        choose(max(0, min(len(weeks) - 1, start + by)))
        return "break"

    def over(i):
        picked["over"] = i
        say()

    def keys(on):
        picked["keys"] = on
        draw()

    chart.bind("<Configure>", draw)
    chart.bind("<FocusIn>", lambda e: keys(True))
    chart.bind("<FocusOut>", lambda e: keys(False))
    # A click or a tap chooses the week under it, and brings the keyboard to the chart.
    chart.bind("<Button-1>", lambda e: (chart.focus_set(), choose(week_at(e.x))))
    chart.bind("<Motion>", lambda e: over(week_at(e.x)))
    chart.bind("<Leave>", lambda e: over(None))
    for key, by in (("<Left>", -1), ("<Right>", 1)):
        chart.bind(key, lambda e, by=by: move(by))
    chart.bind("<Home>", lambda e: (choose(0), "break")[1])
    chart.bind("<End>", lambda e: (choose(len(weeks) - 1), "break")[1])
    # ---- recent plays and best scores, side by side (one over the other in a small window, where half of it is too
    # narrow for a play's line)
    row = Pair(app, box, last=True)
    for side, title_key, items in ((row.left, "records.recent", dj["recent"]),
                                   (row.right, "records.bests", dj["bests"][:10])):
        # The scoreboard: the game's result panel, scores in the game's figures and colour.
        card = pair_card(side, ui, w(title_key), kind="result")
        if not items:
            widgets.label(card.body, ui, w("records.none"), fg=theme.MUTED, bg=card.body.cget("bg"),
                          wrap_margin=0).pack(fill="x")
        for i, item in enumerate(items):
            if i:
                # One play each, parted by the card's faint lines, as PLAY's last game has them.
                widgets.divider(card.body, ui)
            def facts(line, combo, item=item):
                words = " · ".join(part for part in (chart_words(w, item), combo) if part)
                tk.Label(line, text=words, font=ui.fonts.small, fg=theme.MUTED, bg=line.cget("bg")).pack(side="left")
            play_line(card.body, ui, w, item, facts)
