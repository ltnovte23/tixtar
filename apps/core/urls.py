from django.urls import path
from . import files

from .views import HomeView, TextResponseView, JsonResponseView, GoHomeView, GreetingView

app_name = 'core'

urlpatterns = [
    path("files/photos/<int:pk>/", files.image, name="photo"),
    path("files/photos/<int:pk>/download/", files.image, {"download": True}, name="photo-download"),
    path("files/photos/<int:pk>/assign/", files.assign, name="assign"),
    path("files/photos/<int:pk>/delete/", files.delete_photo, name="photo-delete"),
    path("files/", files.dashboard, name="files"),
    path("files/image/", files.image, name="image"),
    path("files/image/download/", files.image, {"download": True}, name="image-download"),
    path("files/export/", files.export, name="export"),
    path("files/status/", files.status, name="export-status"),
    path("files/download/", files.download, name="download"),
    path("", HomeView.as_view(), name="home"),
    path("text/", TextResponseView.as_view(), name="text"),
    path("json/", JsonResponseView.as_view(), name="json"),
    path("go-home/", GoHomeView.as_view(), name="go-home"),
    path("greeting/", GreetingView.as_view(), name="greeting"),
]
