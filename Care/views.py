"""
CareLink views: ALL class-based views (CBV), with mixins from mixins.py.

Flow of every page:  URL -> view class -> model (ORM) -> template.
"""
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import (CreateView, DeleteView, DetailView, FormView, ListView,
                                  TemplateView, UpdateView)

from .forms import (AppointmentForm, ClinicRegisterForm, ClinicSettingsForm, DoctorCommentForm,
                    PatientRegisterForm, ServiceForm, StaffProfileForm, TeamCreateForm,
                    TeamEditForm)
from .mixins import (BookableClinicMixin, ClinicAdminRequiredMixin, DoctorRequiredMixin,
                     OwnAppointmentMixin,
                     OwnClinicMixin, PatientRequiredMixin, RedirectLoggedInMixin,
                     ServiceFormMixin, StaffRequiredMixin, TitleMixin)
from .models import (DISTRICTS, STAFF_ACTIONS, Appointment, Clinic, Profile, Service,
                     user_role)

ACTIVE_STATUSES = (Appointment.PENDING, Appointment.CONFIRMED)


def _parse_date(value, default):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return default


# ============================================================ public pages
class HomeView(TemplateView):
    template_name = "Care/home.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        active = Clinic.objects.filter(is_active=True)
        context.update({
            "clinic_count": active.count(),
            "service_count": Service.objects.filter(is_active=True).count(),
            "booked_count": Appointment.objects.exclude(status="cancelled").count(),
            "districts": sorted(set(active.values_list("district", flat=True))),
            "featured": active.prefetch_related("services")[:3],
        })
        return context


class ClinicListView(ListView):
    model = Clinic
    template_name = "Care/clinic_list.html"
    paginate_by = 9

    def get_queryset(self):
        clinics = Clinic.objects.filter(is_active=True).prefetch_related("services")
        q = self.request.GET.get("q", "").strip()
        district = self.request.GET.get("district", "").strip()
        service = self.request.GET.get("service", "").strip()
        if q:
            clinics = clinics.filter(Q(name__icontains=q) | Q(sector__icontains=q))
        if district:
            clinics = clinics.filter(district=district)
        if service:
            clinics = clinics.filter(services__name__icontains=service,
                                     services__is_active=True)
        return clinics.distinct()

    def paginate_queryset(self, queryset, page_size):
        # A wrong page number shows the nearest page instead of an error.
        paginator = self.get_paginator(queryset, page_size)
        page = paginator.get_page(self.request.GET.get("page"))
        return paginator, page, page.object_list, page.has_other_pages()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        all_services = (Service.objects.filter(is_active=True, clinic__is_active=True)
                        .values_list("name", flat=True).distinct().order_by("name"))
        context.update({
            "page": context["page_obj"],
            "total": context["paginator"].count,
            "q": self.request.GET.get("q", "").strip(),
            "district": self.request.GET.get("district", "").strip(),
            "service": self.request.GET.get("service", "").strip(),
            "districts": DISTRICTS,
            "all_services": all_services,
        })
        return context


class ClinicDetailView(DetailView):
    model = Clinic
    template_name = "Care/clinic_detail.html"
    context_object_name = "clinic"

    def get_queryset(self):
        return Clinic.objects.filter(is_active=True)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        clinic = self.object
        today = timezone.localdate()
        # A quick look at the next open days so patients can see availability before booking.
        upcoming = []
        day = today
        while len(upcoming) < 5 and day <= today + timedelta(days=14):
            if clinic.is_open_on(day):
                upcoming.append({"date": day, "free": clinic.free_slot_count(day)})
            day += timedelta(days=1)
        context["services"] = clinic.services.filter(is_active=True)
        context["upcoming"] = upcoming
        return context


class AvailableSlotsView(View):
    """JSON endpoint used by the booking page to show live slot availability."""

    def get(self, request, pk):
        clinic = get_object_or_404(Clinic, pk=pk, is_active=True)
        day = _parse_date(request.GET.get("date"), None)
        if day is None:
            return JsonResponse({"error": "Choose a valid date."}, status=400)

        exclude = request.GET.get("exclude")
        exclude_id = int(exclude) if exclude and exclude.isdigit() else None

        if not clinic.is_open_on(day):
            message = f"{clinic.name} is closed on {day:%A}s."
        elif day < timezone.localdate():
            message = "That date has already passed."
        else:
            message = ""
        slots = clinic.slots_for(day, exclude_id)
        return JsonResponse({
            "date": day.isoformat(),
            "message": message if not slots else "",
            "free": sum(1 for s in slots if s["available"]),
            "slots": [{"time": s["time"].strftime("%H:%M"), "available": s["available"]}
                      for s in slots],
        })


