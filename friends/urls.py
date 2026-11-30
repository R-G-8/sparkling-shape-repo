from django.urls import path

from . import views

urlpatterns = [
    path("people/", views.people, name="people"),
    path("people/<str:username>/", views.profile, name="profile"),
    path("people/<str:username>/follow/", views.follow_view, name="follow"),
    path("people/<str:username>/unfollow/", views.unfollow_view, name="unfollow"),
]
