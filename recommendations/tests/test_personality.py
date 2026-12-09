"""The watch personality (#9). The LLM is always mocked: no test calls OpenRouter."""

import json
from datetime import date
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from library.importers import import_viewing_history
from library.models import RankedTitle
from library.ranking import record_pick
from recommendations import openrouter
from recommendations.models import RecommendationAttempt, WatchPersonality
from recommendations.personality import (
    MAX_DESCRIPTION_LENGTH,
    MAX_LABEL_LENGTH,
    PersonalityError,
    build_messages,
    generate_personality,
    parse_personality,
)
from recommendations.services import generate_recommendations

HISTORY = [
    ("Squid Game: Season 1: Red Light, Green Light", date(2021, 9, 17)),
    ("Squid Game: Season 1: Hell", date(2021, 9, 18)),
    ("The Irishman", date(2019, 11, 29)),
    ("Dark: Season 1: Secrets", date(2020, 1, 1)),
]

CHAT = "recommendations.personality.openrouter.chat_completion"


def llm_reply(label="The Midnight Slow-Burner", description="You love Squid Game and Dark: tension, twists, no sleep."):
    return json.dumps({"label": label, "description": description}), "test/model"


class ParsingTests(TestCase):
    def test_parses_plain_and_fenced_json(self):
        body, _ = llm_reply()
        for content in [body, f"```json\n{body}\n```"]:
            self.assertEqual(parse_personality(content)["label"], "The Midnight Slow-Burner")

    def test_rejects_non_json_and_missing_fields(self):
        for content in ["Sorry, I can't help", "{not json}", "[1, 2]", json.dumps({"label": "The X"}), json.dumps({"label": " ", "description": "Y"})]:
            with self.assertRaises(ValueError, msg=content):
                parse_personality(content)

    def test_cleans_and_trims(self):
        content = json.dumps({"label": '"The   Binger"', "description": "Line one.\nLine two. " + "x" * 900})
        parsed = parse_personality(content)
        self.assertEqual(parsed["label"], "The Binger")
        self.assertTrue(parsed["description"].startswith("Line one. Line two."))
        self.assertLessEqual(len(parsed["description"]), MAX_DESCRIPTION_LENGTH)
        long_label = parse_personality(json.dumps({"label": "The " + "Very " * 40, "description": "Fine."}))["label"]
        self.assertLessEqual(len(long_label), MAX_LABEL_LENGTH)

    def test_removes_markdown_but_keeps_asterisks_inside_titles(self):
        # Seen on staging with the real model: "stories that make you *think*" showed the asterisks.
        content = json.dumps(
            {
                "label": "**The Overthinker**",
                "description": "You like films that make you *think* and _feel_. Don't F**k with Cats? `Obviously`.",
            }
        )
        parsed = parse_personality(content)
        self.assertEqual(parsed["label"], "The Overthinker")
        self.assertEqual(parsed["description"], "You like films that make you think and feel. Don't F**k with Cats? Obviously.")

    def test_a_long_description_keeps_whole_sentences(self):
        first = "You rank Dark above everything, so you clearly enjoy a puzzle. "
        second = "Squid Game and The Irishman say you like high stakes and long games. "
        third = "And " + "really " * 80 + "long."
        parsed = parse_personality(json.dumps({"label": "The Puzzler", "description": first + second + third}))
        self.assertEqual(parsed["description"], (first + second).strip())
        self.assertFalse(parsed["description"].endswith("…"))

    def test_prompt_uses_the_titles(self):
        ranked = build_messages(["Squid Game", "Dark"], 2)
        self.assertIn("Squid Game", ranked[-1]["content"])
        self.assertIn("head-to-head", ranked[-1]["content"])
        self.assertIn("most", build_messages(["Squid Game"], 0)[-1]["content"])


