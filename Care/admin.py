from django.contrib import admin

from .models import Appointment, Clinic, Profile, Service


class ServiceInline(admin.TabularInline):
    model = Service
    extra = 1


@admin.register(Clinic)
class ClinicAdmin(admin.ModelAdmin):
    list_display = ("name", "district", "sector", "phone", "slot_minutes", "is_active")
    list_filter = ("district", "is_active")
    search_fields = ("name", "sector")
    inlines = [ServiceInline]


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ("name", "clinic", "price_rwf", "is_active")
    list_filter = ("clinic", "is_active")
    search_fields = ("name",)


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "staff_type", "clinic", "phone")
    list_filter = ("role", "staff_type")


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ("patient", "clinic", "service", "date", "time", "status", "reminder_sent")
    list_filter = ("status", "clinic", "date")
    search_fields = ("patient__username", "patient__first_name", "clinic__name")
    date_hierarchy = "date"
