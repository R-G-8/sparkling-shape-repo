from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from friends.models import Follow

from .services import EVERYONE, FRIENDS, TOP_N, trending


@login_required
def trending_view(request):
    following = Follow.objects.filter(follower=request.user).count()
    tab = request.GET.get("tab")
    if tab not in (FRIENDS, EVERYONE):
        tab = FRIENDS if following else EVERYONE  # friends first, once you have some
    if tab == FRIENDS:
        titles = trending(friends_of=request.user) if following else []
    else:
        titles = trending()
    return render(
        request,
        "trending/trending.html",
        {"tab": tab, "titles": titles, "following": following, "top_n": TOP_N},
    )
