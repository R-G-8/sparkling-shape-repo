"""
End-to-end tests in a real browser (Playwright + Chromium) against Django's live test server.

They walk through the stories the way a user does: sign up, import the sample
Netflix file, rank by click, arrow key and swipe, open a title's details,
get recommendations, write a watch personality, follow a friend, and use the
A/B page. The LLM and TMDB
are mocked in-process, so these never call external services.

They are slow and need a browser, so they only run when E2E=1:

    pip install -r requirements-dev.txt && playwright install chromium
    E2E=1 SECRET_KEY=x python manage.py test --tag e2e

CI runs them in their own job (.github/workflows/ci.yml). To use an existing
Chromium instead of `playwright install`, set PLAYWRIGHT_CHROMIUM_EXECUTABLE.
"""

import json
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.cache import cache
from django.test import override_settings, tag

from abtest.models import Visitor
from abtest.views import team_hash
from library.models import RankedTitle, Title
from library.ranking import record_pick

RUN_E2E = os.environ.get("E2E") == "1"
SAMPLE = Path(settings.BASE_DIR) / "static" / "samples" / "NetflixViewingHistory-sample.csv"
PASSWORD = "e2e-unique-Pass-7731"
RECOMMENDED = ["Alice in Borderland", "Severance", "Mindhunter Redux", "Kingdom", "Narcos: Mexico", "The Night Agent"]


def fake_llm(messages, response_format=None, max_tokens=None):
    """Answers like the model would, for whichever feature is asking (by its schema's name)."""
    if response_format["json_schema"]["name"] == "watch_personality":
        description = "You rank *Squid Game* near the top. Dark and Ozark say you like your stakes high."
        return json.dumps({"label": "The Deadline Thriller-Seeker", "description": description}), "test/model"
    items = [{"title": t, "year": 2022, "kind": "series", "reason": f"Because you liked Squid Game: {t}."} for t in RECOMMENDED]
    return json.dumps({"recommendations": items}), "test/model"


def fake_tmdb(name):
    return {
        "tmdb_id": 1,
        "media_type": "tv",
        "tmdb_name": name,
        "year": 2021,
        "overview": f"Overview of {name} from the mocked movie database.",
        "poster_path": "",
        "cast": ["Actor One", "Actor Two"],
    }


