"""
CareLink views (function-based, as taught in the course).

Flow of every page:  URL -> view -> model (ORM) -> template.
"""
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .decorators import clinic_admin_required, patient_required, staff_required
from .forms import (AppointmentForm, ClinicRegisterForm, ClinicSettingsForm,
                    PatientRegisterForm, ServiceForm, StaffProfileForm, TeamCreateForm,
                    TeamEditForm)
from .models import (DISTRICTS, STAFF_ACTIONS, Appointment, Clinic, Profile, Service,
                     user_role)
from .notifications import notify_patient

ACTIVE_STATUSES = (Appointment.PENDING, Appointment.CONFIRMED)


def _parse_date(value, default):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return default


# ============================================================ public pages
def home(request):
    context = {
        "clinic_count": Clinic.objects.filter(is_active=True).count(),
        "service_count": Service.objects.filter(is_active=True).count(),
        "booked_count": Appointment.objects.exclude(status="cancelled").count(),
        "districts": sorted(set(Clinic.objects.filter(is_active=True)
                                .values_list("district", flat=True))),
        "featured": Clinic.objects.filter(is_active=True).prefetch_related("services")[:3],
    }
    return render(request, "Care/home.html", context)


def clinic_list(request):
    clinics = Clinic.objects.filter(is_active=True).prefetch_related("services")
    q = request.GET.get("q", "").strip()
    district = request.GET.get("district", "").strip()
    service = request.GET.get("service", "").strip()

    if q:
        clinics = clinics.filter(Q(name__icontains=q) | Q(sector__icontains=q))
    if district:
        clinics = clinics.filter(district=district)
    if service:
        clinics = clinics.filter(services__name__icontains=service,
                                 services__is_active=True)
    clinics = clinics.distinct()

    page = Paginator(clinics, 9).get_page(request.GET.get("page"))
    all_services = (Service.objects.filter(is_active=True, clinic__is_active=True)
                    .values_list("name", flat=True).distinct().order_by("name"))
    return render(request, "Care/clinic_list.html", {
        "page": page, "q": q, "district": district, "service": service,
        "districts": DISTRICTS, "all_services": all_services,
        "total": clinics.count(),
    })


def clinic_detail(request, pk):
    clinic = get_object_or_404(Clinic, pk=pk, is_active=True)
    today = timezone.localdate()
    # A quick look at the next open days so patients can see availability before booking.
    upcoming = []
    day = today
    while len(upcoming) < 5 and day <= today + timedelta(days=14):
        if clinic.is_open_on(day):
            upcoming.append({"date": day, "free": clinic.free_slot_count(day)})
        day += timedelta(days=1)
    return render(request, "Care/clinic_detail.html", {
        "clinic": clinic,
        "services": clinic.services.filter(is_active=True),
        "upcoming": upcoming,
    })


def available_slots(request, pk):
    """JSON endpoint used by the booking page to show live slot availability."""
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
def register_patient(request):
    if request.user.is_authenticated:
        return redirect("care:dashboard")
    form = PatientRegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, f"Welcome to CareLink, {user.first_name}! Find a clinic to book your first visit.")
        return redirect("care:clinic_list")
    return render(request, "Care/register.html", {"form": form, "mode": "patient"})


def register_clinic(request):
    if request.user.is_authenticated:
        return redirect("care:dashboard")
    form = ClinicRegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, "Your clinic is registered. Add your services and opening hours to start accepting bookings.")
        return redirect("care:clinic_settings")
    return render(request, "Care/register.html", {"form": form, "mode": "clinic"})


# ============================================================ dashboards
@login_required
def dashboard(request):
    role = user_role(request.user)
    if role == "patient":
        return _patient_dashboard(request)
    if role == "staff":
        return _staff_dashboard(request)
    if role == "admin":
        return redirect("admin:index")
    messages.error(request, "Your staff account is not linked to a clinic yet.")
    return redirect("care:home")


def _patient_dashboard(request):
    today = timezone.localdate()
    upcoming = [a for a in (Appointment.objects.filter(
        patient=request.user, status__in=ACTIVE_STATUSES, date__gte=today)
        .select_related("clinic", "service")) if a.is_future]
    recent = (Appointment.objects.filter(patient=request.user)
              .exclude(pk__in=[a.pk for a in upcoming])
              .select_related("clinic", "service").order_by("-date", "-time")[:3])
    return render(request, "Care/patient_dashboard.html", {
        "upcoming": upcoming,
        "reminders": [a for a in upcoming if a.needs_reminder],
        "recent": recent,
        "today": today,
    })


