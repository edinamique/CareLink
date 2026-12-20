from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User

from .models import Appointment, Clinic, Profile, Service


class ClinicScopedAdminMixin:
    """Staff users who are not superusers only see data of their OWN clinic.

    (Same idea as OwnClinicMixin for views: 'only my clinic's data'.)
    """

    clinic_field = "clinic"  # the field that links the model to a clinic

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        if request.user.is_superuser:
            return queryset
        profile = getattr(request.user, "profile", None)
        if profile is None or profile.clinic_id is None:
            return queryset.none()
        return queryset.filter(**{self.clinic_field: profile.clinic_id})


class ProfileInline(admin.StackedInline):
    """Lets the superuser set role, clinic and position on the same page as the user."""

    model = Profile
    can_delete = False
    fields = ("role", "clinic", "staff_type", "phone", "specialization", "bio")


class UserAdmin(BaseUserAdmin):
    """Add a staff member: username and password, then Profile (clinic and position),
    then Staff status and Groups (what they may do in /admin/)."""

    inlines = [ProfileInline]
    list_display = ("username", "first_name", "last_name", "is_staff", "is_active")


admin.site.unregister(User)
admin.site.register(User, UserAdmin)


class ServiceInline(admin.TabularInline):
    model = Service
    extra = 1


@admin.register(Clinic)
class ClinicAdmin(ClinicScopedAdminMixin, admin.ModelAdmin):
    clinic_field = "pk"
    list_display = ("name", "district", "sector", "phone", "slot_minutes", "is_active")
    list_filter = ("district", "is_active")
    search_fields = ("name", "sector")
    inlines = [ServiceInline]

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(Service)
class ServiceAdmin(ClinicScopedAdminMixin, admin.ModelAdmin):
    list_display = ("name", "clinic", "price_rwf", "is_active")
    search_fields = ("name",)

    def get_list_filter(self, request):
        return ("clinic", "is_active") if request.user.is_superuser else ("is_active",)

    def get_exclude(self, request, obj=None):
        # A clinic's staff cannot move a service to another clinic.
        return None if request.user.is_superuser else ["clinic"]

    def save_model(self, request, obj, form, change):
        if not request.user.is_superuser:
            obj.clinic = request.user.profile.clinic
        super().save_model(request, obj, form, change)


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "staff_type", "clinic", "phone")
    list_filter = ("role", "staff_type")


@admin.register(Appointment)
class AppointmentAdmin(ClinicScopedAdminMixin, admin.ModelAdmin):
    list_display = ("reference", "patient", "clinic", "service", "date", "time", "status")
    search_fields = ("patient__username", "patient__first_name", "clinic__name")
    date_hierarchy = "date"

    def get_list_filter(self, request):
        base = ("status", "date")
        return (("status", "clinic", "date") if request.user.is_superuser else base)

    def get_readonly_fields(self, request, obj=None):
        if request.user.is_superuser:
            return super().get_readonly_fields(request, obj)
        # Clinic staff may only change the status of an appointment.
        return [f.name for f in self.model._meta.fields if f.name not in ("id", "status")]

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser
