"""
Title details (overview, cast, poster) from TMDB, cached in the database.

`details_for` returns cached details while they're fresh, otherwise asks TMDB
once and saves the answer, including "no match". If TMDB is slow, down or not
configured, it returns whatever we already have (possibly nothing) and the page
shows the title's name only. After a failure we stop calling TMDB for a short
while, so an outage doesn't make every page wait for a timeout.
"""

import logging
from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone

from . import tmdb
from .models import TitleDetails

logger = logging.getLogger(__name__)

FOUND_TTL = timedelta(days=30)
NOT_FOUND_TTL = timedelta(days=7)
BACKOFF_SECONDS = 120
BACKOFF_KEY = "tmdb:backoff"


def is_fresh(details, now=None):
    now = now or timezone.now()
    ttl = FOUND_TTL if details.found else NOT_FOUND_TTL
    return details.fetched_at >= now - ttl


def details_for(title):
    """Found TitleDetails for `title`, or None. Never raises because of TMDB."""
    cached = TitleDetails.objects.filter(title=title).first()
    if cached and is_fresh(cached):
        return cached if cached.found else None
    if not tmdb.configured() or cache.get(BACKOFF_KEY):
        return cached if cached and cached.found else None

    try:
        data = tmdb.lookup(title.name)
    except tmdb.TMDBError as exc:
        logger.warning("tmdb lookup failed for title=%s: %s", title.pk, exc)
        cache.set(BACKOFF_KEY, True, BACKOFF_SECONDS)
        return cached if cached and cached.found else None  # stale beats nothing

    fields = {"status": TitleDetails.NOT_FOUND, "fetched_at": timezone.now()}
    if data:
        fields.update(status=TitleDetails.FOUND, **data)
    else:
        fields.update(tmdb_id=None, media_type="", tmdb_name="", year=None, overview="", poster_path="", cast=[])
    details, _ = TitleDetails.objects.update_or_create(title=title, defaults=fields)
    return details if details.found else None


def details_map(titles):
    """{title_id: TitleDetails or None} for several titles."""
    return {title.pk: details_for(title) for title in titles}
