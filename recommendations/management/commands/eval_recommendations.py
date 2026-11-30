"""Run the recommendation evaluation set against the real model. See recommendations/evals/runner.py."""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from recommendations.evals.runner import PASS_RATE, load_cases, run_suite


class Command(BaseCommand):
    help = "Score the recommendation prompt on a fixed set of tastes, using the real OpenRouter model."

    def add_arguments(self, parser):
        parser.add_argument("--case", action="append", help="Only run this case id (repeatable).")
        parser.add_argument("--repeat", type=int, default=1, help="Run each case this many times.")
        parser.add_argument("--json", dest="json_path", help="Also write the results to this JSON file.")

    def handle(self, *args, **options):
        if not settings.OPENROUTER_API_KEY:
            raise CommandError("Set OPENROUTER_API_KEY to run the evals (they call the real model).")
        cases = load_cases()
        if options["case"]:
            wanted = set(options["case"])
            unknown = wanted - {case["id"] for case in cases}
            if unknown:
                raise CommandError(f"Unknown case ids: {', '.join(sorted(unknown))}")
            cases = [case for case in cases if case["id"] in wanted]

        results, rate = run_suite(cases, repeat=max(1, options["repeat"]))
        for result in results:
            status = self.style.SUCCESS("PASS") if result.passed else self.style.ERROR("FAIL")
            self.stdout.write(f"{status} {result.case_id} ({result.model or 'no model'})")
            for failure in result.failures():
                self.stdout.write(f"     {failure}")
        summary = f"{sum(r.passed for r in results)}/{len(results)} runs passed ({rate:.0%}; need {PASS_RATE:.0%})"

        if options["json_path"]:
            with open(options["json_path"], "w") as handle:
                json.dump(
                    {
                        "pass_rate": rate,
                        "results": [
                            {
                                "case": r.case_id,
                                "model": r.model,
                                "passed": r.passed,
                                "error": r.error,
                                "checks": {name: {"passed": ok, "detail": detail} for name, (ok, detail) in r.checks.items()},
                            }
                            for r in results
                        ],
                    },
                    handle,
                    indent=2,
                )

        if rate < PASS_RATE:
            raise CommandError(summary)
        self.stdout.write(self.style.SUCCESS(summary))
