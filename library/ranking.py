"""
Pairwise ranking: show two titles, the user picks the one they liked more.

Each pick updates both titles' Elo ratings, so the ranked list is simply the
user's titles ordered by rating. Pairs favour titles with the fewest picks so
far, and among those, titles with close ratings (the most informative match-up).
"""

import random

from django.contrib.auth import get_user_model
from django.db import connection, transaction

from .models import Comparison, RankedTitle, ViewingActivity

K_FACTOR = 32
# Profiles and Trending show each person's top PUBLIC_TOP titles to everyone signed in.
PUBLIC_TOP = 10


class InvalidPick(Exception):
    pass


def expected_score(rating, opponent_rating):
    """Probability that a title rated `rating` beats one rated `opponent_rating`."""
    return 1 / (1 + 10 ** ((opponent_rating - rating) / 400))


def next_pair(user, avoid=None, rng=random):
    """Two of the user's RankedTitles to compare, or None if they have fewer than two.

    `avoid` is a pair of title ids (e.g. the pair the user just skipped) not to
    show again straight away, when there is any other choice.
    """
    entries = list(RankedTitle.objects.filter(user=user).select_related("title"))
    if len(entries) < 2:
        return None

    seen = {frozenset(pair) for pair in Comparison.objects.filter(user=user).values_list("winner_id", "loser_id")}
    skip = frozenset(avoid) if avoid else None

    rng.shuffle(entries)  # random order among ties
    entries.sort(key=lambda entry: entry.comparisons)

    def key(pair):
        return frozenset((pair[0].title_id, pair[1].title_id))

    for first in entries:
        options = [other for other in entries if other is not first]
        fresh = [other for other in options if key((first, other)) not in seen and key((first, other)) != skip]
        if fresh:
            second = min(fresh, key=lambda other: (other.comparisons, abs(other.rating - first.rating)))
            return _shuffled(first, second, rng)

    # Every pair has been compared: re-check the closest-rated pair the user didn't just skip.
    by_rating = sorted(entries, key=lambda entry: entry.rating)
    neighbours = [pair for pair in zip(by_rating, by_rating[1:], strict=False) if key(pair) != skip] or list(
        zip(by_rating, by_rating[1:], strict=False)
    )
    first, second = min(neighbours, key=lambda pair: abs(pair[0].rating - pair[1].rating))
    return _shuffled(first, second, rng)


def _shuffled(first, second, rng):
    pair = [first, second]
    rng.shuffle(pair)
    return tuple(pair)


@transaction.atomic
def record_pick(user, winner_title_id, loser_title_id):
    """Record that `user` liked the winner more than the loser, and update ratings."""
    if winner_title_id == loser_title_id:
        raise InvalidPick("Pick between two different titles.")
    entries = {
        entry.title_id: entry
        for entry in RankedTitle.objects.select_for_update().filter(
            user=user, title_id__in=[winner_title_id, loser_title_id]
        )
    }
    if len(entries) != 2:
        raise InvalidPick("Both titles must be in your watch history.")

    winner, loser = entries[winner_title_id], entries[loser_title_id]
    change = K_FACTOR * (1 - expected_score(winner.rating, loser.rating))
    winner.rating += change
    winner.wins += 1
    loser.rating -= change
    loser.losses += 1
    winner.save(update_fields=["rating", "wins"])
    loser.save(update_fields=["rating", "losses"])
    return Comparison.objects.create(user=user, winner_id=winner_title_id, loser_id=loser_title_id)


def ranked_list(user):
    """The user's titles that have been in at least one pick, best first."""
    return (
        RankedTitle.objects.filter(user=user)
        .exclude(wins=0, losses=0)
        .select_related("title")
        .order_by("-rating", "-wins", "title__name")
    )


def in_someones_top(title, n=PUBLIC_TOP):
    """True if `title` is in the top `n` of any active user's ranking.

    RANK() gives tied titles the same place, so a title that makes the top `n`
    under either tie-break (profiles break ties by name, Trending by id) counts.
    Only the rankings of people who ranked this title are numbered.
    """
    ranked = RankedTitle._meta.db_table
    users = get_user_model()._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT 1 FROM (
                SELECT rt.title_id,
                       RANK() OVER (PARTITION BY rt.user_id ORDER BY rt.rating DESC, rt.wins DESC) AS place
                FROM {ranked} rt
                JOIN {users} u ON u.id = rt.user_id
                WHERE (rt.wins > 0 OR rt.losses > 0) AND u.is_active
                  AND rt.user_id IN (
                      SELECT user_id FROM {ranked} WHERE title_id = %s AND (wins > 0 OR losses > 0)
                  )
            ) ranked
            WHERE title_id = %s AND place <= %s
            LIMIT 1
            """,
            [title.pk, title.pk, n],
        )
        return cursor.fetchone() is not None


def can_view_title(user, title):
    """A title page is for a title in your own history, or one in someone's top
    PUBLIC_TOP (profiles and Trending already show those to everyone signed in).
    Anything else would let anyone list every title anyone has imported, and
    spend a TMDB call on each."""
    return (
        RankedTitle.objects.filter(user=user, title=title).exists()
        or ViewingActivity.objects.filter(user=user, title=title).exists()
        or in_someones_top(title)
    )

