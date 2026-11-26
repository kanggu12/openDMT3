"""A server's first run as a first-time person meets it: the owner's first-run page and every first visit in the
browser's own language, the empty server's pages saying their state, and the first steps on the Status tab."""

import unittest

from tests.server.test_web import WEB, WebBase

# What a Korean browser sends (Chrome and Edge on a Korean Windows), and an English one.
KOREAN = "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7"
ENGLISH = "en-US,en;q=0.9"


class BrowserLanguageTest(unittest.TestCase):
    """The site's language read from a browser's Accept-Language (common.browser_language), with no site to run."""

    def test_the_language_the_browser_puts_first_by_its_weights(self):
        from opendmt3.server.web.common import browser_language
        for header, language in (
                (KOREAN, "ko"), (ENGLISH, "en"),
                # English first, Korean after it: English.
                ("en-US,en;q=0.9,ko;q=0.8", "en"),
                # Korean weighed above an English listed first.
                ("en;q=0.5,ko", "ko"),
                # Equal weights: the first listed.
                ("ko;q=0.5,en;q=0.5", "ko"), ("en;q=0.5,ko;q=0.5", "en"),
                # A language the site does not have before Korean: Korean is the one it has.
                ("ja-JP,ja;q=0.9,ko;q=0.5", "ko"),
                # Neither, nothing, any language, both refused, a weight that is not a number: the site's own.
                ("ja", "en"), ("", "en"), (None, "en"), ("*", "en"), ("ko;q=0,en;q=0", "en"), ("ko;q=x", "en"),
                # A tag's case and its region are not the language.
                ("KO", "ko"), ("ko-kr", "ko"), (" ko ; q = 0.8 ", "ko")):
            self.assertEqual(browser_language(header), language, header)


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class FirstVisitLanguageTest(WebBase):
    """Every page in the browser's language until the visitor chooses one with the switch."""

    def test_the_owners_first_run_page_opens_in_the_browsers_language(self):
        # A server with no account, its first-run page opened on the server PC by a Korean browser.
        page = self.local.get("/owner", headers={"Accept-Language": KOREAN})
        self.assertEqual(page.status_code, 200)
        self.assertIn('<html lang="ko">', page.text)
        self.assertIn("운영자 계정 만들기", page.text)
        page = self.local.get("/owner", headers={"Accept-Language": ENGLISH})
        self.assertIn('<html lang="en">', page.text)
        self.assertIn("Make the owner&#39;s account", page.text)

    def test_a_first_visit_opens_in_the_browsers_language_and_says_it_varies_by_it(self):
        self.make()
        page = self.client.get("/signin", headers={"Accept-Language": KOREAN})
        self.assertIn('<html lang="ko">', page.text)
        # The switch shows Korean as the one on.
        self.assertIn('lang="ko" class="on">KOR</a>', page.text)
        # A cache between must keep the two languages' pages apart.
        self.assertIn("Accept-Language", page.headers["vary"])
        self.assertIn("Cookie", page.headers["vary"])
        # A browser in a language the site does not have: English.
        page = self.client.get("/signin", headers={"Accept-Language": "fr-FR,fr;q=0.9"})
        self.assertIn('<html lang="en">', page.text)

    def test_the_language_chosen_with_the_switch_wins_over_the_browsers(self):
        self.make()
        self.client.get("/lang/en", follow_redirects=False)
        page = self.client.get("/signin", headers={"Accept-Language": KOREAN})
        self.assertIn('<html lang="en">', page.text)
        self.client.get("/lang/ko", follow_redirects=False)
        page = self.client.get("/signin", headers={"Accept-Language": ENGLISH})
        self.assertIn('<html lang="ko">', page.text)