# ============================================================ accounts
class PatientRegisterView(RedirectLoggedInMixin, FormView):
    form_class = PatientRegisterForm
    template_name = "Care/register.html"
    extra_context = {"mode": "patient"}
    success_url = reverse_lazy("care:clinic_list")

    def form_valid(self, form):
        user = form.save()
        login(self.request, user)
        messages.success(self.request, f"Welcome to CareLink, {user.first_name}! "
                                       "Find a clinic to book your first visit.")
        return super().form_valid(form)


class ClinicRegisterView(RedirectLoggedInMixin, FormView):
    form_class = ClinicRegisterForm
    template_name = "Care/register.html"
    extra_context = {"mode": "clinic"}
    success_url = reverse_lazy("care:clinic_settings")

    def form_valid(self, form):
        user = form.save()
        login(self.request, user)
        messages.success(self.request, "Your clinic is registered. Add your services and "
                                       "opening hours to start accepting bookings.")
        return super().form_valid(form)


# ============================================================ dashboards
class DashboardView(LoginRequiredMixin, TemplateView):
    """One address, two pages: patients and clinic staff see different dashboards."""

    def get(self, request, *args, **kwargs):
        role = user_role(request.user)
        if role == "admin":
            return redirect("admin:index")
        if role not in ("patient", "staff"):
            messages.error(request, "Your staff account is not linked to a clinic yet.")
            return redirect("care:home")
        return super().get(request, *args, **kwargs)

    def get_template_names(self):
        if user_role(self.request.user) == "patient":
            return ["Care/patient_dashboard.html"]
        return ["Care/staff_dashboard.html"]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if user_role(self.request.user) == "patient":
            context.update(self.patient_context())
        else:
            context.update(self.staff_context())
        return context

    def patient_context(self):
        today = timezone.localdate()
        upcoming = [a for a in (Appointment.objects.filter(
            patient=self.request.user, status__in=ACTIVE_STATUSES, date__gte=today)
            .select_related("clinic", "service")) if a.is_future]
        recent = (Appointment.objects.filter(patient=self.request.user)
                  .exclude(pk__in=[a.pk for a in upcoming])
                  .select_related("clinic", "service").order_by("-date", "-time")[:3])
        return {"upcoming": upcoming,
                "reminders": [a for a in upcoming if a.needs_reminder],
                "recent": recent, "today": today}

    def staff_context(self):
        profile = self.request.user.profile
        clinic = profile.clinic
        today = timezone.localdate()
        day = _parse_date(self.request.GET.get("date"), today)
        status = self.request.GET.get("status", "")

        day_qs = (clinic.appointments.filter(date=day)
                  .select_related("patient", "patient__profile", "service"))
        counts = {row["status"]: row["n"]
                  for row in day_qs.values("status").annotate(n=Count("id"))}
        appointments = (day_qs.filter(status=status)
                        if status in dict(Appointment.STATUS_CHOICES) else day_qs)
        week_total = (clinic.appointments.filter(date__range=(today, today + timedelta(days=6)))
                      .filter(status__in=ACTIVE_STATUSES).count())
        return {
            "staff_type": profile.staff_type,
            "staff_actions": STAFF_ACTIONS[profile.staff_type],
            "can_comment": profile.staff_type == Profile.DOCTOR,
            "clinic": clinic, "day": day, "is_today": day == today,
            "prev_day": day - timedelta(days=1), "next_day": day + timedelta(days=1),
            "appointments": appointments, "status": status,
            "counts": {name: counts.get(name, 0)
                       for name in ("pending", "confirmed", "completed", "cancelled")},
            "day_open": clinic.is_open_on(day),
            "free_slots": clinic.free_slot_count(day),
            "week_total": week_total,
            "service_count": clinic.services.filter(is_active=True).count(),
        }