@tag("e2e")
@unittest.skipUnless(RUN_E2E, "set E2E=1 to run browser tests")
@override_settings(OPENROUTER_API_KEY="test-key", TMDB_API_KEY="test-key")
class BrowserTests(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls):
        # Playwright's sync API runs an event loop; Django's ORM refuses to run
        # inside one unless told this is fine (it is: one thread, test code).
        os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"
        super().setUpClass()
        from playwright.sync_api import sync_playwright

        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(
            executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None
        )

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        super().tearDownClass()

    def setUp(self):
        cache.clear()
        patches = [
            mock.patch("recommendations.services.openrouter.chat_completion", side_effect=fake_llm),
            mock.patch("library.details.tmdb.lookup", side_effect=fake_tmdb),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def new_page(self, **context):
        browser_context = self.browser.new_context(**context)
        self.addCleanup(browser_context.close)
        page = browser_context.new_page()
        page.set_default_timeout(10_000)
        # Pico CSS comes from a CDN; tests shouldn't depend on it.
        page.route(re.compile(r"^https://cdn\.jsdelivr\.net/"), lambda route: route.fulfill(body="", content_type="text/css"))
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        self.addCleanup(lambda: self.assertEqual(errors, [], "JavaScript errors on the page"))
        return page

    def url(self, path):
        return f"{self.live_server_url}{path}"

    def log_in(self, page, username):
        page.goto(self.url("/login/"))
        page.fill("input[name=username]", username)
        page.fill("input[name=password]", PASSWORD)
        page.click("main button[type=submit]")
        page.wait_for_url(self.url("/dashboard/"))

    def picks(self, page):
        return int(re.search(r"(\d+) picks? so far", page.inner_text(".rank-footer")).group(1))

    def test_new_user_imports_ranks_and_gets_recommendations(self):
        page = self.new_page(viewport={"width": 1280, "height": 900})

        # Sign up: lands on the dashboard's first step.
        page.goto(self.url("/signup/"))
        page.fill("input[name=username]", "e2e-new-user")
        page.fill("input[name=password1]", PASSWORD)
        page.fill("input[name=password2]", PASSWORD)
        page.click("main button[type=submit]")
        page.wait_for_url(self.url("/dashboard/"))
        self.assertIn("Choose your service", page.inner_text("main"))

        # Import the sample Netflix file.
        page.click("text=Netflix")
        page.wait_for_url(self.url("/import/netflix/"))
        page.set_input_files("input[type=file]", str(SAMPLE))
        page.click("main form button[type=submit]")
        page.wait_for_url(self.url("/dashboard/"))
        self.assertIn("Imported 29 titles", page.inner_text(".messages"))

        # Rank: a click, then the right arrow key.
        page.goto(self.url("/rank/"))
        self.assertEqual(self.picks(page), 0)
        page.click("form[data-side=left] .pick-card")
        page.wait_for_function("document.querySelector('.rank-footer').innerText.includes('1 pick so far')")
        page.wait_for_load_state("load")  # rank.js is deferred; a key pressed before it runs does nothing
        page.keyboard.press("ArrowRight")
        page.wait_for_function("document.querySelector('.rank-footer').innerText.includes('2 picks so far')")
        self.assertIn("2021 · Series", page.inner_text("#pair"))  # details on the cards

        # My ranking lists what was picked, and each title opens its details.
        page.goto(self.url("/rankings/"))
        self.assertGreaterEqual(page.locator(".ranked-list li").count(), 3)
        page.locator(".ranked-list a").first.click()
        page.wait_for_url(re.compile(r"/titles/\d+/$"))
        self.assertIn("from the mocked movie database", page.inner_text("main"))
        self.assertIn("Actor One, Actor Two", page.inner_text("main"))

        # Recommendations: at least five, each with a reason.
        page.goto(self.url("/recommendations/"))
        page.click("text=Get recommendations")
        page.wait_for_selector(".recs li")
        self.assertGreaterEqual(page.locator(".recs li").count(), 5)
        self.assertIn("Because you liked Squid Game: Severance.", page.inner_text(".recs"))

        # Watch personality: written once on my profile, then shown from the database.
        page.goto(self.url("/people/e2e-new-user/"))
        page.click("text=Write my watch personality")
        page.wait_for_selector(".personality")
        self.assertIn("The Deadline Thriller-Seeker", page.inner_text(".personality"))
        self.assertIn("You rank Squid Game near the top.", page.inner_text(".personality"))  # no Markdown asterisks
        page.reload()
        self.assertIn("Write a new one", page.inner_text("#watch-personality"))

    def test_phone_user_swipes_and_follows_a_friend(self):
        User = get_user_model()
        me = User.objects.create_user("e2e-me", password=PASSWORD)
        friend = User.objects.create_user("e2e-friend", password=PASSWORD)
        titles = [Title.objects.create(name=name) for name in ("Dark", "Ozark", "Lupin")]
        for user in (me, friend):
            for title in titles:
                RankedTitle.objects.create(user=user, title=title)
        record_pick(friend, titles[2].pk, titles[0].pk)  # friend's favourite: Lupin

        page = self.new_page(**self.playwright.devices["iPhone 13"])
        self.log_in(page, "e2e-me")

        # Swipe toward the right card on the ranking screen.
        page.goto(self.url("/rank/"))
        page.wait_for_load_state("load")
        page.evaluate(
            """() => {
                const pair = document.getElementById('pair');
                const touch = (x) => new Touch({identifier: 1, target: pair, clientX: x, clientY: 200});
                pair.dispatchEvent(new TouchEvent('touchstart', {touches: [touch(80)], bubbles: true}));
                pair.dispatchEvent(new TouchEvent('touchend', {changedTouches: [touch(300)], bubbles: true, cancelable: true}));
            }"""
        )
        page.wait_for_function("document.querySelector('.rank-footer').innerText.includes('1 pick so far')")

        # Find the friend, follow them, and see their top titles.
        page.goto(self.url("/people/"))
        page.fill("input[name=q]", "friend")
        page.press("input[name=q]", "Enter")
        page.click("button[aria-label='Follow e2e-friend']")
        self.assertIn("following e2e-friend", page.inner_text(".messages"))
        page.click("a[href='/people/e2e-friend/']")
        self.assertEqual(page.locator(".ranked-list li a").first.inner_text().strip(), "Lupin")
        self.assertIn("1 follower", page.inner_text("main"))
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)

        # Trending opens on the Friends tab now that we follow someone, and names them.
        page.click("text=Trending")
        self.assertEqual(page.locator(".tabs [aria-current=page]").inner_text().strip(), "Friends")
        first = page.locator(".trending-list li").first
        self.assertEqual(first.locator("a").inner_text().strip(), "Lupin")
        self.assertIn("e2e-friend", first.inner_text())

        # No sideways scrolling on a phone.
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)

    def test_ab_page_counts_one_impression_and_one_click(self):
        page = self.new_page()
        path = f"/{team_hash()}"
        page.goto(self.url(path))
        button = page.locator("button#abtest")
        self.assertEqual(button.count(), 1)
        variant = button.inner_text().strip()
        self.assertIn(variant, ("kudos", "thanks"))

        page.reload()
        button.click()
        page.wait_for_load_state()
        button.click()  # a second click doesn't count again
        page.wait_for_load_state()
        self.assertEqual(page.locator("button#abtest").inner_text().strip(), variant)

        stats = json.loads(page.context.request.get(self.url(f"{path}/stats")).text())
        self.assertEqual(stats[variant], {"impressions": 1, "clicks": 1})
        self.assertEqual(stats["preferred"], variant)
        self.assertEqual(Visitor.objects.count(), 1)
