from datetime import timedelta

from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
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
    staff_type = forms.ChoiceField(label="I am a",
                                   choices=[("", "Choose your role")] + Profile.STAFF_TYPE_CHOICES)
    field_order = ["clinic", "staff_type", "username", "password"]

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        clinic = self.cleaned_data.get("clinic")
        staff_type = self.cleaned_data.get("staff_type")
        if (user_role(user) != "staff" or (clinic and user.profile.clinic_id != clinic.pk)
                or (staff_type and user.profile.staff_type != staff_type)):
            raise ValidationError("This account does not match the selected clinic and role.")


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
        self.fields["email"].help_text = "Your contact email."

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
class StaffProfileForm(forms.ModelForm):
    """A staff member's own details."""

    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField()

    class Meta:
        model = Profile
        fields = ["phone", "specialization", "bio"]
        widgets = {"bio": forms.Textarea(attrs={"rows": 3})}

    field_order = ["first_name", "last_name", "email", "phone", "specialization", "bio"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.order_fields(self.field_order)
        if self.instance.pk:
            for name in ("first_name", "last_name", "email"):
                self.initial[name] = getattr(self.instance.user, name)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        others = User.objects.filter(email__iexact=email)
        if self.instance.pk:
            others = others.exclude(pk=self.instance.user_id)
        if others.exists():
            raise ValidationError("An account with this email already exists.")
        return email

    @transaction.atomic
    def save(self):
        profile = super().save()
        for name in ("first_name", "last_name", "email"):
            setattr(profile.user, name, self.cleaned_data[name])
        profile.user.save()
        return profile


TEAM_TYPES = [(Profile.DOCTOR, "Doctor"), (Profile.RECEPTIONIST, "Receptionist")]


class DoctorCommentForm(forms.ModelForm):
    """The doctor's comment on a completed appointment (the patient can read it)."""

    class Meta:
        model = Appointment
        fields = ["doctor_comment"]
        labels = {"doctor_comment": "Comment for the patient"}
        widgets = {"doctor_comment": forms.Textarea(attrs={"rows": 6})}

    def clean_doctor_comment(self):
        comment = self.cleaned_data["doctor_comment"].strip()
        if not comment:
            raise ValidationError("Please write a comment.")
        return comment


class TeamCreateForm(UserCreationForm):
    """Used by a clinic admin to create a doctor or receptionist account."""

    staff_type = forms.ChoiceField(choices=TEAM_TYPES, label="Role")
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    phone = forms.CharField(max_length=20, required=False)
    specialization = forms.CharField(max_length=100, required=False,
                                     help_text="For doctors, e.g. Dentist.")
    bio = forms.CharField(max_length=500, required=False, label="About / qualifications",
                          widget=forms.Textarea(attrs={"rows": 3}))

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("first_name", "last_name", "username", "email")

    field_order = ["staff_type", "first_name", "last_name", "username", "email", "phone",
                   "specialization", "bio", "password1", "password2"]

    def __init__(self, *args, clinic, **kwargs):
        super().__init__(*args, **kwargs)
        self.clinic = clinic

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with this email already exists.")
        return email

    @transaction.atomic
    def save(self, commit=True):
        user = super().save(commit=True)
        data = self.cleaned_data
        Profile.objects.create(
            user=user, role=Profile.STAFF, clinic=self.clinic, staff_type=data["staff_type"],
            phone=data["phone"], specialization=data["specialization"], bio=data["bio"])
        return user


class TeamEditForm(StaffProfileForm):
    staff_type = forms.ChoiceField(choices=TEAM_TYPES, label="Role")
    is_active = forms.BooleanField(required=False, label="Account can log in")
    new_password = forms.CharField(required=False, widget=forms.PasswordInput,
                                   help_text="Leave empty to keep the current password.")

    field_order = ["staff_type"] + StaffProfileForm.field_order + ["new_password", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["staff_type"] = self.instance.staff_type
        self.initial["is_active"] = self.instance.user.is_active

    def clean_new_password(self):
        password = self.cleaned_data["new_password"]
        if password:
            validate_password(password, self.instance.user)
        return password

    @transaction.atomic
    def save(self):
        self.instance.staff_type = self.cleaned_data["staff_type"]
        self.instance.user.is_active = self.cleaned_data["is_active"]
        if self.cleaned_data["new_password"]:
            self.instance.user.set_password(self.cleaned_data["new_password"])
        return super().save()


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