@override_settings(OPENROUTER_API_KEY="test-key", RECOMMENDATIONS_DAILY_LIMIT=3)
class GenerateTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("u", password="a-long-unique-pw-9")
        import_viewing_history(self.user, HISTORY)
        squid, irishman = (RankedTitle.objects.get(user=self.user, title__name=n) for n in ("Squid Game", "The Irishman"))
        record_pick(self.user, squid.title_id, irishman.title_id)

    @mock.patch(CHAT)
    def test_generates_on_the_server_from_top_titles_and_saves(self, chat):
        chat.return_value = llm_reply()
        personality = generate_personality(self.user)
        self.assertEqual(personality.label, "The Midnight Slow-Burner")
        self.assertEqual(personality.model, "test/model")
        self.assertEqual(personality.based_on[0], "Squid Game")  # top-ranked first
        self.assertIn("Squid Game", chat.call_args.args[0][-1]["content"])
        self.assertEqual(chat.call_args.kwargs["response_format"]["type"], "json_schema")
        attempt = RecommendationAttempt.objects.get()
        self.assertEqual((attempt.feature, attempt.succeeded), ("personality", True))

    @mock.patch(CHAT)
    def test_writing_a_new_one_replaces_the_old(self, chat):
        chat.return_value = llm_reply()
        first = generate_personality(self.user)
        chat.return_value = llm_reply(label="The Plot-Twist Detective")
        second = generate_personality(self.user)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(WatchPersonality.objects.get().label, "The Plot-Twist Detective")
        self.assertGreaterEqual(second.created_at, first.created_at)

    @mock.patch(CHAT)
    def test_failures_are_friendly_and_save_nothing(self, chat):
        for failure in [openrouter.LLMError("HTTP 502"), None]:
            chat.side_effect = failure
            chat.return_value = ("I can't do that", "m")
            with self.assertRaises(PersonalityError) as ctx:
                generate_personality(self.user)
            self.assertIn("try again", str(ctx.exception))
        self.assertFalse(WatchPersonality.objects.exists())
        self.assertEqual(RecommendationAttempt.objects.filter(feature="personality", succeeded=False).count(), 2)

    @mock.patch(CHAT)
    def test_shares_the_daily_limit_with_recommendations(self, chat):
        chat.return_value = llm_reply()
        generate_personality(self.user)
        with mock.patch("recommendations.services.openrouter.chat_completion", side_effect=openrouter.LLMError("x")):
            for _ in range(2):
                with self.assertRaises(Exception):  # noqa: B017 - only the budget matters here
                    generate_recommendations(self.user)
        with self.assertRaises(PersonalityError) as ctx:
            generate_personality(self.user)
        self.assertIn("3 times", str(ctx.exception))
        self.assertEqual(chat.call_count, 1)

    @mock.patch(CHAT)
    def test_too_little_history_means_no_llm_call(self, chat):
        empty = get_user_model().objects.create_user("empty")
        import_viewing_history(empty, HISTORY[2:3])
        with self.assertRaises(PersonalityError) as ctx:
            generate_personality(empty)
        self.assertIn("at least 3", str(ctx.exception))
        chat.assert_not_called()
        self.assertFalse(RecommendationAttempt.objects.exists())

    @override_settings(OPENROUTER_API_KEY="")
    @mock.patch(CHAT)
    def test_missing_key_is_friendly(self, chat):
        with self.assertRaises(PersonalityError) as ctx:
            generate_personality(self.user)
        self.assertIn("switched on yet", str(ctx.exception))
        chat.assert_not_called()


@override_settings(OPENROUTER_API_KEY="test-key")
class ViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("me", password="a-long-unique-pw-9")
        self.friend = get_user_model().objects.create_user("friend", password="a-long-unique-pw-9")
        import_viewing_history(self.user, HISTORY)
        self.client.force_login(self.user)
        self.url = reverse("watch_personality")
        self.my_profile = reverse("profile", args=["me"])

    def test_requires_login_and_post(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.client.logout()
        self.assertRedirects(self.client.post(self.url), f"{reverse('login')}?next={self.url}")

    def test_my_profile_offers_to_write_one(self):
        response = self.client.get(self.my_profile)
        self.assertContains(response, "Write my watch personality")
        self.assertContains(response, f'action="{self.url}"')

    @mock.patch(CHAT)
    def test_generate_then_shown_without_calling_again(self, chat):
        chat.return_value = llm_reply()
        response = self.client.post(self.url, follow=True)
        self.assertRedirects(response, self.my_profile)
        self.assertContains(response, "The Midnight Slow-Burner")
        self.assertContains(response, "Write a new one")
        self.assertEqual(chat.call_count, 1)

        # Stored: later views, mine and a friend's, read it from the database.
        for _ in range(3):
            self.assertContains(self.client.get(self.my_profile), "The Midnight Slow-Burner")
        self.client.force_login(self.friend)
        response = self.client.get(self.my_profile)
        self.assertContains(response, "The Midnight Slow-Burner")
        self.assertContains(response, "You love Squid Game and Dark")
        self.assertNotContains(response, "Write a new one")  # only the owner can rewrite it
        self.assertEqual(chat.call_count, 1)

    def test_friends_see_no_section_before_one_exists(self):
        self.client.force_login(self.friend)
        self.assertNotContains(self.client.get(self.my_profile), "Watch personality")

    @mock.patch(CHAT, side_effect=openrouter.LLMError("boom"))
    def test_failure_shows_friendly_message_not_a_crash(self, chat):
        response = self.client.post(self.url, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "We couldn&#x27;t write your watch personality right now")
