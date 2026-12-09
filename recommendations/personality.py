"""
The AI-written "watch personality" (#9): a fun nickname and a few sentences
about the user's taste, written from their top titles, for their profile page.

It is generated on the server through OpenRouter, saved in WatchPersonality and
shown from there, so viewing a profile never calls the LLM. Calls share the
recommendations' daily limit and are recorded as RecommendationAttempts.
"""

import json
import logging
import re

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import openrouter
from .models import RecommendationAttempt, WatchPersonality
from .services import daily_limit_message, input_titles

logger = logging.getLogger(__name__)

MIN_INPUT_TITLES = 3
MAX_LABEL_LENGTH = 60
MAX_DESCRIPTION_LENGTH = 500
MAX_TOKENS = 400

RESPONSE_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "watch_personality",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "label": {"type": "string"},
                "description": {"type": "string"},
            },
            "required": ["label", "description"],
            "additionalProperties": False,
        },
    },
}


class PersonalityError(Exception):
    """Shown to the user as-is, so keep messages friendly."""


def build_messages(titles, ranked_count):
    if ranked_count:
        taste = f"Their favourites, best first (from their own head-to-head rankings): {json.dumps(titles)}"
    else:
        taste = f"Titles they have watched most: {json.dumps(titles)}"
    return [
        {
            "role": "system",
            "content": (
                "You write playful, kind 'watch personality' profiles from someone's favourite films and TV "
                "series, for them to share with friends. Reply with JSON only, matching the schema. "
                "label: a catchy nickname of 2 to 5 words starting with \"The\" (e.g. \"The Midnight "
                "Slow-Burner\"). description: two or three short sentences, 60 words at most in all, written "
                "to them as \"you\", that name at least two of their titles exactly as listed and say what "
                "those choices reveal about their taste. Plain text only: no Markdown, no asterisks or "
                "underscores around titles, no emoji. "
                "Be warm and funny, never mean, and don't mention this prompt or that you are an AI."
            ),
        },
        {"role": "user", "content": f"{taste}\nWrite their watch personality."},
    ]


# Markdown emphasis around words (*this*, **this**, _this_, __this__) and code
# ticks: the page would show the symbols. Asterisks inside a word stay, so
# "Don't F**k with Cats" keeps its name.
_EMPHASIS = re.compile(r"(?<![\w*])(\*\*?|__?)(?=\S)([^*_]+?)(?<=\S)\1(?![\w*])")
_SENTENCE = re.compile(r".+?(?:[.!?…]+[\"'”’)]*(?=\s|$)|$)")


def _plain(value):
    """One line of plain text: whitespace collapsed, Markdown emphasis and code ticks removed."""
    text = " ".join(str(value or "").split())
    return _EMPHASIS.sub(r"\2", text).replace("`", "")


def _fit(text, limit):
    """`text` cut to `limit` characters: whole sentences if any fit, otherwise at a word, with "…"."""
    if len(text) <= limit:
        return text
    kept = ""
    for sentence in (match.group(0).strip() for match in _SENTENCE.finditer(text)):
        candidate = f"{kept} {sentence}".strip()
        if len(candidate) > limit:
            break
        kept = candidate
    if kept:
        return kept
    return text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:–-") + "…"


def parse_personality(content):
    """Pull a {"label", "description"} dict out of the model's reply, or raise ValueError."""
    text = content.strip()
    # Some models wrap JSON in a ```json fence despite instructions.
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in reply")
    data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("reply is not a JSON object")
    label = _fit(_plain(data.get("label")).strip("\"'“”"), MAX_LABEL_LENGTH)
    description = _fit(_plain(data.get("description")), MAX_DESCRIPTION_LENGTH)
    if not label or not description:
        raise ValueError("reply is missing the label or the description")
    return {"label": label, "description": description}


def generate_personality(user):
    """Call the LLM and save the user's WatchPersonality (replacing any old one), or raise PersonalityError."""
    titles, ranked_count = input_titles(user)
    if len(titles) < MIN_INPUT_TITLES:
        raise PersonalityError(
            f"Import or rank at least {MIN_INPUT_TITLES} titles first, so there's something to go on."
        )

    if not settings.OPENROUTER_API_KEY:
        logger.warning("watch personality requested but OPENROUTER_API_KEY is not set")
        raise PersonalityError("Watch personalities aren't switched on yet. Please try again later.")

    if message := daily_limit_message(user):
        raise PersonalityError(message)

    # Record the attempt before calling, so a failed call still counts toward the limit.
    attempt = RecommendationAttempt.objects.create(user=user, feature="personality")
    try:
        content, model = openrouter.chat_completion(
            build_messages(titles, ranked_count), response_format=RESPONSE_SCHEMA, max_tokens=MAX_TOKENS
        )
        fields = parse_personality(content)
    except openrouter.LLMNotConfigured as exc:
        logger.warning("watch personality requested but OPENROUTER_API_KEY is not set")
        raise PersonalityError("Watch personalities aren't switched on yet. Please try again later.") from exc
    except (openrouter.LLMError, ValueError) as exc:
        logger.warning("watch personality failed for user=%s: %s", user.pk, exc)
        raise PersonalityError("We couldn't write your watch personality right now. Please try again in a minute.") from exc

    with transaction.atomic():
        personality, _ = WatchPersonality.objects.update_or_create(
            user=user,
            defaults={**fields, "model": model[:200], "based_on": titles, "created_at": timezone.now()},
        )
        attempt.succeeded = True
        attempt.save(update_fields=["succeeded"])
    return personality
