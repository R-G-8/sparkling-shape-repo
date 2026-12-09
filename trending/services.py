"""
Trending titles (#8): what's ranked highly among your friends, or across everyone.

A title counts for a person when it is in their top TOP_N, using the same order
as their own ranking page (rating, then wins). Titles are ordered by how many
people have them in their top TOP_N ("fans"), then by how high they placed
(TOP_N points for 1st, 1 for last), so a title that is #1 for three people beats
one that is #10 for three people.

One SQL query does the work for either tab: a window function numbers each
person's ranked titles, and the outer query counts fans per title. It needs no
per-user loop in Python, so the cost doesn't grow with the number of queries,
only with the rows the database scans. See docs/mgt656/technical.md for timings
with 1,000 users.
"""

from dataclasses import dataclass, field

from django.contrib.auth import get_user_model
from django.db import connection

from friends.models import Follow
from library.models import RankedTitle, Title, TitleDetails

TOP_N = 10
LIMIT = 20
EVERYONE, FRIENDS = "everyone", "friends"


@dataclass
class TrendingTitle:
    place: int
    title: Title
    fans: int
    points: int
    details: TitleDetails | None = None
    fan_names: list[str] = field(default_factory=list)


def _top_rows_sql(friends_of):
    """SQL for (title_id, user_id, place) for each person's top TOP_N, plus its params."""
    ranked = RankedTitle._meta.db_table
    users = get_user_model()._meta.db_table
    follows = Follow._meta.db_table
    where, params = "", []
    if friends_of is not None:
        where = f"AND rt.user_id IN (SELECT followee_id FROM {follows} WHERE follower_id = %s)"
        params.append(friends_of.pk)
    sql = f"""
        SELECT title_id, user_id, place FROM (
            SELECT rt.title_id, rt.user_id,
                   ROW_NUMBER() OVER (
                       PARTITION BY rt.user_id ORDER BY rt.rating DESC, rt.wins DESC, rt.title_id
                   ) AS place
            FROM {ranked} rt
            JOIN {users} u ON u.id = rt.user_id
            WHERE (rt.wins > 0 OR rt.losses > 0) AND u.is_active {where}
        ) ranked
        WHERE place <= %s
    """
    return sql, [*params, TOP_N]


def trending(friends_of=None, limit=LIMIT):
    """The top `limit` titles across everyone, or across the people `friends_of` follows.

    Runs three queries whatever the number of users: the ranking, the titles
    (with any cached TMDB posters), and, for the friends tab, which friends
    picked each title.
    """
    top_sql, params = _top_rows_sql(friends_of)
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT title_id, COUNT(*) AS fans, SUM({TOP_N + 1} - place) AS points
            FROM ({top_sql}) top_rows
            GROUP BY title_id
            ORDER BY fans DESC, points DESC, title_id
            LIMIT %s
            """,
            [*params, limit],
        )
        rows = cursor.fetchall()
    if not rows:
        return []

    title_ids = [title_id for title_id, _, _ in rows]
    titles = Title.objects.in_bulk(title_ids)
    # Only posters we already have: a trending page must never wait on TMDB.
    details = {d.title_id: d for d in TitleDetails.objects.filter(title_id__in=title_ids, status=TitleDetails.FOUND)}
    result = [
        TrendingTitle(place=i, title=titles[title_id], fans=fans, points=int(points), details=details.get(title_id))
        for i, (title_id, fans, points) in enumerate(rows, 1)
    ]
    if friends_of is not None:
        _add_fan_names(result, friends_of)
    return result


def _add_fan_names(result, viewer):
    """Fill in which friends have each title in their top TOP_N, best placed first."""
    top_sql, params = _top_rows_sql(viewer)
    users = get_user_model()._meta.db_table
    by_title = {item.title.pk: item for item in result}
    placeholders = ", ".join(["%s"] * len(by_title))
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT top_rows.title_id, u.username
            FROM ({top_sql}) top_rows JOIN {users} u ON u.id = top_rows.user_id
            WHERE top_rows.title_id IN ({placeholders})
            ORDER BY top_rows.place, u.username
            """,
            [*params, *by_title],
        )
        for title_id, username in cursor.fetchall():
            by_title[title_id].fan_names.append(username)
