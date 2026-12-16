"""The evaluation harness, with the LLM mocked: these check the checks, not the model."""

import json
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings

from recommendations import openrouter
from recommendations.evals import personality
from recommendations.evals.runner import load_cases, names_title, run_case, run_suite
from recommendations.services import ASK_FOR

CASE = {
    "id": "spanish",
    "favourites": ["Money Heist", "Élite", "Narcos"],
    "ranked": True,
    "must_not_include": ["La Casa de Papel"],
}
GOOD_TITLES = ["Sky Rojo", "Berlin", "The Head", "Toy Boy", "Gran Hotel", "Velvet", "Vis a Vis", "Control Z", "Club de Cuervos", "Dark Desire"]


def reply(titles, reason="Like Money Heist, it is a tense Spanish thriller."):
    items = [{"title": t, "year": 2020, "kind": "series", "reason": reason} for t in titles]
    return lambda messages, response_format=None: (json.dumps({"recommendations": items}), "test/model")


class ScoringTests(SimpleTestCase):
    def test_good_reply_passes_every_check(self):
        result = run_case(CASE, chat=reply(GOOD_TITLES))
        self.assertTrue(result.passed, result.failures())
        self.assertEqual(result.model, "test/model")

    def test_uses_the_production_prompt_and_schema(self):
        chat = mock.Mock(side_effect=reply(GOOD_TITLES))
        run_case(CASE, chat=chat)
        messages = chat.call_args.args[0]
        self.assertIn("Money Heist", messages[-1]["content"])
        self.assertIn("head-to-head", messages[-1]["content"])  # ranked case
        self.assertEqual(chat.call_args.kwargs["response_format"]["type"], "json_schema")

    def test_flags_watched_titles_seasons_and_accents(self):
        titles = ["Money Heist: Season 5", "Elite", "La Casa de Papel"] + GOOD_TITLES[:7]
        result = run_case(CASE, chat=reply(titles))
        self.assertFalse(result.checks["no_watched_titles"][0])
        self.assertIn("Money Heist: Season 5", result.checks["no_watched_titles"][1])
        self.assertIn("Elite", result.checks["no_watched_titles"][1])
        self.assertFalse(result.checks["no_alternate_titles"][0])
        self.assertTrue(result.checks["enough_after_cleaning"][0])  # 7 usable left

    def test_flags_short_replies_long_reasons_and_vague_reasons(self):
        result = run_case(CASE, chat=reply(GOOD_TITLES[:4], reason="word " * 30))
        failed = {name for name, (ok, _) in result.checks.items() if not ok}
        self.assertEqual(failed, {"asked_for_count", "enough_after_cleaning", "short_reasons", "reasons_name_a_favourite"})

    def test_naming_a_favourite_means_the_whole_title(self):
        # Part of a word, a common word, or a title missing its "The" doesn't count.
        for text, title, named in [
            ("A sweeping romance.", "Roma", False),
            ("Like Roma, it is quiet and personal.", "Roma", True),
            ("Another office comedy.", "The Office", False),
            ("If you loved the Office, try this.", "The Office", True),
            ("A kingdom in peril.", "Kingdom", False),
            ("Kingdom fans will like the zombies.", "Kingdom", True),
            ("Set at an elite school.", "Élite", False),
            ("Like Elite, set at a private school.", "Élite", True),
            ("Fans of 오징어 게임 will love it.", "오징어 게임", True),
            ("Don't F**k with Cats fans will binge it.", "Don't F**k with Cats", True),
        ]:
            with self.subTest(text=text, title=title):
                self.assertEqual(names_title(text, title), named)

    def test_common_words_dont_count_as_naming_a_favourite(self):
        case = {**CASE, "favourites": ["Roma", "The Office", "Kingdom"]}
        vague = "A sweeping romance, an office comedy and a kingdom in peril."
        result = run_case(case, chat=reply(GOOD_TITLES, reason=vague))
        self.assertFalse(result.checks["reasons_name_a_favourite"][0])
        self.assertEqual(result.checks["reasons_name_a_favourite"][1], "0/10 reasons name a favourite")

    def test_flags_duplicates(self):
        result = run_case(CASE, chat=reply(GOOD_TITLES + ["sky rojo"]))
        self.assertFalse(result.checks["no_duplicates"][0])

    def test_bad_json_and_llm_errors_fail_the_case(self):
        result = run_case(CASE, chat=lambda m, response_format=None: ("Sorry, I can't.", "m"))
        self.assertFalse(result.passed)
        self.assertIn("valid JSON", result.error)

        def broken(messages, response_format=None):
            raise openrouter.LLMError("HTTP 502")

        result = run_case(CASE, chat=broken)
        self.assertIn("HTTP 502", result.failures()[0])

    def test_suite_pass_rate(self):
        flaky = iter([reply(GOOD_TITLES), reply(GOOD_TITLES[:2])] * 2)
        results, rate = run_suite([CASE], repeat=4, chat=lambda m, response_format=None: next(flaky)(m))
        self.assertEqual(len(results), 4)
        self.assertEqual(rate, 0.5)


