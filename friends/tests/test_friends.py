"""Follow friends (#7): search by username, follow and unfollow, see a friend's top titles."""

from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse

from friends.models import Follow
from friends.services import follow, search_users, unfollow
from library.models import RankedTitle, Title
from library.ranking import record_pick

PASSWORD = "a-long-unique-pw-9"


def make_user(username, **extra):
    return get_user_model().objects.create_user(username, password=PASSWORD, **extra)


def rank(user, names_best_first):
    titles = [Title.objects.get_or_create(name=name)[0] for name in names_best_first]
    for title in titles:
        RankedTitle.objects.create(user=user, title=title)
    for better, worse in zip(titles, titles[1:], strict=False):
        record_pick(user, better.pk, worse.pk)


class SearchTests(TestCase):
    def setUp(self):
        self.me = make_user("me")
        for name in ("sam", "samantha", "isam", "bob"):
            make_user(name)
        make_user("sam-gone", is_active=False)

    def test_search_by_username_closest_first(self):
        names = [u.username for u in search_users(self.me, "SAM")]
        self.assertEqual(names, ["sam", "samantha", "isam"])  # exact, then prefix, then contains

    def test_search_excludes_me_and_needs_two_characters(self):
        self.assertEqual(search_users(self.me, "me"), [])
        self.assertEqual(search_users(self.me, "s"), [])
        self.assertEqual(search_users(self.me, "  "), [])


class FollowServiceTests(TestCase):
    def setUp(self):
        self.me, self.friend = make_user("me"), make_user("friend")

    def test_follow_is_idempotent_and_unfollow_removes_it(self):
        self.assertTrue(follow(self.me, self.friend))
        self.assertFalse(follow(self.me, self.friend))
        self.assertEqual(Follow.objects.count(), 1)
        self.assertFalse(Follow.objects.filter(follower=self.friend).exists())  # one way
        self.assertTrue(unfollow(self.me, self.friend))
        self.assertFalse(unfollow(self.me, self.friend))
        self.assertEqual(Follow.objects.count(), 0)

    def test_cannot_follow_yourself(self):
        self.assertFalse(follow(self.me, self.me))
        with self.assertRaises(IntegrityError):
            Follow.objects.create(follower=self.me, followee=self.me)


class ViewTests(TestCase):
    def setUp(self):
        self.me, self.friend = make_user("me"), make_user("friend")
        self.client.force_login(self.me)

    def test_people_page_searches_and_lists_who_i_follow(self):
        response = self.client.get(reverse("people"), {"q": "fri"})
        self.assertContains(response, reverse("profile", args=["friend"]))
        self.assertContains(response, 'aria-label="Follow friend"')
        self.assertContains(response, "following anyone yet")

        follow(self.me, self.friend)
        response = self.client.get(reverse("people"))
        self.assertContains(response, 'aria-label="Unfollow friend"')

    def test_follow_and_unfollow_buttons(self):
        response = self.client.post(reverse("follow", args=["friend"]), {"next": "/people/?q=fri"})
        self.assertRedirects(response, "/people/?q=fri")
        self.assertTrue(Follow.objects.filter(follower=self.me, followee=self.friend).exists())

        response = self.client.post(reverse("unfollow", args=["friend"]))
        self.assertRedirects(response, reverse("profile", args=["friend"]))
        self.assertFalse(Follow.objects.exists())

    def test_follow_ignores_offsite_next(self):
        response = self.client.post(reverse("follow", args=["friend"]), {"next": "https://evil.example/"})
        self.assertRedirects(response, reverse("profile", args=["friend"]))

    def test_follow_needs_post_and_login(self):
        self.assertEqual(self.client.get(reverse("follow", args=["friend"])).status_code, 405)
        self.client.post(reverse("follow", args=["me"]))
        self.assertFalse(Follow.objects.exists())
        self.client.logout()
        self.assertEqual(self.client.post(reverse("follow", args=["friend"])).status_code, 302)
        self.assertFalse(Follow.objects.exists())

    def test_profile_shows_top_ranked_titles_in_order(self):
        rank(self.friend, ["Dark", "Squid Game", "Ozark"])
        follow(self.me, self.friend)
        response = self.client.get(reverse("profile", args=["friend"]))
        self.assertContains(response, "1 follower")
        self.assertContains(response, 'aria-label="Unfollow friend"')
        content = response.content.decode()
        self.assertLess(content.index("Dark"), content.index("Squid Game"))
        self.assertLess(content.index("Squid Game"), content.index("Ozark"))

    def test_profile_with_no_rankings_and_my_own_profile(self):
        self.assertContains(self.client.get(reverse("profile", args=["friend"])), "friend hasn't ranked anything")
        response = self.client.get(reverse("profile", args=["me"]))
        self.assertContains(response, "This is you")
        self.assertNotContains(response, 'aria-label="Follow me"')
        # Profiles are open to every signed-in user, not just followers, and the page says so.
        self.assertContains(response, "Anyone signed in can see your top-ranked titles")
        self.assertNotContains(response, "Friends see")

    def test_usernames_with_email_characters_work(self):
        make_user("member@example.com")
        response = self.client.get(reverse("profile", args=["member@example.com"]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(reverse("profile", args=["nobody"])).status_code, 404)
