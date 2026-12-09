from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from library.ranking import ranked_list
from recommendations.models import WatchPersonality

from .services import MIN_QUERY_LENGTH, follow, following_ids, search_users, unfollow

TOP_TITLES = 10


@login_required
def people(request):
    query = request.GET.get("q", "").strip()
    results = search_users(request.user, query) if query else []
    following = (
        get_user_model()
        .objects.filter(follower_links__follower=request.user, is_active=True)
        .order_by("username")
    )
    return render(
        request,
        "friends/people.html",
        {
            "query": query,
            "too_short": bool(query) and len(query) < MIN_QUERY_LENGTH,
            "results": results,
            "following": following,
            "following_ids": following_ids(request.user),
        },
    )


@login_required
def profile(request, username):
    person = get_object_or_404(get_user_model(), username=username, is_active=True)
    return render(
        request,
        "friends/profile.html",
        {
            "person": person,
            "is_me": person.pk == request.user.pk,
            "following_ids": following_ids(request.user),
            "top": list(ranked_list(person)[:TOP_TITLES]),
            "followers": person.follower_links.count(),
            "following_count": person.following_links.count(),
            "personality": WatchPersonality.objects.filter(user=person).first(),
        },
    )


def _back(request, person):
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure()):
        return redirect(target)
    return redirect("profile", username=person.username)


@login_required
@require_POST
def follow_view(request, username):
    person = get_object_or_404(get_user_model(), username=username, is_active=True)
    if person.pk == request.user.pk:
        messages.error(request, "You can't follow yourself.")
    elif follow(request.user, person):
        messages.success(request, f"You're following {person.username}.")
    return _back(request, person)


@login_required
@require_POST
def unfollow_view(request, username):
    person = get_object_or_404(get_user_model(), username=username)
    if unfollow(request.user, person):
        messages.success(request, f"You unfollowed {person.username}.")
    return _back(request, person)