class CaseFileTests(SimpleTestCase):
    def test_cases_are_well_formed(self):
        cases = load_cases()
        self.assertGreaterEqual(len(cases), 8)
        for case in cases:
            self.assertGreaterEqual(len(case["favourites"]), 3, case["id"])
            self.assertIsInstance(case["ranked"], bool)
            self.assertIsInstance(case.get("must_not_include", []), list)
        self.assertTrue(any(not case["ranked"] for case in cases))  # the unranked prompt is covered too
        self.assertLessEqual(ASK_FOR, 10)


class CommandTests(SimpleTestCase):
    @override_settings(OPENROUTER_API_KEY="")
    def test_needs_a_key(self):
        with self.assertRaises(CommandError):
            call_command("eval_recommendations", stdout=StringIO())

    @override_settings(OPENROUTER_API_KEY="k")
    @mock.patch("recommendations.evals.runner.openrouter.chat_completion", side_effect=reply(GOOD_TITLES))
    def test_passes_and_writes_json(self, chat):
        out = StringIO()
        with mock.patch("builtins.open", mock.mock_open()) as opened:
            call_command("eval_recommendations", "--case", "spanish-language", "--json", "out.json", stdout=out)
        self.assertIn("1/1 runs passed", out.getvalue())
        written = "".join(call.args[0] for call in opened().write.call_args_list)
        self.assertEqual(json.loads(written)["results"][0]["case"], "spanish-language")

    @override_settings(OPENROUTER_API_KEY="k")
    @mock.patch("recommendations.evals.runner.openrouter.chat_completion", side_effect=reply(GOOD_TITLES[:2]))
    def test_fails_below_the_pass_rate(self, chat):
        with self.assertRaises(CommandError) as ctx:
            call_command("eval_recommendations", "--case", "anime", stdout=StringIO())
        self.assertIn("0/1 runs passed", str(ctx.exception))

    @override_settings(OPENROUTER_API_KEY="k")
    def test_unknown_case(self):
        with self.assertRaises(CommandError):
            call_command("eval_recommendations", "--case", "nope", stdout=StringIO())


GOOD_PERSONALITY = {
    "label": "The Heist Romantic",
    "description": (
        "You like your crime stylish and your plans airtight, which is why Money Heist and Élite top your list. "
        "Narcos tells us you'll sit through any amount of danger for a great character."
    ),
}


def personality_reply(**fields):
    content = json.dumps({**GOOD_PERSONALITY, **fields})
    return lambda messages, response_format=None, max_tokens=None: (content, "test/model")


