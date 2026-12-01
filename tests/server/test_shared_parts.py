"""SET-35 to SET-37: parts every admin page shares, as the style sheet and the sheet's template draw them: the sheet's
file drop box whole (a step is no .form), the phone's step name shown whole, lines of long addresses that wrap in the
box to copy, and a Korean key's words apart. What they look like is the site check's and the pictures'
(tests/e2e/web/measure.js); here, that the rules are there and the markup takes them.
"""

import os
import re
import unittest

from tests.server.test_web import WEB

# The site's style sheet and its templates.
WEB_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "opendmt3", "server", "web")
CSS = os.path.join(WEB_DIR, "static", "site.css")
TEMPLATES = os.path.join(WEB_DIR, "templates")


def css_rules(css, media=None):
    """The style sheet's rules as (selectors, declarations): those outside any @media block, or those inside the
    @media blocks whose condition is `media` (comments left out)."""
    text = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    found, depth, block_media, start = [], 0, None, 0
    # Walk the braces: an @media block's rules are the ones one level in.
    for m in re.finditer(r"[{}]", text):
        if m.group(0) == "{":
            head = text[start:m.start()].strip()
            if depth == 0 and head.startswith("@media"):
                block_media = head[len("@media"):].strip()
            elif (depth == 0 and media is None) or (depth == 1 and block_media == media):
                found.append(([part.strip() for part in head.split(",")], None, m.end()))
            depth += 1
        else:
            depth -= 1
            if found and found[-1][1] is None and found[-1][2] <= m.start():
                found[-1] = (found[-1][0], text[found[-1][2]:m.start()], found[-1][2])
            if depth == 0:
                block_media = None
        start = m.end()
    out = []
    for selectors, body, _ in found:
        declarations = {}
        for part in (body or "").split(";"):
            if ":" in part:
                name, value = part.split(":", 1)
                declarations[name.strip()] = " ".join(value.split())
        out.append((selectors, declarations))
    return out


def rule_of(rules, selector):
    """The declarations of the rule one of whose selectors is `selector` (None when there is none)."""
    for selectors, declarations in rules:
        if selector in selectors:
            return declarations
    return None


class SharedPartsTest(unittest.TestCase):

    def setUp(self):
        with open(CSS, encoding="utf-8") as f:
            self.css = f.read()

    def test_the_sheets_drop_box_and_its_step_name_on_a_phone_drawn_whole(self):
        # SET-35
        rules = css_rules(self.css)
        # A file's drop box in the sheet takes the form's layout of it (a row in the text's size and ink): a sheet's
        # step is no .form, and without it the box drew as an empty sliver over loose words.
        form, sheet = rule_of(rules, ".form label.drop"), rule_of(rules, ".wizard-sheet label.drop")
        self.assertIsNotNone(sheet)
        self.assertEqual(sheet, form)
        self.assertEqual(sheet["display"], "flex")
        # On a phone the steps' names hide but the one now, which takes the room the hidden ones leave, whole.
        phone = css_rules(self.css, "(max-width: 760px)")
        self.assertEqual(rule_of(phone, ".wizard-steps > li:not(.now) .step-name"), {"visibility": "hidden"})
        now = rule_of(phone, ".wizard-steps > li.now .step-name")
        self.assertEqual(now, {"max-width": "none", "overflow": "visible"})

    @unittest.skipUnless(WEB, "needs the web libraries")
    def test_lines_of_long_addresses_wrap_in_the_box_to_copy(self):
        # SET-36
        import jinja2
        from opendmt3.server.web import strings
        env = jinja2.Environment(loader=jinja2.FileSystemLoader(TEMPLATES), autoescape=True)
        env.globals.update(w=strings.words("en"), csrf="made-up")
        macros = env.get_template("_wizard.html").module
        addresses = "http://192.0.2.10:4730/signin/oidc/made-up/back\nhttp://192.0.2.10:4730/signin/oidc/made-up/logout"
        # A step that says code_wrap: its lines break where the box ends; one that does not keeps them on one line
        # each (a command, say, is read as it is).
        wrapped = str(macros.code_box({"code": addresses, "code_words": "Addresses", "code_wrap": True}))
        self.assertIn('<textarea id="sheet-code" class="code wrap" readonly rows="2"', wrapped)
        plain = str(macros.code_box({"code": "./dmt3 up", "code_words": "Command"}))
        self.assertIn('<textarea id="sheet-code" class="code" readonly rows="1"', plain)
        # The copy is whole either way: the lines as they are.
        self.assertIn(addresses, wrapped)
        wrap = rule_of(css_rules(self.css), ".code-box > textarea.code.wrap")
        self.assertEqual(wrap, {"white-space": "pre-wrap", "overflow-wrap": "anywhere"})

    @unittest.skipUnless(WEB, "needs the web libraries")
    def test_the_copy_key_stands_in_the_boxs_head_row_at_the_right_of_its_name(self):
        # SET-41
        import jinja2
        from opendmt3.server.web import strings
        env = jinja2.Environment(loader=jinja2.FileSystemLoader(TEMPLATES), autoescape=True)
        env.globals.update(w=strings.words("en"), csrf="made-up")
        macros = env.get_template("_wizard.html").module
        box = str(macros.code_box({"code": "CREATE DATABASE odt3;", "code_words": "As the server's admin"}))
        # Its name and its Copy key in one head row (as a group's key in its head row), over the box: the key in sight
        # with the box, never under a long one.
        head = box[box.index('<div class="code-head">'):box.index("</div>")]
        self.assertIn('<label class="label" for="sheet-code">As the server&#39;s admin</label><button type="button" '
                      'class="btn small" data-copy="sheet-code"', head)
        self.assertLess(box.index('<div class="code-head">'), box.index("<textarea"))
        rule = rule_of(css_rules(self.css), ".code-box > .code-head")
        self.assertEqual((rule["display"], rule["justify-content"], rule["align-items"]),
                         ("flex", "space-between", "center"))

    def test_a_korean_keys_words_stand_apart(self):
        # SET-37
        # The text face's space is a fifth of a letter: in a key's bold, two Hangul blocks met over it ("화면 보기"
        # read as one word). A Korean page's keys put a tenth of a letter more between their words.
        self.assertEqual(rule_of(css_rules(self.css), "body.lang-ko .btn"), {"word-spacing": "0.1em"})


if __name__ == "__main__":
    unittest.main()