def _staff_dashboard(request):
    clinic = request.user.profile.clinic
    today = timezone.localdate()
    day = _parse_date(request.GET.get("date"), today)
    status = request.GET.get("status", "")

    day_qs = (clinic.appointments.filter(date=day)
              .select_related("patient", "patient__profile", "service"))
    counts = {row["status"]: row["n"] for row in day_qs.values("status").annotate(n=Count("id"))}
    appointments = day_qs.filter(status=status) if status in dict(Appointment.STATUS_CHOICES) else day_qs

    week_total = (clinic.appointments.filter(date__range=(today, today + timedelta(days=6)))
                  .filter(status__in=ACTIVE_STATUSES).count())
    return render(request, "Care/staff_dashboard.html", {
        "clinic": clinic, "day": day, "is_today": day == today,
        "prev_day": day - timedelta(days=1), "next_day": day + timedelta(days=1),
        "appointments": appointments, "status": status,
        "counts": {
            "pending": counts.get("pending", 0), "confirmed": counts.get("confirmed", 0),
            "completed": counts.get("completed", 0), "cancelled": counts.get("cancelled", 0),
        },
        "day_open": clinic.is_open_on(day),
        "free_slots": clinic.free_slot_count(day),
        "week_total": week_total,
        "service_count": clinic.services.filter(is_active=True).count(),
    })


