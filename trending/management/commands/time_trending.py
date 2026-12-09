"""
Time the Trending queries against the current database.

    python manage.py time_trending            # as the user with the most follows
    python manage.py time_trending --runs 20

Prints the median and worst time for each tab, and how many queries each used.
"""

import statistics
import time

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import connection
from django.db.models import Count
from django.test.utils import CaptureQueriesContext

from trending.services import trending


class Command(BaseCommand):
    help = "Time the Trending queries (Everyone and Friends tabs)."

    def add_arguments(self, parser):
        parser.add_argument("--runs", type=int, default=10)
        parser.add_argument("--user", help="Username for the Friends tab (default: whoever follows the most people)")

    def handle(self, *args, runs, user, **options):
        User = get_user_model()
        if user:
            viewer = User.objects.get(username=user)
        else:
            viewer = User.objects.annotate(n=Count("following_links")).order_by("-n").first()
        self.stdout.write(
            f"{User.objects.count()} users, timing as {viewer.username} "
            f"(follows {viewer.following_links.count()}), {runs} runs"
        )
        for label, kwargs in (("everyone", {}), ("friends", {"friends_of": viewer})):
            times = []
            for _ in range(runs):
                with CaptureQueriesContext(connection) as queries:
                    start = time.perf_counter()
                    result = trending(**kwargs)
                    times.append((time.perf_counter() - start) * 1000)
            self.stdout.write(
                f"{label:9} median {statistics.median(times):6.1f} ms  worst {max(times):6.1f} ms  "
                f"{len(queries)} queries  {len(result)} titles"
            )
