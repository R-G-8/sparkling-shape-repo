"""Title details from TMDB (#5). TMDB is always mocked; tests never call it."""

import io
import json
import urllib.error
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from friends.views import TOP_TITLES
from library import tmdb
from library.details import BACKOFF_KEY, details_for
from library.models import RankedTitle, Title, TitleDetails
from library.ranking import PUBLIC_TOP
from trending.services import TOP_N

SEARCH = {
    "results": [
        {"media_type": "person", "id": 1, "name": "Squid Game Fan"},
        {
            "media_type": "tv",
            "id": 93405,
            "name": "Squid Game",
            "original_name": "오징어 게임",
            "first_air_date": "2021-09-17",
            "overview": "Hundreds of cash-strapped players accept a strange invitation.",
            "poster_path": "/squid.jpg",
            "popularity": 300,
        },
    ]
}
CREDITS = {"cast": [{"name": "Lee Jung-jae", "order": 0}, {"name": "Park Hae-soo", "order": 1}]}
LOOKUP = {
    "tmdb_id": 93405,
    "media_type": "tv",
    "tmdb_name": "Squid Game",
    "year": 2021,
    "overview": "Hundreds of cash-strapped players accept a strange invitation.",
    "poster_path": "/squid.jpg",
    "cast": ["Lee Jung-jae", "Park Hae-soo"],
}


def fake_get(path, params=None):
    return SEARCH if path == "/search/multi" else CREDITS


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class ClientTests(TestCase):
    @override_settings(TMDB_API_KEY="v3key")
    @mock.patch("library.tmdb.urllib.request.urlopen")
    def test_v3_key_goes_in_the_query(self, urlopen):
        urlopen.return_value = FakeResponse(json.dumps({"results": []}).encode())
        tmdb._get("/search/multi", {"query": "Dark"})
        request = urlopen.call_args.args[0]
        self.assertIn("api_key=v3key", request.full_url)
        self.assertIn("query=Dark", request.full_url)
        self.assertIsNone(request.get_header("Authorization"))

    @override_settings(TMDB_API_KEY="eyJtoken")
    @mock.patch("library.tmdb.urllib.request.urlopen")
    def test_v4_token_goes_in_the_header(self, urlopen):
        urlopen.return_value = FakeResponse(b"{}")
        tmdb._get("/search/multi", {"query": "Dark"})
        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer eyJtoken")
        self.assertNotIn("eyJtoken", request.full_url)

    @override_settings(TMDB_API_KEY="v3key")
    @mock.patch("library.tmdb.urllib.request.urlopen")
    def test_failures_become_tmdb_errors_without_the_key(self, urlopen):
        failures = [
            urllib.error.HTTPError("u", 401, "Unauthorized", {}, io.BytesIO(b"")),
            urllib.error.URLError("no route"),
            TimeoutError("slow"),
        ]
        for failure in failures:
            urlopen.side_effect = failure
            with self.assertRaises(tmdb.TMDBError) as ctx:
                tmdb._get("/search/multi")
            self.assertNotIn("v3key", str(ctx.exception))
        urlopen.side_effect = None
        urlopen.return_value = FakeResponse(b"<html>")
        with self.assertRaises(tmdb.TMDBError):
            tmdb._get("/search/multi")

    @override_settings(TMDB_API_KEY="")
    def test_not_configured(self):
        with self.assertRaises(tmdb.TMDBNotConfigured):
            tmdb._get("/search/multi")

    def test_best_match_prefers_exact_name_then_popularity(self):
        results = [
            {"media_type": "person", "name": "The Office"},
            {"media_type": "tv", "id": 1, "name": "The Office Mix", "popularity": 900},
            {"media_type": "tv", "id": 2, "name": "The Office", "popularity": 10},
            {"media_type": "tv", "id": 3, "name": "The Office", "popularity": 50},
        ]
        self.assertEqual(tmdb.best_match("the office", results)["id"], 3)
        self.assertEqual(tmdb.best_match("Office Thing", results)["id"], 1)  # no exact match: TMDB's order
        self.assertIsNone(tmdb.best_match("x", [{"media_type": "person"}]))

    def test_best_match_works_for_names_in_any_script(self):
        results = [
            {"media_type": "movie", "id": 1, "title": "Blockbuster", "popularity": 900},
            {"media_type": "tv", "id": 2, "name": "Squid Game", "original_name": "오징어 게임", "popularity": 300},
        ]
        # Used to become "" and match every result, so the most popular one won.
        self.assertEqual(tmdb.best_match("오징어 게임", results)["id"], 2)
        # A name with no letters or digits matches nothing exactly: TMDB's order decides.
        self.assertEqual(tmdb.best_match("!!!", list(reversed(results)))["id"], 2)
        # Accents don't matter ("Élite" used to become "lite").
        elite = [
            {"media_type": "tv", "id": 3, "name": "Elite", "original_name": "Élite", "popularity": 20},
            {"media_type": "movie", "id": 4, "title": "Lite", "popularity": 500},
        ]
        self.assertEqual(tmdb.best_match("Élite", elite)["id"], 3)

    @mock.patch("library.tmdb._get", side_effect=fake_get)
    def test_lookup(self, get):
        self.assertEqual(tmdb.lookup("Squid Game"), LOOKUP)
        self.assertEqual(get.call_args_list[1].args[0], "/tv/93405/credits")

    @mock.patch("library.tmdb._get", return_value={"results": []})
    def test_lookup_without_match(self, get):
        self.assertIsNone(tmdb.lookup("My Home Video"))
        self.assertEqual(get.call_count, 1)


