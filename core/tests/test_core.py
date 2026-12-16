import logging
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from core.management.commands.seed import DEMO_PEOPLE
from friends.models import Follow
from library.models import Comparison, RankedTitle, Title, ViewingActivity
from library.ranking import ranked_list

GRADER_ENV = {
    "GRADER_ADMIN_PASSWORD": "test-admin-pw-123",
    "GRADER_MEMBER_PASSWORD": "test-member-pw-456",
}


class SeedCommandTests(TestCase):
    @mock.patch.dict("os.environ", GRADER_ENV)
    def test_creates_grader_accounts(self):
        call_command("seed", stdout=mock.MagicMock())
        User = get_user_model()
        admin = User.objects.get(username="admin@example.com")
        member = User.objects.get(username="member@example.com")
        self.assertTrue(admin.is_superuser and admin.is_staff)
        self.assertFalse(member.is_superuser or member.is_staff)
        self.assertTrue(admin.check_password("test-admin-pw-123"))
        self.assertTrue(member.check_password("test-member-pw-456"))

    @mock.patch.dict("os.environ", GRADER_ENV)
    def test_safe_to_run_twice(self):
        call_command("seed", stdout=mock.MagicMock())
        counts = (Comparison.objects.count(), ViewingActivity.objects.count(), Follow.objects.count())
        call_command("seed", stdout=mock.MagicMock())
        self.assertEqual(get_user_model().objects.count(), 2 + len(DEMO_PEOPLE))
        admin = get_user_model().objects.get(username="admin@example.com")
        self.assertEqual(ViewingActivity.objects.filter(user=admin).count(), 45)
        self.assertEqual(Title.objects.count(), 29)
        self.assertEqual((Comparison.objects.count(), ViewingActivity.objects.count(), Follow.objects.count()), counts)

    @mock.patch.dict("os.environ", GRADER_ENV)
    def test_demo_people_have_rankings_and_cannot_log_in(self):
        call_command("seed", stdout=mock.MagicMock())
        admin = get_user_model().objects.get(username="admin@example.com")
        member = get_user_model().objects.get(username="member@example.com")
        for username in DEMO_PEOPLE:
            person = get_user_model().objects.get(username=username)
            self.assertFalse(person.has_usable_password())
            self.assertGreaterEqual(len(ranked_list(person)), 5)
            self.assertTrue(Follow.objects.filter(follower=admin, followee=person).exists())
        self.assertFalse(Follow.objects.filter(follower=member).exists())

    @mock.patch.dict("os.environ", GRADER_ENV)
    def test_demo_data_for_admin_only(self):
        call_command("seed", stdout=mock.MagicMock())
        admin = get_user_model().objects.get(username="admin@example.com")
        member = get_user_model().objects.get(username="member@example.com")
        self.assertEqual(RankedTitle.objects.filter(user=admin).count(), 29)
        # The member grader starts empty so graders see the first-run flow.
        self.assertFalse(ViewingActivity.objects.filter(user=member).exists())

    @mock.patch.dict("os.environ", GRADER_ENV)
    def test_no_demo_flag(self):
        call_command("seed", "--no-demo", stdout=mock.MagicMock())
        self.assertEqual(ViewingActivity.objects.count(), 0)

    @mock.patch.dict("os.environ", {}, clear=True)
    def test_requires_passwords(self):
        with self.assertRaises(CommandError):
            call_command("seed", stdout=mock.MagicMock())

    @mock.patch.dict("os.environ", GRADER_ENV)
    def test_grader_can_log_in(self):
        call_command("seed", stdout=mock.MagicMock())
        response = self.client.post(
            reverse("login"),
            {"username": "member@example.com", "password": "test-member-pw-456"},
        )
        self.assertRedirects(response, reverse("dashboard"))


class AuthFlowTests(TestCase):
    def test_public_pages(self):
        for name in ("home", "login", "signup"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_dashboard_requires_login(self):
        response = self.client.get(reverse("dashboard"))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('dashboard')}")

    def test_signup_logs_in(self):
        response = self.client.post(
            reverse("signup"),
            {"username": "newuser", "password1": "a-long-unique-pw-9", "password2": "a-long-unique-pw-9"},
        )
        self.assertRedirects(response, reverse("dashboard"))
        self.assertTrue(get_user_model().objects.filter(username="newuser").exists())

    def test_healthz(self):
        self.assertEqual(self.client.get(reverse("healthz")).json(), {"status": "ok"})


class LoggingTests(SimpleTestCase):
    def test_logs_go_to_stdout(self):
        # 12-factor: logs go to stdout. A bare StreamHandler would write to stderr.
        streams = [h.stream for h in logging.getLogger().handlers if isinstance(h, logging.StreamHandler)]
        self.assertTrue(streams)
        self.assertEqual({getattr(stream, "name", None) for stream in streams}, {"<stdout>"})