class PersonalityScoringTests(SimpleTestCase):
    def failed(self, **fields):
        result = personality.run_case(CASE, chat=personality_reply(**fields))
        return {name for name, (ok, _) in result.checks.items() if not ok}

    def test_good_reply_passes_every_check(self):
        result = personality.run_case(CASE, chat=personality_reply())
        self.assertTrue(result.passed, result.failures())

    def test_uses_the_production_prompt_schema_and_token_cap(self):
        chat = mock.Mock(return_value=(json.dumps(GOOD_PERSONALITY), "m"))
        personality.run_case(CASE, chat=chat)
        messages = chat.call_args.args[0]
        self.assertIn("Money Heist", messages[-1]["content"])
        self.assertEqual(chat.call_args.kwargs["response_format"]["json_schema"]["name"], "watch_personality")
        self.assertEqual(chat.call_args.kwargs["max_tokens"], personality.MAX_TOKENS)

    def test_flags_label_shape(self):
        self.assertEqual(self.failed(label="Heist Romantic"), {"label_shape"})  # no "The"
        self.assertEqual(self.failed(label="The One Who Loves Every Heist Ever"), {"label_shape"})

    def test_flags_markdown_but_not_asterisks_inside_a_title(self):
        bold = GOOD_PERSONALITY["description"].replace("airtight", "*airtight*")
        self.assertEqual(self.failed(description=bold), {"plain_text"})
        cats = GOOD_PERSONALITY["description"].replace("Narcos", "Don't F**k with Cats, like Narcos,")
        self.assertNotIn("plain_text", self.failed(description=cats))

    def test_flags_too_long_too_many_sentences_and_too_few_favourites(self):
        long = GOOD_PERSONALITY["description"] + " More." * 4 + " x" * 200
        self.assertEqual(self.failed(description=long), {"fits_without_cutting", "two_or_three_sentences"})
        one_title = "You love Money Heist. Plans, masks and a great getaway are your thing."
        self.assertEqual(self.failed(description=one_title), {"names_two_favourites"})

    def test_common_words_dont_count_as_naming_favourites(self):
        case = {**CASE, "favourites": ["The Crown", "Kingdom", "Narcos"]}
        crowns = "You like a crown, a kingdom and a long fall. Narcos is your favourite kind of danger."
        result = personality.run_case(case, chat=personality_reply(description=crowns))
        self.assertFalse(result.checks["names_two_favourites"][0], result.checks["names_two_favourites"][1])

    def test_flags_ai_talk_and_third_person(self):
        self.assertIn("no_ai_talk", self.failed(description=GOOD_PERSONALITY["description"] + " As an AI, I approve."))
        third = "They love Money Heist and Élite. Narcos shows they like danger."
        self.assertEqual(self.failed(description=third), {"speaks_to_you"})

    def test_bad_json_and_errors_fail_the_case(self):
        bad = personality.run_case(CASE, chat=lambda messages, response_format=None, max_tokens=None: ("nope", "m"))
        self.assertIn("isn't a JSON object", bad.error)
        self.assertFalse(bad.passed)

        def broken(messages, response_format=None, max_tokens=None):
            raise openrouter.LLMError("HTTP 502")

        self.assertIn("HTTP 502", personality.run_case(CASE, chat=broken).error)

    @override_settings(OPENROUTER_API_KEY="k")
    @mock.patch("recommendations.evals.personality.openrouter.chat_completion", side_effect=personality_reply())
    def test_command_runs_the_personality_suite(self, chat):
        out = StringIO()
        call_command("eval_recommendations", "--suite", "personality", "--case", "spanish-language", stdout=out)
        self.assertIn("personality: 1/1 runs passed", out.getvalue())
        self.assertEqual(chat.call_args.kwargs["response_format"]["json_schema"]["name"], "watch_personality")

    def test_a_title_can_be_named_by_its_short_name(self):
        case = {**CASE, "favourites": ["Demon Slayer: Kimetsu no Yaiba", "Jujutsu Kaisen", "Castlevania"]}
        reply = "Demon Slayer and Jujutsu Kaisen top your list. You like your heroes tired and your fights loud."
        result = personality.run_case(case, chat=personality_reply(description=reply))
        self.assertTrue(result.checks["names_two_favourites"][0], result.checks["names_two_favourites"][1])
        self.assertEqual(result.reply, json.dumps({**GOOD_PERSONALITY, "description": reply}))
