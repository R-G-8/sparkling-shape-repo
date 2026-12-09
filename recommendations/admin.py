from django.contrib import admin

from .models import Recommendation, RecommendationAttempt, RecommendationSet, WatchPersonality


class RecommendationInline(admin.TabularInline):
    model = Recommendation
    extra = 0


@admin.register(RecommendationSet)
class RecommendationSetAdmin(admin.ModelAdmin):
    list_display = ("user", "model", "created_at")
    search_fields = ("user__username",)
    inlines = [RecommendationInline]


@admin.register(RecommendationAttempt)
class RecommendationAttemptAdmin(admin.ModelAdmin):
    list_display = ("user", "feature", "created_at", "succeeded")
    list_filter = ("feature", "succeeded")
    search_fields = ("user__username",)


@admin.register(WatchPersonality)
class WatchPersonalityAdmin(admin.ModelAdmin):
    list_display = ("user", "label", "model", "created_at")
    search_fields = ("user__username", "label")
