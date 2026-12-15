from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "CareLink Rwanda administration"
admin.site.site_title = "CareLink admin"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("Care.urls")),
]
