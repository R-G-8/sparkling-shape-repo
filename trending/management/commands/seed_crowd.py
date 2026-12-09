"""
Load-test data for Trending (#8): many users, each with a ranking.

    python manage.py seed_crowd                 # 1,000 users (crowd-0001 ...)
    python manage.py seed_crowd --users 200

Each crowd user ranks a random 15-40 of the sample history's shows. Shows have
a shared "appeal" plus personal taste, so some titles really are more popular,
as they would be with real people. Ratings are written directly (no picks are
replayed), which keeps a 1,000-user run to a few seconds.

Safe to run again: existing crowd users and their rankings are left alone, and
only missing ones are created. Crowd users have no usable password.
"""

import random

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.db import transaction

from core.management.commands.seed import SAMPLE_HISTORY
from library.importers import parse_netflix_csv, show_name
from library.models import RankedTitle, Title

PREFIX = "crowd-"
MIN_TITLES, MAX_TITLES = 15, 40


def crowd_username(n):
    return f"{PREFIX}{n:04d}"


def sample_titles():
    rows = parse_netflix_csv(SAMPLE_HISTORY.read_bytes())
    names = sorted({show_name(raw) for raw, _ in rows})
    existing = {t.name: t for t in Title.objects.filter(name__in=names)}
    Title.objects.bulk_create([Title(name=n) for n in names if n not in existing], ignore_conflicts=True)
    return list(Title.objects.filter(name__in=names).order_by("name"))


def ranking_for(user_id, titles, appeal, rng):
    picked = rng.sample(titles, k=rng.randint(MIN_TITLES, min(MAX_TITLES, len(titles))))
    scores = sorted(((appeal[t.pk] + rng.gauss(0, 1), t) for t in picked), key=lambda pair: pair[0], reverse=True)
    rows = []
    for position, (_, title) in enumerate(scores):
        # Spread ratings like a real Elo list: best around 1200, worst around 800.
        rating = 1200 - 400 * position / max(1, len(scores) - 1)
        wins = len(scores) - 1 - position
        rows.append(RankedTitle(user_id=user_id, title=title, rating=rating, wins=wins, losses=position))
    return rows


def seed_crowd(count, seed=656):
    """Create crowd users 1..count that don't exist yet. Returns how many were created."""
    User = get_user_model()
    wanted = [crowd_username(n) for n in range(1, count + 1)]
    existing = set(User.objects.filter(username__in=wanted).values_list("username", flat=True))
    missing = [name for name in wanted if name not in existing]
    if not missing:
        return 0
    titles = sample_titles()
    rng = random.Random(seed)
    appeal = {t.pk: rng.gauss(0, 1) for t in titles}
    with transaction.atomic():
        User.objects.bulk_create(
            [User(username=name, email=f"{name}@example.com", password=make_password(None)) for name in missing]
        )
        rows = []
        for user in User.objects.filter(username__in=missing).order_by("username"):
            rows.extend(ranking_for(user.pk, titles, appeal, random.Random(f"{seed}:{user.username}")))
        RankedTitle.objects.bulk_create(rows, batch_size=2000)
    return len(missing)


class Command(BaseCommand):
    help = "Create up to N crowd users with rankings, for load-testing Trending. Safe to run repeatedly."

    def add_arguments(self, parser):
        parser.add_argument("--users", type=int, default=1000)

    def handle(self, *args, users, **options):
        created = seed_crowd(users)
        self.stdout.write(self.style.SUCCESS(f"Crowd users: {created} created, {users} wanted."))
