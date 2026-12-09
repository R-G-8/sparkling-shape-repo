"""
Evaluation set for the watch-personality prompt (#9), run like tests.

It reuses the recommendation cases (cases.json): each made-up taste goes
through the production prompt and schema (`build_messages`, `RESPONSE_SCHEMA`
in recommendations/personality.py), and the model's raw reply is scored with
deterministic checks. The raw reply is scored, not the cleaned one, so a
reply the server has to trim or tidy counts as a miss.

    python manage.py eval_recommendations --suite personality
"""

import json
import re

from recommendations import openrouter
from recommendations.personality import (
    MAX_DESCRIPTION_LENGTH,
    MAX_LABEL_LENGTH,
    MAX_TOKENS,
    RESPONSE_SCHEMA,
    build_messages,
)
from recommendations.services import normalize

from .runner import Result

MIN_SENTENCES, MAX_SENTENCES = 2, 3
MIN_FAVOURITES_NAMED = 2
# *bold*, **bold**, _bold_, __bold__, `code`, # heading: the page shows these literally.
_MARKDOWN = re.compile(r"(?<![\w*])(\*\*?|__?)(?=\S)[^*_]+?(?<=\S)\1(?![\w*])|`|^\s*#", re.MULTILINE)
_SENTENCE_END = re.compile(r"[.!?…]+(?=\s|$)")
_AI_TALK = re.compile(r"\b(as an ai|language model|this prompt|the prompt)\b", re.IGNORECASE)


def _short_names(title):
    """How a person might name a title: in full, or by the part before a colon
    ("Demon Slayer" for "Demon Slayer: Kimetsu no Yaiba")."""
    names = {normalize(title), normalize(title.split(":", 1)[0])}
    return {name for name in names if len(name) >= 4}


def sentences(text):
    return [part for part in _SENTENCE_END.split(" ".join(text.split())) if part.strip()]


def score(case, data):
    """Deterministic checks on one raw reply ({"label", "description"})."""
    label = " ".join(str(data.get("label") or "").split()).strip("\"'“”")
    description = " ".join(str(data.get("description") or "").split())
    checks = {}

    words = label.split()
    checks["label_shape"] = (
        bool(words) and words[0] == "The" and 2 <= len(words) <= 5 and len(label) <= MAX_LABEL_LENGTH,
        f"{label!r}: {len(words)} words, {len(label)} characters",
    )
    checks["fits_without_cutting"] = (
        0 < len(description) <= MAX_DESCRIPTION_LENGTH,
        f"{len(description)} characters (page shows up to {MAX_DESCRIPTION_LENGTH})",
    )
    count = len(sentences(description))
    checks["two_or_three_sentences"] = (MIN_SENTENCES <= count <= MAX_SENTENCES, f"{count} sentences")

    key = f" {normalize(description)} "
    named = [fav for fav in case["favourites"] if any(f" {name} " in key for name in _short_names(fav))]
    checks["names_two_favourites"] = (len(named) >= MIN_FAVOURITES_NAMED, f"names {named}")

    markdown = [match.group(0) for match in _MARKDOWN.finditer(f"{label}\n{description}")]
    checks["plain_text"] = (not markdown, f"markdown: {markdown}" if markdown else "none")

    checks["speaks_to_you"] = (bool(re.search(r"\byou(r|'re|’re)?\b", description, re.IGNORECASE)), "uses 'you'")
    ai_talk = _AI_TALK.findall(description)
    checks["no_ai_talk"] = (not ai_talk, f"mentions {ai_talk}" if ai_talk else "none")
    return checks


def run_case(case, chat=None):
    chat = chat or openrouter.chat_completion
    result = Result(case_id=case["id"])
    ranked_count = len(case["favourites"]) if case.get("ranked") else 0
    try:
        content, result.model = chat(
            build_messages(case["favourites"], ranked_count), response_format=RESPONSE_SCHEMA, max_tokens=MAX_TOKENS
        )
    except openrouter.LLMError as exc:
        result.error = f"LLM call failed: {exc}"
        return result
    result.reply = content
    text = content.strip()
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start : end + 1]) if 0 <= start < end else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        result.error = "reply isn't a JSON object for the schema"
        return result
    result.checks = score(case, data)
    return result
