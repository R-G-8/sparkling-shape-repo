"""
Minimal client for The Movie Database API (https://developer.themoviedb.org).

Called from the server only. TMDB_API_KEY may be a v3 API key or a v4 "API
Read Access Token" (a long JWT); both come from the TMDB account's API
settings. Tests mock `_get` (or `urllib.request.urlopen`); they never call TMDB.
"""

import json
import logging
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

logger = logging.getLogger(__name__)

API_URL = "https://api.themoviedb.org/3"
IMAGE_URL = "https://image.tmdb.org/t/p/w342"
MAX_CAST = 6
_ACCENT = re.compile(r"[\u0300-\u036f]")  # Latin-style accents


class TMDBError(Exception):
    """The TMDB call failed. Safe to log; never contains the API key."""


class TMDBNotConfigured(TMDBError):
    pass


def configured():
    return bool(settings.TMDB_API_KEY)


def poster_url(poster_path):
    return f"{IMAGE_URL}{poster_path}" if poster_path else ""


def _get(path, params=None):
    key = settings.TMDB_API_KEY
    if not key:
        raise TMDBNotConfigured("TMDB_API_KEY is not set")
    params = dict(params or {})
    headers = {"Accept": "application/json"}
    if key.startswith("eyJ"):  # v4 read access token
        headers["Authorization"] = f"Bearer {key}"
    else:  # v3 API key
        params["api_key"] = key
    url = f"{API_URL}{path}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=settings.TMDB_TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise TMDBError(f"TMDB returned HTTP {exc.code} for {path}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise TMDBError(f"Couldn't reach TMDB: {exc}") from exc
    except ValueError as exc:
        raise TMDBError("TMDB sent a response that isn't JSON") from exc


def _key(name):
    """Loose key for comparing names: case, Latin accents, punctuation and a leading
    "the" don't matter. Letters in any script count, so "오징어 게임" keeps a key
    instead of becoming "" (which matched every result)."""
    folded = unicodedata.normalize("NFKD", (name or "").casefold())
    folded = unicodedata.normalize("NFKC", "".join(char for char in folded if not _ACCENT.match(char)))
    key = " ".join("".join(char if unicodedata.category(char)[0] in "LNM" else " " for char in folded).split())
    return re.sub(r"^the ", "", key)


def best_match(name, results):
    """The search result most likely to be `name`: an exact name match if there is one."""
    candidates = [r for r in results if isinstance(r, dict) and r.get("media_type") in ("movie", "tv")]
    if not candidates:
        return None
    wanted = _key(name)

    def names(result):
        # Films have no "name" and shows no "title"; a missing field must not match an empty key.
        return {_key(result.get(field)) for field in ("title", "name", "original_title", "original_name")} - {""}

    exact = [r for r in candidates if wanted in names(r)]
    if exact:
        # Several films share a name; the most popular is the one people watch on Netflix.
        return max(exact, key=lambda r: r.get("popularity") or 0)
    return candidates[0]  # TMDB orders results by relevance


def _year(result):
    date = result.get("release_date") or result.get("first_air_date") or ""
    return int(date[:4]) if re.match(r"^\d{4}", date) else None


def lookup(name):
    """Details for a title name as a dict, or None if TMDB has no match. Raises TMDBError."""
    data = _get("/search/multi", {"query": name, "include_adult": "false", "language": "en-US", "page": 1})
    match = best_match(name, data.get("results") or [])
    if match is None:
        return None
    media_type = match["media_type"]
    credits = _get(f"/{media_type}/{int(match['id'])}/credits", {"language": "en-US"})
    cast = [
        member["name"]
        for member in sorted(credits.get("cast") or [], key=lambda m: m.get("order", 999))
        if isinstance(member, dict) and member.get("name")
    ][:MAX_CAST]
    logger.info("tmdb lookup name=%r tmdb_id=%s media_type=%s", name, match["id"], media_type)
    return {
        "tmdb_id": int(match["id"]),
        "media_type": media_type,
        "tmdb_name": (match.get("title") or match.get("name") or "")[:500],
        "year": _year(match),
        "overview": match.get("overview") or "",
        "poster_path": (match.get("poster_path") or "")[:200],
        "cast": cast,
    }
