"""
Evaluation set for the recommendation prompt, run like tests.

Each case in cases.json is a made-up user's taste. We send it through the same
prompt and response schema as production (`build_messages`, `RESPONSE_SCHEMA`),
then score the raw reply with deterministic checks. A case passes when every
check passes; the suite passes when at least PASS_RATE of runs pass, because the
model's answers vary from run to run.

Run it with the real model (costs a few cents of OpenRouter credit):

    python manage.py eval_recommendations            # every case once
    python manage.py eval_recommendations --repeat 3 --case anime

Unit tests run this same code with the LLM mocked, so they check the checks,
not the model.
"""

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from recommendations import openrouter
from recommendations.services import (
    ASK_FOR,
    MIN_RECOMMENDATIONS,
    RESPONSE_SCHEMA,
    build_messages,
    clean_items,
    is_already_watched,
    normalize,
    parse_recommendations,
)

CASES_PATH = Path(__file__).with_name("cases.json")
PASS_RATE = 0.8
MAX_REASON_WORDS = 25  # the prompt asks for under 20; allow a little slack
MIN_REASONS_NAMING_A_FAVOURITE = 0.5
_ACCENT = re.compile(r"[\u0300-\u036f]")  # Latin-style accents, as in normalize()


@dataclass
class Result:
    case_id: str
    model: str = ""
    checks: dict = field(default_factory=dict)  # name -> (passed, detail)
    error: str = ""
    reply: str = ""  # the model's raw reply, kept for reading failures

    @property
    def passed(self):
        return not self.error and all(ok for ok, _ in self.checks.values())

    def failures(self):
        if self.error:
            return [self.error]
        return [f"{name}: {detail}" for name, (ok, detail) in self.checks.items() if not ok]


def _title_words(text):
    """`text` as words for spotting a title: accents and punctuation don't matter, but
    capitals do, so the show "Kingdom" isn't the word "kingdom". "The" counts as "the",
    so "the Office" still names "The Office"."""
    folded = unicodedata.normalize("NFKD", text)
    folded = unicodedata.normalize("NFKC", "".join(char for char in folded if not _ACCENT.match(char)))
    words = "".join(char if unicodedata.category(char)[0] in "LNM" else " " for char in folded).split()
    return " ".join("the" if word == "The" else word for word in words)


def names_title(text, title):
    """True if `text` names `title`: all of its words, in order, as whole words, with the
    title's own capitals. "romance" doesn't name "Roma", "office comedy" doesn't name
    "The Office", and "an elite school" doesn't name "Élite" (but "Elite" does)."""
    phrase = _title_words(title)
    return bool(phrase) and f" {phrase} " in f" {_title_words(text)} "


def load_cases(path=CASES_PATH):
    cases = json.loads(Path(path).read_text())
    ids = [case["id"] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("case ids must be unique")
    return cases


def score(case, items):
    """Deterministic checks on the model's raw items for one case."""
    items = [item for item in items if isinstance(item, dict)]
    history = {normalize(name) for name in case["favourites"]}
    titles = [str(item.get("title") or "") for item in items]
    reasons = [" ".join(str(item.get("reason") or "").split()) for item in items]
    checks = {}

    checks["asked_for_count"] = (len(items) >= ASK_FOR - 2, f"{len(items)} items (asked for {ASK_FOR})")

    usable = clean_items(items, history)
    checks["enough_after_cleaning"] = (
        len(usable) >= MIN_RECOMMENDATIONS,
        f"{len(usable)} usable (need {MIN_RECOMMENDATIONS})",
    )

    # The server filters these out, but each one is a wasted slot and a sign the prompt isn't followed.
    leaks = [t for t in titles if is_already_watched(t, history)]
    checks["no_watched_titles"] = (not leaks, f"suggested already-watched: {leaks}" if leaks else "none")

    banned = {normalize(name) for name in case.get("must_not_include", [])}
    alt_names = [t for t in titles if normalize(t) in banned]
    checks["no_alternate_titles"] = (not alt_names, f"watched under another name: {alt_names}" if alt_names else "none")

    keys = [normalize(t) for t in titles if t]
    checks["no_duplicates"] = (len(keys) == len(set(keys)), f"{len(keys) - len(set(keys))} duplicates")

    long_reasons = [r for r in reasons if len(r.split()) > MAX_REASON_WORDS]
    checks["short_reasons"] = (not long_reasons, f"{len(long_reasons)} reasons over {MAX_REASON_WORDS} words")

    naming = sum(1 for r in reasons if any(names_title(r, fav) for fav in case["favourites"]))
    share = naming / len(reasons) if reasons else 0
    checks["reasons_name_a_favourite"] = (
        share >= MIN_REASONS_NAMING_A_FAVOURITE,
        f"{naming}/{len(reasons)} reasons name a favourite",
    )
    return checks


def run_case(case, chat=None):
    chat = chat or openrouter.chat_completion
    result = Result(case_id=case["id"])
    messages = build_messages(case["favourites"], len(case["favourites"]) if case.get("ranked") else 0, ["Netflix"])
    try:
        content, result.model = chat(messages, response_format=RESPONSE_SCHEMA)
    except openrouter.LLMError as exc:
        result.error = f"LLM call failed: {exc}"
        return result
    result.reply = content
    try:
        items = parse_recommendations(content)
    except ValueError as exc:
        result.error = f"reply isn't valid JSON for the schema: {exc}"
        return result
    result.checks = score(case, items)
    return result


def run_suite(cases, repeat=1, chat=None, run=None):
    """Run every case `repeat` times with `run` (default: the recommendation prompt's run_case)."""
    run = run or run_case
    results = [run(case, chat=chat) for _ in range(repeat) for case in cases]
    passed = sum(result.passed for result in results)
    rate = passed / len(results) if results else 0.0
    return results, rate