@override_settings(TMDB_API_KEY="test-key")
class CacheTests(TestCase):
    def setUp(self):
        cache.delete(BACKOFF_KEY)
        self.title = Title.objects.create(name="Squid Game")

    @mock.patch("library.details.tmdb.lookup", return_value=LOOKUP)
    def test_found_details_are_cached(self, lookup):
        first = details_for(self.title)
        second = details_for(self.title)
        self.assertEqual(lookup.call_count, 1)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(second.cast, ["Lee Jung-jae", "Park Hae-soo"])
        self.assertEqual(second.poster_url, "https://image.tmdb.org/t/p/w342/squid.jpg")

    @mock.patch("library.details.tmdb.lookup", return_value=None)
    def test_no_match_is_cached_too(self, lookup):
        self.assertIsNone(details_for(self.title))
        self.assertIsNone(details_for(self.title))
        self.assertEqual(lookup.call_count, 1)
        self.assertEqual(TitleDetails.objects.get().status, TitleDetails.NOT_FOUND)

    @mock.patch("library.details.tmdb.lookup", return_value=LOOKUP)
    def test_stale_details_are_refreshed(self, lookup):
        details_for(self.title)
        TitleDetails.objects.update(fetched_at=timezone.now() - timedelta(days=31), overview="old")
        self.assertEqual(details_for(self.title).overview, LOOKUP["overview"])
        self.assertEqual(lookup.call_count, 2)

    @mock.patch("library.details.tmdb.lookup", side_effect=tmdb.TMDBError("down"))
    def test_outage_shows_name_only_and_backs_off(self, lookup):
        self.assertIsNone(details_for(self.title))
        other = Title.objects.create(name="Dark")
        self.assertIsNone(details_for(other))
        self.assertEqual(lookup.call_count, 1)  # backing off: no second call
        self.assertFalse(TitleDetails.objects.exists())  # errors are never cached

    def test_outage_keeps_stale_details(self):
        with mock.patch("library.details.tmdb.lookup", return_value=LOOKUP):
            details_for(self.title)
        TitleDetails.objects.update(fetched_at=timezone.now() - timedelta(days=31))
        with mock.patch("library.details.tmdb.lookup", side_effect=tmdb.TMDBError("down")):
            self.assertEqual(details_for(self.title).tmdb_id, 93405)

    @override_settings(TMDB_API_KEY="")
    @mock.patch("library.details.tmdb.lookup")
    def test_not_configured_shows_name_only(self, lookup):
        self.assertIsNone(details_for(self.title))
        lookup.assert_not_called()


