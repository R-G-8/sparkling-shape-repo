"""Trending among friends and everyone (#8)."""

import statistics
import time

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from friends.models import Follow
from friends.services import follow
from library.models import RankedTitle, Title
from library.ranking import record_pick
from trending.management.commands.seed_crowd import seed_crowd
from trending.services import TOP_N, trending

PASSWORD = "a-long-unique-pw-9"


def make_user(username, **extra):
    return get_user_model().objects.create_user(username, password=PASSWORD, **extra)


def rank(user, names_best_first):
    titles = [Title.objects.get_or_create(name=name)[0] for name in names_best_first]
    for title in titles:
        RankedTitle.objects.create(user=user, title=title)
    for better, worse in zip(titles, titles[1:], strict=False):
        record_pick(user, better.pk, worse.pk)


def names(result):
    return [item.title.name for item in result]


class TrendingServiceTests(TestCase):
    def setUp(self):
        self.me = make_user("me")
        self.ava, self.ben, self.stranger = make_user("ava"), make_user("ben"), make_user("stranger")
        follow(self.me, self.ava)
        follow(self.me, self.ben)
        rank(self.ava, ["Dark", "Lupin", "Narcos"])
        rank(self.ben, ["Lupin", "Dark", "Ozark"])
        rank(self.stranger, ["Squid Game", "Ozark", "Wednesday"])

    def test_everyone_counts_fans_then_how_high_they_placed(self):
        result = trending()
        # Dark and Lupin: 2 fans each, Lupin placed 2nd+1st, Dark 1st+2nd: tie on points, so by id.
        self.assertEqual(names(result)[:3], ["Dark", "Lupin", "Ozark"])
        self.assertEqual([item.fans for item in result[:3]], [2, 2, 2])
        self.assertEqual([item.place for item in result[:3]], [1, 2, 3])
        self.assertIn("Squid Game", names(result))

    def test_more_fans_beats_higher_placing(self):
        carl = make_user("carl")
        rank(carl, ["Wednesday", "Narcos"])
        rank(make_user("dee"), ["Wednesday", "Narcos"])
        # Wednesday: 3 fans (stranger #3, carl #1, dee #1); Squid Game: 1 fan at #1.
        result = trending()
        self.assertEqual(names(result)[0], "Wednesday")
        self.assertEqual(result[0].fans, 3)

    def test_friends_tab_only_counts_people_i_follow_and_names_them(self):
        result = trending(friends_of=self.me)
        self.assertNotIn("Squid Game", names(result))
        self.assertNotIn("Wednesday", names(result))
        by_name = {item.title.name: item for item in result}
        self.assertEqual(by_name["Dark"].fan_names, ["ava", "ben"])  # ava placed it 1st
        self.assertEqual(by_name["Lupin"].fan_names, ["ben", "ava"])
        self.assertEqual(by_name["Ozark"].fan_names, ["ben"])

    def test_only_each_persons_top_n_counts(self):
        rank(make_user("eve"), [f"Show {i:02d}" for i in range(TOP_N + 5)])
        everyone = names(trending(limit=100))
        self.assertIn(f"Show {TOP_N - 1:02d}", everyone)
        self.assertNotIn(f"Show {TOP_N:02d}", everyone)

    def test_unpicked_titles_and_inactive_users_do_not_count(self):
        title = Title.objects.create(name="Never Picked")
        RankedTitle.objects.create(user=self.ava, title=title)  # imported, never in a pick
        gone = make_user("gone", is_active=False)
        rank(gone, ["Gone Girl", "Lost"])
        self.assertNotIn("Never Picked", names(trending(limit=100)))
        self.assertNotIn("Gone Girl", names(trending(limit=100)))

    def test_nothing_ranked_and_following_nobody(self):
        self.assertEqual(trending(friends_of=make_user("loner")), [])