# ============================================================ patient: appointments
@patient_required
def book_appointment(request, pk):
    clinic = get_object_or_404(Clinic, pk=pk, is_active=True)
    if not clinic.services.filter(is_active=True).exists():
        messages.error(request, "This clinic has not listed any services yet.")
        return redirect("care:clinic_detail", pk=clinic.pk)

    initial = {"service": request.GET.get("service")} if request.GET.get("service") else None
    form = AppointmentForm(request.POST or None, clinic=clinic, patient=request.user,
                           initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                appointment = Appointment.objects.create(
                    patient=request.user, clinic=clinic, **form.cleaned_data)
        except IntegrityError:  # two people clicked the same slot at the same moment
            form.add_error(None, "Sorry, that slot has just been taken. Please pick another.")
        else:
            notify_patient(appointment, "Your CareLink appointment request",
                           "Your appointment request was received. The clinic will confirm it soon.")
            messages.success(request, "Appointment booked! The clinic will confirm it shortly.")
            return redirect("care:my_appointments")
    return render(request, "Care/book.html", {"form": form, "clinic": clinic, "instance": None})


@patient_required
def my_appointments(request):
    status = request.GET.get("status", "")
    appointments = (Appointment.objects.filter(patient=request.user)
                    .select_related("clinic", "service").order_by("-date", "-time"))
    if status in dict(Appointment.STATUS_CHOICES):
        appointments = appointments.filter(status=status)
    return render(request, "Care/my_appointments.html", {
        "appointments": appointments, "status": status,
        "status_choices": Appointment.STATUS_CHOICES,
    })


@patient_required
def reschedule_appointment(request, pk):
    appointment = get_object_or_404(Appointment, pk=pk, patient=request.user)
    if not appointment.patient_can_change:
        messages.error(request, "This appointment can no longer be changed.")
        return redirect("care:my_appointments")

    clinic = appointment.clinic
    form = AppointmentForm(request.POST or None, clinic=clinic, patient=request.user,
                           instance=appointment)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                for field, value in form.cleaned_data.items():
                    setattr(appointment, field, value)
                appointment.status = Appointment.PENDING  # the clinic must confirm the new time
                appointment.reminder_sent = False
                appointment.save()
        except IntegrityError:
            form.add_error(None, "Sorry, that slot has just been taken. Please pick another.")
        else:
            notify_patient(appointment, "Your CareLink appointment was rescheduled",
                           "Your appointment was moved. The clinic will confirm the new time.")
            messages.success(request, "Appointment rescheduled. Waiting for the clinic to confirm.")
            return redirect("care:my_appointments")
    return render(request, "Care/book.html", {"form": form, "clinic": clinic,
                                              "instance": appointment})


@patient_required
def cancel_appointment(request, pk):
    appointment = get_object_or_404(Appointment, pk=pk, patient=request.user)
    if not appointment.patient_can_change:
        messages.error(request, "This appointment can no longer be cancelled.")
        return redirect("care:my_appointments")
    if request.method == "POST":
        appointment.status = Appointment.CANCELLED
        appointment.save()
        notify_patient(appointment, "Your CareLink appointment was cancelled",
                       "You cancelled this appointment. The slot is now free for others.")
        messages.success(request, "Appointment cancelled.")
        return redirect("care:my_appointments")
    return render(request, "Care/appointment_confirm_cancel.html", {"appointment": appointment})


# ============================================================ staff
TRANSITIONS = {
    Appointment.PENDING: {"confirm": Appointment.CONFIRMED, "cancel": Appointment.CANCELLED},
    Appointment.CONFIRMED: {"complete": Appointment.COMPLETED, "cancel": Appointment.CANCELLED},
}
ACTION_TEXT = {
    "confirm": "Your appointment has been confirmed by the clinic. We look forward to seeing you.",
    "complete": "Your visit is marked as completed. Thank you for choosing us.",
    "cancel": "Unfortunately the clinic had to cancel this appointment. Please book another time.",
}


@staff_required
@require_POST
def staff_appointment_action(request, pk, action):
    clinic = request.user.profile.clinic
    if action not in STAFF_ACTIONS[request.user.profile.staff_type]:
        raise PermissionDenied
    appointment = get_object_or_404(Appointment, pk=pk, clinic=clinic)  # own clinic only
    new_status = TRANSITIONS.get(appointment.status, {}).get(action)
    day = appointment.date.isoformat()
    if new_status is None:
        messages.error(request, f"You cannot {action} a {appointment.get_status_display().lower()} appointment.")
    else:
        appointment.status = new_status
        appointment.save()
        notify_patient(appointment, f"CareLink appointment {new_status}", ACTION_TEXT[action])
        messages.success(request, f"Appointment for {appointment.patient.get_full_name() or appointment.patient.username} is now {new_status}.")
    return redirect(f"{reverse('care:dashboard')}?date={day}")


@clinic_admin_required
def clinic_settings(request):
    clinic = request.user.profile.clinic
    form = ClinicSettingsForm(request.POST or None, instance=clinic)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Clinic details and opening hours saved.")
        return redirect("care:clinic_settings")
    return render(request, "Care/clinic_settings.html", {"form": form, "clinic": clinic})


@clinic_admin_required
def service_list(request):
    clinic = request.user.profile.clinic
    return render(request, "Care/service_list.html", {
        "clinic": clinic, "services": clinic.services.all()})


@clinic_admin_required
def service_create(request):
    clinic = request.user.profile.clinic
    form = ServiceForm(request.POST or None, clinic=clinic)
    if request.method == "POST" and form.is_valid():
        service = form.save(commit=False)
        service.clinic = clinic
        service.save()
        messages.success(request, f"Service “{service.name}” added.")
        return redirect("care:service_list")
    return render(request, "Care/service_form.html", {"form": form, "title": "Add a service"})


@clinic_admin_required
def service_update(request, pk):
    service = get_object_or_404(Service, pk=pk, clinic=request.user.profile.clinic)
    form = ServiceForm(request.POST or None, instance=service, clinic=service.clinic)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Service updated.")
        return redirect("care:service_list")
    return render(request, "Care/service_form.html", {"form": form, "title": "Edit service"})


@clinic_admin_required
def service_delete(request, pk):
    service = get_object_or_404(Service, pk=pk, clinic=request.user.profile.clinic)
    if request.method == "POST":
        service.delete()
        messages.success(request, "Service removed.")
        return redirect("care:service_list")
    return render(request, "Care/service_confirm_delete.html", {"service": service})


# ============================================================ staff accounts
@staff_required
def staff_profile(request):
    form = StaffProfileForm(request.POST or None, instance=request.user.profile)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your profile is saved.")
        return redirect("care:staff_profile")
    return render(request, "Care/staff_form.html", {"form": form, "title": "My profile"})


@clinic_admin_required
def team_list(request):
    clinic = request.user.profile.clinic
    return render(request, "Care/team_list.html", {
        "clinic": clinic,
        "members": clinic.staff_members.filter(role=Profile.STAFF)
        .select_related("user").order_by("staff_type", "user__first_name"),
    })


@clinic_admin_required
def team_add(request):
    form = TeamCreateForm(request.POST or None, clinic=request.user.profile.clinic)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        messages.success(request, f"Account “{user.username}” created.")
        return redirect("care:team_list")
    return render(request, "Care/staff_form.html", {"form": form, "title": "Add a team member"})


@clinic_admin_required
def team_edit(request, pk):
    # only doctors and receptionists of the admin's own clinic
    member = get_object_or_404(
        Profile, pk=pk, clinic=request.user.profile.clinic, role=Profile.STAFF,
        staff_type__in=[Profile.DOCTOR, Profile.RECEPTIONIST])
    form = TeamEditForm(request.POST or None, instance=member)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Account updated.")
        return redirect("care:team_list")
    return render(request, "Care/staff_form.html", {"form": form, "title": "Edit team member"})
