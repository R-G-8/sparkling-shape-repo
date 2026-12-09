from django.urls import path

from . import views

urlpatterns = [
    path("recommendations/", views.recommendations, name="recommendations"),
    path("personality/", views.watch_personality, name="watch_personality"),
]
