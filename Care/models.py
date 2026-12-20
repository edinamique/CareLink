from datetime import datetime, timedelta

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

DISTRICTS = [
    "Bugesera", "Burera", "Gakenke", "Gasabo", "Gatsibo", "Gicumbi",
    "Gisagara", "Huye", "Kamonyi", "Karongi", "Kayonza", "Kicukiro",
    "Kirehe", "Muhanga", "Musanze", "Ngoma", "Ngororero", "Nyabihu",
    "Nyagatare", "Nyamagabe", "Nyamasheke", "Nyanza", "Nyarugenge",
    "Nyaruguru", "Rubavu", "Ruhango", "Rulindo", "Rusizi", "Rutsiro",
    "Rwamagana",
]
DISTRICT_CHOICES = [(d, d) for d in DISTRICTS]

WEEKDAYS = [
    (0, "Monday"), (1, "Tuesday"), (2, "Wednesday"), (3, "Thursday"),
    (4, "Friday"), (5, "Saturday"), (6, "Sunday"),
]

BOOKING_WINDOW_DAYS = 60  # how far ahead a patient may book


class Clinic(models.Model):
    """A clinic that offers services and accepts appointments."""

    SLOT_CHOICES = [(15, "15 minutes"), (20, "20 minutes"), (30, "30 minutes"),
                    (45, "45 minutes"), (60, "60 minutes")]

    name = models.CharField(max_length=120)
    district = models.CharField(max_length=40, choices=DISTRICT_CHOICES)
    sector = models.CharField("Sector / address", max_length=120)
    phone = models.CharField(max_length=20, blank=True)
    description = models.TextField(blank=True)
    opening_time = models.TimeField(default=datetime.strptime("08:00", "%H:%M").time())
    closing_time = models.TimeField(default=datetime.strptime("17:00", "%H:%M").time())
    slot_minutes = models.PositiveSmallIntegerField(
        "Appointment length", choices=SLOT_CHOICES, default=30
    )
    # Weekday numbers (Monday=0) stored as "0,1,2,3,4"
    open_days = models.CharField(max_length=20, default="0,1,2,3,4")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.district})"

    # ---- opening days -------------------------------------------------
    def open_day_list(self):
        return [int(d) for d in self.open_days.split(",") if d.strip() != ""]

    def open_day_names(self):
        names = dict(WEEKDAYS)
        return [names[d][:3] for d in sorted(self.open_day_list())]

    def is_open_on(self, day):
        return day.weekday() in self.open_day_list()

    # ---- slot availability (the heart of the double-booking protection) --
    def slots_for(self, day, exclude_id=None):
        """
        Return the time slots of `day` as a list of
        {"time": datetime.time, "available": bool}.
        Past slots (and past days) are left out. Cancelled bookings free
        their slot again. `exclude_id` lets a patient keep their own slot
        while rescheduling.
        """
        today = timezone.localdate()
        if day < today or not self.is_open_on(day):
            return []

        now = timezone.localtime()
        taken_qs = self.appointments.filter(date=day).exclude(status="cancelled")
        if exclude_id:
            taken_qs = taken_qs.exclude(pk=exclude_id)
        taken = set(taken_qs.values_list("time", flat=True))

        step = timedelta(minutes=self.slot_minutes)
        current = datetime.combine(day, self.opening_time)
        end = datetime.combine(day, self.closing_time)
        slots = []
        while current + step <= end:
            slot_time = current.time().replace(second=0, microsecond=0)
            in_past = day == today and slot_time <= now.time()
            if not in_past:
                slots.append({"time": slot_time, "available": slot_time not in taken})
            current += step
        return slots

    def free_slot_count(self, day):
        return sum(1 for s in self.slots_for(day) if s["available"])


class Service(models.Model):
    """Something a clinic offers, e.g. General consultation."""

    clinic = models.ForeignKey(Clinic, on_delete=models.CASCADE, related_name="services")
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=250, blank=True)
    price_rwf = models.PositiveIntegerField("Price (RWF)", default=0,
                                            help_text="Use 0 if the price is given at the clinic.")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["clinic", "name"], name="unique_service_per_clinic"),
        ]

    def __str__(self):
        return f"{self.name} - {self.clinic.name}"