@override_settings(TMDB_API_KEY="test-key")
class ViewTests(TestCase):
    def setUp(self):
        cache.delete(BACKOFF_KEY)
        self.user = get_user_model().objects.create_user("viewer", password="a-long-unique-pw-9")
        self.client.force_login(self.user)
        self.squid = Title.objects.create(name="Squid Game")
        self.dark = Title.objects.create(name="Dark")
        for title in (self.squid, self.dark):
            RankedTitle.objects.create(user=self.user, title=title)

    @mock.patch("library.details.tmdb.lookup", side_effect=lambda name: LOOKUP if name == "Squid Game" else None)
    def test_rank_page_shows_posters_when_known(self, lookup):
        response = self.client.get(reverse("rank"))
        self.assertContains(response, "https://image.tmdb.org/t/p/w342/squid.jpg")
        self.assertContains(response, "2021 · Series")
        self.assertContains(response, "Dark")  # no match: name only
        self.assertContains(response, reverse("title_detail", args=[self.squid.pk]))

    @mock.patch("library.details.tmdb.lookup", return_value=LOOKUP)
    def test_title_page(self, lookup):
        response = self.client.get(reverse("title_detail", args=[self.squid.pk]))
        self.assertContains(response, "Hundreds of cash-strapped players")
        self.assertContains(response, "Lee Jung-jae, Park Hae-soo")
        self.assertContains(response, "not endorsed or certified by TMDB")
        self.assertContains(response, "Not ranked yet")

    @mock.patch("library.details.tmdb.lookup", side_effect=tmdb.TMDBError("down"))
    def test_pages_work_when_tmdb_is_down(self, lookup):
        response = self.client.get(reverse("title_detail", args=[self.squid.pk]))
        self.assertContains(response, "Squid Game")
        self.assertContains(response, "have details for this title right now")
        self.assertEqual(self.client.get(reverse("rank")).status_code, 200)

    @mock.patch("library.details.tmdb.lookup", return_value=None)
    def test_title_page_only_for_your_titles_or_someones_top_10(self, lookup):
        other = get_user_model().objects.create_user("other", password="a-long-unique-pw-9")
        titles = [Title.objects.create(name=f"Other {i:02}") for i in range(12)]
        # `other` ranked eleven titles, best first; the twelfth is imported but never picked.
        for i, title in enumerate(titles[:11]):
            RankedTitle.objects.create(user=other, title=title, rating=1100 - i, wins=1)
        RankedTitle.objects.create(user=other, title=titles[11])

        def status(title):
            return self.client.get(reverse("title_detail", args=[title.pk])).status_code

        self.assertEqual(status(self.squid), 200)  # in my own history
        self.assertEqual(status(titles[0]), 200)  # other's #1, shown on their profile
        self.assertEqual(status(titles[9]), 200)  # other's #10
        self.assertEqual(status(titles[10]), 404)  # other's #11: on no public page
        self.assertEqual(status(titles[11]), 404)  # imported, never ranked
        other.is_active = False
        other.save()
        self.assertEqual(status(titles[0]), 404)  # inactive users have no profile

    def test_public_top_matches_profiles_and_trending(self):
        self.assertEqual(PUBLIC_TOP, TOP_TITLES)
        self.assertEqual(PUBLIC_TOP, TOP_N)

    def test_title_page_needs_login_and_a_real_title(self):
        self.assertEqual(self.client.get(reverse("title_detail", args=[9999])).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("title_detail", args=[self.squid.pk])).status_code, 302)
