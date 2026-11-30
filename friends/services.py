"""Finding people and following them."""

from django.contrib.auth import get_user_model

from .models import Follow

MIN_QUERY_LENGTH = 2
MAX_RESULTS = 20


def search_users(viewer, query):
    """Active users whose username contains `query` (not the viewer), closest matches first."""
    query = (query or "").strip()
    if len(query) < MIN_QUERY_LENGTH:
        return []
    users = (
        get_user_model()
        .objects.filter(is_active=True, username__icontains=query)
        .exclude(pk=viewer.pk)
        .order_by("username")[: MAX_RESULTS * 5]
    )
    lowered = query.casefold()
    # Exact match first, then names that start with the query, then the rest.
    ranked = sorted(
        users,
        key=lambda u: (u.username.casefold() != lowered, not u.username.casefold().startswith(lowered), u.username),
    )
    return ranked[:MAX_RESULTS]


def following_ids(user):
    return set(Follow.objects.filter(follower=user).values_list("followee_id", flat=True))


def follow(follower, followee):
    """Follow `followee`. Returns True if this created a new follow."""
    if follower.pk == followee.pk:
        return False
    _, created = Follow.objects.get_or_create(follower=follower, followee=followee)
    return created


def unfollow(follower, followee):
    deleted, _ = Follow.objects.filter(follower=follower, followee=followee).delete()
    return bool(deleted)
