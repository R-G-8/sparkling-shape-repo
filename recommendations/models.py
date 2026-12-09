from django.conf import settings
from django.db import models


class RecommendationSet(models.Model):
    """One LLM call's worth of recommendations for a user. The newest set is shown."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recommendation_sets")
    model = models.CharField(max_length=200, help_text="The OpenRouter model that answered.")
    based_on = models.JSONField(default=list, help_text="The titles we sent to the model.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"])]

    def __str__(self):
        return f"Recommendations for {self.user} at {self.created_at:%Y-%m-%d %H:%M}"


class Recommendation(models.Model):
    KIND_CHOICES = [("movie", "Movie"), ("series", "Series")]

    recommendation_set = models.ForeignKey(RecommendationSet, on_delete=models.CASCADE, related_name="items")
    position = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=200)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, blank=True)
    reason = models.CharField(max_length=300)

    class Meta:
        ordering = ["position"]

    def __str__(self):
        return self.title


class RecommendationAttempt(models.Model):
    """One call to OpenRouter for a user, whether it worked or not.

    The daily limit counts these rather than saved results, so failed calls, which
    can still cost credits, use up the allowance too (#29). Every AI feature
    records its calls here, so they all share one daily budget per user.
    """

    FEATURE_CHOICES = [("recommendations", "Recommendations"), ("personality", "Watch personality")]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recommendation_attempts"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    succeeded = models.BooleanField(default=False)
    feature = models.CharField(max_length=20, choices=FEATURE_CHOICES, default="recommendations")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"])]

    def __str__(self):
        return f"{'Succeeded' if self.succeeded else 'Failed'} {self.feature} attempt by {self.user} at {self.created_at:%Y-%m-%d %H:%M}"


class WatchPersonality(models.Model):
    """A user's AI-written watch personality (#9). Saved once and shown from here,
    so page views never call the LLM; the user asks for a new one to replace it."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="watch_personality")
    label = models.CharField(max_length=80, help_text='A short nickname, e.g. "The Midnight Slow-Burner".')
    description = models.TextField(help_text="Two or three fun sentences about the user's taste.")
    model = models.CharField(max_length=200, help_text="The OpenRouter model that answered.")
    based_on = models.JSONField(default=list, help_text="The titles we sent to the model.")
    created_at = models.DateTimeField(help_text="When this version was written.")

    class Meta:
        verbose_name_plural = "watch personalities"

    def __str__(self):
        return f"{self.user}: {self.label}"
