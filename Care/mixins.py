"""Small reusable classes (mixins) used by the class-based views.

Each mixin does ONE job. A view "mixes them in" by listing them before the
Django generic view, e.g.  class ServiceListView(LoginRequiredMixin, ClinicAdminRequiredMixin, ...)
Order matters: Django reads the list from left to right, so login is checked first.
"""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect

from .models import Appointment, Clinic, Profile, user_role


# ------------------------------------------------------------------ who may enter
class RoleRequiredMixin:
    """Only users with `required_role` ('patient' or 'staff') may use the view.
    Put it AFTER LoginRequiredMixin."""

    required_role = None

    def dispatch(self, request, *args, **kwargs):
        role = user_role(request.user)
        if role != self.required_role:
            if role == "unassigned":
                messages.error(request, "Your staff account is not linked to a clinic yet. "
                                        "Please contact the administrator.")
                return redirect("care:home")
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class PatientRequiredMixin(RoleRequiredMixin):
    required_role = "patient"


class StaffRequiredMixin(RoleRequiredMixin):
    required_role = "staff"


class ClinicAdminRequiredMixin(StaffRequiredMixin):
    """Only the admin of a clinic (not its doctors or receptionists)."""

    def dispatch(self, request, *args, **kwargs):
        if user_role(request.user) == "staff" and request.user.profile.staff_type != Profile.ADMIN:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class DoctorRequiredMixin(StaffRequiredMixin):
    """Only doctors (not receptionists or the clinic admin)."""

    def dispatch(self, request, *args, **kwargs):
        if user_role(request.user) == "staff" and request.user.profile.staff_type != Profile.DOCTOR:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class RedirectLoggedInMixin:
    """Logged-in users have no reason to see the register pages."""

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect("care:dashboard")
        return super().dispatch(request, *args, **kwargs)


# ------------------------------------------------------------------ small helpers
class TitleMixin:
    """Adds `title` to the template context."""

    title = ""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["title"] = self.title
        return context


class OwnClinicMixin:
    """Only show the logged-in admin's own clinic data (like 'only my tasks')."""

    @property
    def clinic(self):
        return self.request.user.profile.clinic

    def get_queryset(self):
        return super().get_queryset().filter(clinic=self.clinic)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["clinic"] = self.clinic
        return context


class ServiceFormMixin(TitleMixin):
    """Shared by the add and edit service pages: gives the form its clinic,
    sets the title and shows a success message."""

    success_message = ""

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["clinic"] = self.clinic
        return kwargs

    def form_valid(self, form):
        form.instance.clinic = self.clinic
        response = super().form_valid(form)
        messages.success(self.request, self.success_message.format(name=self.object.name))
        return response


class BookableClinicMixin:
    """Finds the clinic from the URL (`pk`) for the booking page."""

    def dispatch(self, request, *args, **kwargs):
        self.clinic = get_object_or_404(Clinic, pk=kwargs["pk"], is_active=True)
        if not self.clinic.services.filter(is_active=True).exists():
            messages.error(request, "This clinic has not listed any services yet.")
            return redirect("care:clinic_detail", pk=self.clinic.pk)
        return super().dispatch(request, *args, **kwargs)


class OwnAppointmentMixin:
    """Finds the patient's own appointment from the URL (`pk`) and checks it can
    still be changed."""

    denied_message = "This appointment can no longer be changed."

    def dispatch(self, request, *args, **kwargs):
        self.appointment = get_object_or_404(Appointment, pk=kwargs["pk"], patient=request.user)
        if not self.appointment.patient_can_change:
            messages.error(request, self.denied_message)
            return redirect("care:my_appointments")
        return super().dispatch(request, *args, **kwargs)