# ============================================================ patient: appointments
class BookAppointmentView(LoginRequiredMixin, PatientRequiredMixin, BookableClinicMixin,
                          FormView):
    form_class = AppointmentForm
    template_name = "Care/book.html"
    success_url = reverse_lazy("care:my_appointments")

    def get_initial(self):
        service = self.request.GET.get("service")
        return {"service": service} if service else {}

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update(clinic=self.clinic, patient=self.request.user)
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(clinic=self.clinic, instance=None)
        return context

    def form_valid(self, form):
        try:
            with transaction.atomic():
                appointment = Appointment.objects.create(
                    patient=self.request.user, clinic=self.clinic, **form.cleaned_data)
        except IntegrityError:  # two people clicked the same slot at the same moment
            form.add_error(None, "Sorry, that slot has just been taken. Please pick another.")
            return self.form_invalid(form)
        messages.success(self.request, f"Appointment booked! Your appointment ID is {appointment.reference}. "
                                       "The clinic will confirm it shortly.")
        return super().form_valid(form)


class MyAppointmentsView(LoginRequiredMixin, PatientRequiredMixin, ListView):
    template_name = "Care/my_appointments.html"
    context_object_name = "appointments"

    def get_queryset(self):
        appointments = (Appointment.objects.filter(patient=self.request.user)
                        .select_related("clinic", "service").order_by("-date", "-time"))
        status = self.request.GET.get("status", "")
        if status in dict(Appointment.STATUS_CHOICES):
            appointments = appointments.filter(status=status)
        return appointments

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["status"] = self.request.GET.get("status", "")
        context["status_choices"] = Appointment.STATUS_CHOICES
        return context


class RescheduleAppointmentView(LoginRequiredMixin, PatientRequiredMixin, OwnAppointmentMixin,
                                FormView):
    form_class = AppointmentForm
    template_name = "Care/book.html"
    success_url = reverse_lazy("care:my_appointments")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update(clinic=self.appointment.clinic, patient=self.request.user,
                      instance=self.appointment)
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(clinic=self.appointment.clinic, instance=self.appointment)
        return context

    def form_valid(self, form):
        appointment = self.appointment
        try:
            with transaction.atomic():
                for field, value in form.cleaned_data.items():
                    setattr(appointment, field, value)
                appointment.status = Appointment.PENDING  # the clinic must confirm the new time
                appointment.reminder_sent = False
                appointment.save()
        except IntegrityError:
            form.add_error(None, "Sorry, that slot has just been taken. Please pick another.")
            return self.form_invalid(form)
        messages.success(self.request,
                         "Appointment rescheduled. Waiting for the clinic to confirm.")
        return super().form_valid(form)


class CancelAppointmentView(LoginRequiredMixin, PatientRequiredMixin, OwnAppointmentMixin,
                            TemplateView):
    template_name = "Care/appointment_confirm_cancel.html"
    denied_message = "This appointment can no longer be cancelled."

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["appointment"] = self.appointment
        return context

    def post(self, request, *args, **kwargs):
        self.appointment.status = Appointment.CANCELLED
        self.appointment.save()
        messages.success(request, "Appointment cancelled.")
        return redirect("care:my_appointments")


# ============================================================ staff
TRANSITIONS = {
    Appointment.PENDING: {"confirm": Appointment.CONFIRMED, "cancel": Appointment.CANCELLED},
    Appointment.CONFIRMED: {"complete": Appointment.COMPLETED, "cancel": Appointment.CANCELLED},
}


class StaffAppointmentActionView(LoginRequiredMixin, StaffRequiredMixin, View):
    """The Confirm / Mark completed / Cancel buttons (POST only)."""

    http_method_names = ["post"]

    def post(self, request, pk, action):
        profile = request.user.profile
        if action not in STAFF_ACTIONS[profile.staff_type]:
            raise PermissionDenied
        appointment = get_object_or_404(Appointment, pk=pk, clinic=profile.clinic)  # own clinic only
        new_status = TRANSITIONS.get(appointment.status, {}).get(action)
        day = appointment.date.isoformat()
        if new_status is None:
            messages.error(request, f"You cannot {action} a "
                                    f"{appointment.get_status_display().lower()} appointment.")
        else:
            appointment.status = new_status
            appointment.save()
            name = appointment.patient.get_full_name() or appointment.patient.username
            messages.success(request, f"Appointment for {name} is now {new_status}.")
        return redirect(f"{reverse('care:dashboard')}?date={day}")


