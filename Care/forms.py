from datetime import timedelta

from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (BOOKING_WINDOW_DAYS, DISTRICT_CHOICES, WEEKDAYS, Appointment, Clinic,
                     Profile, Service, user_role)


# --------------------------------------------------------------------- accounts
class PatientLoginForm(AuthenticationForm):
    """Log in for patients (and the site admin). Clinic staff are refused."""

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if user_role(user) in ("staff", "unassigned"):
            raise ValidationError("This is a clinic staff account. Please use Staff log in.")


class StaffLoginForm(AuthenticationForm):
    """Clinic staff choose their clinic, then enter username and password."""

    clinic = forms.ModelChoiceField(queryset=Clinic.objects.order_by("name"),
                                    empty_label="Choose your clinic")
    field_order = ["clinic", "username", "password"]

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        clinic = self.cleaned_data.get("clinic")
        if user_role(user) != "staff" or (clinic and user.profile.clinic_id != clinic.pk):
            raise ValidationError("This account is not a staff account for the selected clinic.")


class PatientRegisterForm(UserCreationForm):
    phone = forms.CharField(max_length=20, required=False,
                            help_text="Optional. Helps the clinic reach you.")

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("first_name", "last_name", "username", "email")

    field_order = ["first_name", "last_name", "username", "email", "phone",
                   "password1", "password2"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
        self.fields["last_name"].required = True
        self.fields["email"].required = True
        self.fields["email"].help_text = "Appointment reminders are sent here."

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with this email already exists.")
        return email

    @transaction.atomic
    def save(self, commit=True):
        user = super().save(commit=True)
        Profile.objects.create(user=user, role=Profile.PATIENT,
                               phone=self.cleaned_data.get("phone", ""))
        return user


class ClinicRegisterForm(UserCreationForm):
    clinic_name = forms.CharField(max_length=120, label="Clinic name")
    district = forms.ChoiceField(choices=[("", "Choose a district")] + DISTRICT_CHOICES)
    sector = forms.CharField(max_length=120, label="Sector / address")
    clinic_phone = forms.CharField(max_length=20, label="Clinic phone", required=False)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("first_name", "last_name", "username", "email")

    field_order = ["clinic_name", "district", "sector", "clinic_phone",
                   "first_name", "last_name", "username", "email", "password1", "password2"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
        self.fields["last_name"].required = True
        self.fields["email"].required = True
        self.fields["first_name"].label = "Your first name"
        self.fields["last_name"].label = "Your last name"

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with this email already exists.")
        return email

    @transaction.atomic
    def save(self, commit=True):
        user = super().save(commit=True)
        clinic = Clinic.objects.create(
            name=self.cleaned_data["clinic_name"],
            district=self.cleaned_data["district"],
            sector=self.cleaned_data["sector"],
            phone=self.cleaned_data.get("clinic_phone", ""),
        )
        Profile.objects.create(user=user, role=Profile.STAFF, clinic=clinic)
        return user


# ----------------------------------------------------------------- clinic staff
class ClinicSettingsForm(forms.ModelForm):
    open_days = forms.MultipleChoiceField(
        choices=[(str(n), name) for n, name in WEEKDAYS],
        widget=forms.CheckboxSelectMultiple,
        label="Days we are open",
    )

    class Meta:
        model = Clinic
        fields = ["name", "district", "sector", "phone", "description",
                  "opening_time", "closing_time", "slot_minutes", "open_days", "is_active"]
        widgets = {
            "opening_time": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
            "closing_time": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
            "description": forms.Textarea(attrs={"rows": 3}),
        }
        labels = {"is_active": "Accept online bookings"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and not self.is_bound:
            self.initial["open_days"] = [str(d) for d in self.instance.open_day_list()]

    def clean_open_days(self):
        days = sorted(int(d) for d in self.cleaned_data["open_days"])
        return ",".join(str(d) for d in days)

    def clean(self):
        cleaned = super().clean()
        opening, closing = cleaned.get("opening_time"), cleaned.get("closing_time")
        if opening and closing and closing <= opening:
            raise ValidationError("Closing time must be later than opening time.")
        return cleaned


class ServiceForm(forms.ModelForm):
    class Meta:
        model = Service
        fields = ["name", "description", "price_rwf", "is_active"]
        labels = {"is_active": "Available for booking"}

    def __init__(self, *args, clinic=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.clinic = clinic

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        clash = Service.objects.filter(clinic=self.clinic, name__iexact=name)
        if self.instance.pk:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise ValidationError("Your clinic already has a service with this name.")
        return name


# ------------------------------------------------------------------ appointments
class AppointmentForm(forms.Form):
    """Used both to book a new appointment and to reschedule an existing one."""

    service = forms.ModelChoiceField(queryset=Service.objects.none(),
                                     empty_label="Choose a service")
    date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    time = forms.TimeField(
        widget=forms.HiddenInput,
        input_formats=["%H:%M", "%H:%M:%S"],
        error_messages={"required": "Pick a time slot for your visit."},
    )
    reason = forms.CharField(
        required=False, max_length=300, label="Reason for visit (optional)",
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "For example: cough for a week"}),
    )

    def __init__(self, *args, clinic, patient, instance=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.clinic, self.patient, self.instance = clinic, patient, instance
        self.fields["service"].queryset = clinic.services.filter(is_active=True)
        today = timezone.localdate()
        self.fields["date"].widget.attrs["min"] = today.isoformat()
        self.fields["date"].widget.attrs["max"] = (
            today + timedelta(days=BOOKING_WINDOW_DAYS)).isoformat()
        if instance is not None and not self.is_bound:
            self.initial.update({
                "service": instance.service_id,
                "date": instance.date.isoformat(),
                "time": instance.time.strftime("%H:%M"),
                "reason": instance.reason,
            })

    def clean(self):
        cleaned = super().clean()
        day, slot = cleaned.get("date"), cleaned.get("time")
        if not (day and slot):
            return cleaned

        today = timezone.localdate()
        if day < today:
            raise ValidationError("You cannot book a date in the past.")
        if day > today + timedelta(days=BOOKING_WINDOW_DAYS):
            raise ValidationError(f"You can book up to {BOOKING_WINDOW_DAYS} days ahead.")
        if not self.clinic.is_open_on(day):
            raise ValidationError(f"{self.clinic.name} is closed on {day:%A}s. "
                                  f"It opens on: {', '.join(self.clinic.open_day_names())}.")

        exclude_id = self.instance.pk if self.instance else None
        slots = {s["time"]: s["available"] for s in self.clinic.slots_for(day, exclude_id)}
        if slot not in slots:
            raise ValidationError("That time is not an available slot for this clinic.")
        if not slots[slot]:
            raise ValidationError("Sorry, that slot has just been taken. Please pick another.")

        # A patient cannot be in two places at once.
        clash = Appointment.objects.filter(patient=self.patient, date=day, time=slot).exclude(
            status="cancelled")
        if exclude_id:
            clash = clash.exclude(pk=exclude_id)
        if clash.exists():
            raise ValidationError("You already have another appointment at that time.")
        return cleaned