class TrendingPageTests(TestCase):
    def setUp(self):
        self.me = make_user("me")
        self.client.force_login(self.me)

    def test_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("trending"))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('trending')}")

    def test_everyone_tab_is_the_default_until_you_follow_someone(self):
        ava = make_user("ava")
        rank(ava, ["Dark", "Lupin"])
        response = self.client.get(reverse("trending"))
        self.assertContains(response, 'href="?tab=everyone" aria-current="page"')
        self.assertContains(response, "Dark")
        self.assertContains(response, "In the top 10 of 1 person")
        follow(self.me, ava)
        response = self.client.get(reverse("trending"))
        self.assertContains(response, 'href="?tab=friends" aria-current="page"')

    def test_friends_tab_when_following_nobody_suggests_finding_friends(self):
        rank(make_user("ava"), ["Dark", "Lupin"])
        response = self.client.get(reverse("trending"), {"tab": "friends"})
        self.assertContains(response, "You don't follow anyone yet")
        self.assertNotContains(response, "Dark")

    def test_friends_tab_lists_friends_titles_with_their_names(self):
        ava = make_user("ava")
        rank(ava, ["Dark", "Lupin"])
        follow(self.me, ava)
        response = self.client.get(reverse("trending"), {"tab": "friends"})
        self.assertContains(response, "In the top 10 of ava")
        self.assertContains(response, reverse("title_detail", args=[Title.objects.get(name="Dark").pk]))

    def test_nav_links_to_trending(self):
        self.assertContains(self.client.get(reverse("dashboard")), f'href="{reverse("trending")}"')


class TrendingAtScaleTests(TestCase):
    """The acceptance criterion: under a second with 1,000 users of seed data."""

    @classmethod
    def setUpTestData(cls):
        seed_crowd(1000)
        cls.me = make_user("me")
        User = get_user_model()
        for user in User.objects.filter(username__startswith="crowd-")[:500]:
            follow(cls.me, user)
        analyze(User, RankedTitle, Follow)

    def test_seed_crowd_is_idempotent(self):
        self.assertEqual(get_user_model().objects.filter(username__startswith="crowd-").count(), 1000)
        self.assertEqual(seed_crowd(1000), 0)

    def test_both_tabs_load_in_under_a_second_with_a_fixed_number_of_queries(self):
        self.client.force_login(self.me)
        for tab, expected_queries in (("everyone", 3), ("friends", 4)):
            friends_of = self.me if tab == "friends" else None
            with self.subTest(tab=tab):
                # The query count is exact: one query per user would show up here at once.
                with CaptureQueriesContext(connection) as queries:
                    result = trending(friends_of=friends_of)
                self.assertEqual(len(queries), expected_queries)
                self.assertEqual(len(result), 20)

                query = median_seconds(lambda f=friends_of: trending(friends_of=f))
                page = median_seconds(lambda t=tab: self.client.get(reverse("trending"), {"tab": t}))
                self.assertLess(query, 1.0)
                self.assertLess(page, 1.0)


def analyze(*models):
    """Refresh Postgres's planner statistics for these tables, as autovacuum would.

    On a real database autovacuum re-analyzes a table once enough committed rows
    change. Test data is never committed, so autovacuum can't see it: if it last
    analyzed a table after earlier tests rolled back, the planner believes the
    table is empty. On 9 Dec that made CI join every ranking to every user (about
    11 million comparisons): the Everyone query took 1.22 s and, on another run,
    1.93 s, against about 10 ms. Faking those statistics locally reproduces it
    (1.03 s), and ANALYZE after seeding brings it back to 9 ms.
    """
    with connection.cursor() as cursor:
        for model in models:
            cursor.execute(f"ANALYZE {connection.ops.quote_name(model._meta.db_table)}")


def median_seconds(call, runs=5):
    """Median time of `runs` calls, after one untimed warm-up call, so one slow
    moment on a shared CI runner can't fail the test but a slow page still does."""
    call()
    times = []
    for _ in range(runs):
        start = time.perf_counter()
        call()
        times.append(time.perf_counter() - start)
    return statistics.median(times)