class Profile(models.Model):
    """Extends Django's User with a role (patient or clinic staff)."""

    PATIENT = "patient"
    STAFF = "staff"
    ROLE_CHOICES = [(PATIENT, "Patient"), (STAFF, "Clinic staff")]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default=PATIENT)
    phone = models.CharField(max_length=20, blank=True)
    ADMIN, DOCTOR, RECEPTIONIST = "admin", "doctor", "receptionist"
    STAFF_TYPE_CHOICES = [(DOCTOR, "Doctor"), (RECEPTIONIST, "Receptionist"),
                          (ADMIN, "Clinic admin")]

    staff_type = models.CharField(max_length=12, choices=STAFF_TYPE_CHOICES, default=ADMIN,
                                  help_text="Only for clinic staff.")
    specialization = models.CharField(max_length=100, blank=True)
    bio = models.TextField("About / qualifications", max_length=500, blank=True)
    clinic = models.ForeignKey(Clinic, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="staff_members",
                               help_text="Only for clinic staff.")

    def __str__(self):
        return f"{self.user.username} ({self.get_role_display()})"

    def clean(self):
        if self.role == self.STAFF and not self.clinic_id:
            raise ValidationError({"clinic": "Clinic staff must belong to a clinic."})


STAFF_ACTIONS = {
    Profile.ADMIN: {"confirm", "complete", "cancel"},
    Profile.RECEPTIONIST: {"confirm", "cancel"},
    Profile.DOCTOR: {"complete"},
}


def user_role(user):
    """'patient', 'staff', 'admin' or 'unassigned' for any authenticated user."""
    try:
        profile = user.profile
    except Profile.DoesNotExist:
        return "admin" if user.is_superuser else "patient"
    if profile.role == Profile.STAFF:
        return "staff" if profile.clinic_id else "unassigned"
    return "patient"


class Appointment(models.Model):
    PENDING, CONFIRMED, COMPLETED, CANCELLED = "pending", "confirmed", "completed", "cancelled"
    STATUS_CHOICES = [
        (PENDING, "Pending"), (CONFIRMED, "Confirmed"),
        (COMPLETED, "Completed"), (CANCELLED, "Cancelled"),
    ]

    patient = models.ForeignKey(User, on_delete=models.CASCADE, related_name="appointments")
    clinic = models.ForeignKey(Clinic, on_delete=models.CASCADE, related_name="appointments")
    service = models.ForeignKey(Service, null=True, on_delete=models.SET_NULL,
                                related_name="appointments")
    date = models.DateField()
    time = models.TimeField()
    reason = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)
    reminder_sent = models.BooleanField(default=False)
    doctor_comment = models.TextField("Doctor's comment", max_length=1000, blank=True)
    commented_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="comments_written")
    commented_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date", "time"]
        constraints = [
            # Database-level guarantee: one active booking per clinic, date and time.
            models.UniqueConstraint(
                fields=["clinic", "date", "time"],
                condition=~Q(status="cancelled"),
                name="no_double_booking",
            ),
        ]

    def __str__(self):
        return f"{self.patient.username} @ {self.clinic.name} {self.date} {self.time:%H:%M}"

    @property
    def reference(self):
        """The appointment ID shown to the patient, made automatically, e.g. CL-00012."""
        return f"CL-{self.pk:05d}"
                                                             
    @property
    def starts_at(self):
        return timezone.make_aware(datetime.combine(self.date, self.time))

    @property
    def is_future(self):
        return self.starts_at > timezone.now()

    @property
    def patient_can_change(self):
        """Patients may reschedule or cancel only active, future appointments."""
        return self.status in (self.PENDING, self.CONFIRMED) and self.is_future

    @property
    def needs_reminder(self):
        """True when the visit is within the next 24 hours (shown on the dashboard)."""
        return (self.status in (self.PENDING, self.CONFIRMED)
                and timezone.now() < self.starts_at <= timezone.now() + timedelta(hours=24))