class AppointmentCommentView(LoginRequiredMixin, DoctorRequiredMixin, TitleMixin, UpdateView):
    """A doctor writes (or edits) a comment on a COMPLETED appointment of their clinic."""

    form_class = DoctorCommentForm
    template_name = "Care/staff_form.html"
    title = "Comment for the patient"

    def get_queryset(self):
        return Appointment.objects.filter(clinic=self.request.user.profile.clinic,
                                          status=Appointment.COMPLETED)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        a = self.object
        name = a.patient.get_full_name() or a.patient.username
        context["subtitle"] = f"{a.reference}: {name}, {a.service.name if a.service else '-'}, {a.date:%d %b %Y}"
        return context

    def form_valid(self, form):
        form.instance.commented_by = self.request.user
        form.instance.commented_at = timezone.now()
        response = super().form_valid(form)
        messages.success(self.request, "Comment saved. The patient can now see it.")
        return response

    def get_success_url(self):
        return f"{reverse('care:dashboard')}?date={self.object.date.isoformat()}"


class ClinicSettingsView(LoginRequiredMixin, ClinicAdminRequiredMixin, SuccessMessageMixin,
                         UpdateView):
    form_class = ClinicSettingsForm
    template_name = "Care/clinic_settings.html"
    success_url = reverse_lazy("care:clinic_settings")
    success_message = "Clinic details and opening hours saved."

    def get_object(self, queryset=None):
        return self.request.user.profile.clinic


# ---- Services: CRUD (Read, Create, Update, Delete) with mixins
class ServiceListView(LoginRequiredMixin, ClinicAdminRequiredMixin, OwnClinicMixin, ListView):
    model = Service
    template_name = "Care/service_list.html"
    context_object_name = "services"


class ServiceCreateView(LoginRequiredMixin, ClinicAdminRequiredMixin, ServiceFormMixin,
                        OwnClinicMixin, CreateView):
    model = Service
    form_class = ServiceForm
    template_name = "Care/service_form.html"
    success_url = reverse_lazy("care:service_list")
    title = "Add a service"
    success_message = "Service \u201c{name}\u201d added."


class ServiceUpdateView(LoginRequiredMixin, ClinicAdminRequiredMixin, ServiceFormMixin,
                        OwnClinicMixin, UpdateView):
    model = Service
    form_class = ServiceForm
    template_name = "Care/service_form.html"
    success_url = reverse_lazy("care:service_list")
    title = "Edit service"
    success_message = "Service \u201c{name}\u201d updated."


class ServiceDeleteView(LoginRequiredMixin, ClinicAdminRequiredMixin, OwnClinicMixin,
                        DeleteView):
    model = Service
    template_name = "Care/service_confirm_delete.html"
    success_url = reverse_lazy("care:service_list")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Service removed.")
        return response


# ============================================================ staff accounts
class StaffProfileView(LoginRequiredMixin, StaffRequiredMixin, TitleMixin, SuccessMessageMixin,
                       UpdateView):
    """Every staff member edits their own profile here."""

    form_class = StaffProfileForm
    template_name = "Care/staff_form.html"
    success_url = reverse_lazy("care:staff_profile")
    success_message = "Your profile is saved."
    title = "My profile"

    def get_object(self, queryset=None):
        return self.request.user.profile


class TeamListView(LoginRequiredMixin, ClinicAdminRequiredMixin, ListView):
    template_name = "Care/team_list.html"
    context_object_name = "members"

    def get_queryset(self):
        return (self.request.user.profile.clinic.staff_members.filter(role=Profile.STAFF)
                .select_related("user").order_by("staff_type", "user__first_name"))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["clinic"] = self.request.user.profile.clinic
        return context


class TeamCreateView(LoginRequiredMixin, ClinicAdminRequiredMixin, TitleMixin, CreateView):
    form_class = TeamCreateForm
    template_name = "Care/staff_form.html"
    success_url = reverse_lazy("care:team_list")
    title = "Add a team member"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["clinic"] = self.request.user.profile.clinic
        return kwargs

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, f"Account \u201c{self.object.username}\u201d created.")
        return response


class TeamUpdateView(LoginRequiredMixin, ClinicAdminRequiredMixin, TitleMixin,
                     SuccessMessageMixin, UpdateView):
    form_class = TeamEditForm
    template_name = "Care/staff_form.html"
    success_url = reverse_lazy("care:team_list")
    success_message = "Account updated."
    title = "Edit team member"

    def get_queryset(self):
        # only doctors and receptionists of the admin's own clinic
        return Profile.objects.filter(
            clinic=self.request.user.profile.clinic, role=Profile.STAFF,
            staff_type__in=[Profile.DOCTOR, Profile.RECEPTIONIST])
