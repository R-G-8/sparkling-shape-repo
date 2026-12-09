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

    favourites = [normalize(name) for name in case["favourites"]]
    naming = sum(1 for r in reasons if any(fav and fav in normalize(r) for fav in favourites))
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
