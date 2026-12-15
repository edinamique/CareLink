from datetime import time, timedelta

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Appointment, Clinic, Profile, Service


def make_clinic(name="Test Clinic", days="0,1,2,3,4,5,6"):
    clinic = Clinic.objects.create(
        name=name, district="Gasabo", sector="Kimironko", open_days=days,
        opening_time=time(8, 0), closing_time=time(10, 0), slot_minutes=30)
    Service.objects.create(clinic=clinic, name="General consultation")
    return clinic


def make_patient(username="alice"):
    user = User.objects.create_user(username, f"{username}@example.com", "pass12345",
                                    first_name=username.title())
    Profile.objects.create(user=user, role=Profile.PATIENT)
    return user


def make_staff(clinic, username="staff"):
    user = User.objects.create_user(username, f"{username}@example.com", "pass12345")
    Profile.objects.create(user=user, role=Profile.STAFF, clinic=clinic)
    return user


def future_day(days=3):
    return timezone.localdate() + timedelta(days=days)


class SlotTests(TestCase):
    def setUp(self):
        self.clinic = make_clinic()
        self.patient = make_patient()
        self.day = future_day()

    def test_slots_cover_opening_hours(self):
        times = [s["time"] for s in self.clinic.slots_for(self.day)]
        self.assertEqual(times, [time(8, 0), time(8, 30), time(9, 0), time(9, 30)])

    def test_booked_slot_is_unavailable_and_cancelled_slot_is_free(self):
        appt = Appointment.objects.create(patient=self.patient, clinic=self.clinic,
                                          service=self.clinic.services.first(),
                                          date=self.day, time=time(8, 30))
        slots = {s["time"]: s["available"] for s in self.clinic.slots_for(self.day)}
        self.assertFalse(slots[time(8, 30)])
        appt.status = "cancelled"
        appt.save()
        slots = {s["time"]: s["available"] for s in self.clinic.slots_for(self.day)}
        self.assertTrue(slots[time(8, 30)])

    def test_closed_day_has_no_slots(self):
        clinic = make_clinic("Weekday Clinic", days="0,1,2,3,4")
        day = future_day()
        while day.weekday() != 6:  # find a Sunday
            day += timedelta(days=1)
        self.assertEqual(clinic.slots_for(day), [])

    def test_past_day_has_no_slots(self):
        self.assertEqual(self.clinic.slots_for(timezone.localdate() - timedelta(days=1)), [])

    def test_database_blocks_double_booking(self):
        kwargs = dict(clinic=self.clinic, service=self.clinic.services.first(),
                      date=self.day, time=time(9, 0))
        Appointment.objects.create(patient=self.patient, **kwargs)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Appointment.objects.create(patient=make_patient("bob"), **kwargs)


class PatientFlowTests(TestCase):
    def setUp(self):
        self.clinic = make_clinic()
        self.service = self.clinic.services.first()
        self.patient = make_patient()
        self.client.login(username="alice", password="pass12345")
        self.day = future_day()

    def book(self, slot="09:00"):
        return self.client.post(reverse("care:book", args=[self.clinic.pk]), {
            "service": self.service.pk, "date": self.day.isoformat(), "time": slot, "reason": "Cough"})

    def test_patient_can_book(self):
        response = self.book()
        self.assertRedirects(response, reverse("care:my_appointments"))
        appt = Appointment.objects.get()
        self.assertEqual((appt.patient, appt.status), (self.patient, "pending"))

    def test_second_patient_cannot_take_same_slot(self):
        self.book()
        self.client.logout()
        make_patient("bob")
        self.client.login(username="bob", password="pass12345")
        response = self.book()
        self.assertEqual(response.status_code, 200)       # form redisplayed with an error
        self.assertEqual(Appointment.objects.count(), 1)

    def test_cannot_book_in_the_past(self):
        self.day = timezone.localdate() - timedelta(days=1)
        self.book()
        self.assertEqual(Appointment.objects.count(), 0)

    def test_invalid_slot_is_rejected(self):
        self.book("03:15")
        self.assertEqual(Appointment.objects.count(), 0)

    def test_patient_can_reschedule_and_cancel(self):
        self.book()
        appt = Appointment.objects.get()
        self.client.post(reverse("care:reschedule", args=[appt.pk]), {
            "service": self.service.pk, "date": self.day.isoformat(), "time": "09:30", "reason": ""})
        appt.refresh_from_db()
        self.assertEqual(appt.time, time(9, 30))
        self.client.post(reverse("care:cancel", args=[appt.pk]))
        appt.refresh_from_db()
        self.assertEqual(appt.status, "cancelled")

    def test_patient_cannot_touch_someone_elses_appointment(self):
        other = make_patient("bob")
        appt = Appointment.objects.create(patient=other, clinic=self.clinic, service=self.service,
                                          date=self.day, time=time(8, 0))
        response = self.client.post(reverse("care:cancel", args=[appt.pk]))
        self.assertEqual(response.status_code, 404)
        appt.refresh_from_db()
        self.assertEqual(appt.status, "pending")

    def test_slots_endpoint_returns_json(self):
        response = self.client.get(reverse("care:available_slots", args=[self.clinic.pk]),
                                   {"date": self.day.isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["free"], 4)


class AccessControlTests(TestCase):
    def setUp(self):
        self.clinic_a = make_clinic("Clinic A")
        self.clinic_b = make_clinic("Clinic B")
        self.staff_a = make_staff(self.clinic_a, "staff_a")
        self.patient = make_patient()
        self.appt_b = Appointment.objects.create(
            patient=self.patient, clinic=self.clinic_b, service=self.clinic_b.services.first(),
            date=future_day(), time=time(8, 0))

    def test_login_required(self):
        response = self.client.get(reverse("care:my_appointments"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response["Location"])

    def test_patient_cannot_open_staff_pages(self):
        self.client.login(username="alice", password="pass12345")
        self.assertEqual(self.client.get(reverse("care:clinic_settings")).status_code, 403)

    def test_staff_cannot_open_patient_pages(self):
        self.client.login(username="staff_a", password="pass12345")
        self.assertEqual(self.client.get(reverse("care:my_appointments")).status_code, 403)

    def test_staff_cannot_manage_another_clinics_appointment(self):
        self.client.login(username="staff_a", password="pass12345")
        response = self.client.post(reverse("care:staff_action", args=[self.appt_b.pk, "confirm"]))
        self.assertEqual(response.status_code, 404)

    def test_staff_confirm_then_complete(self):
        appt = Appointment.objects.create(
            patient=self.patient, clinic=self.clinic_a, service=self.clinic_a.services.first(),
            date=future_day(), time=time(9, 0))
        self.client.login(username="staff_a", password="pass12345")
        self.client.post(reverse("care:staff_action", args=[appt.pk, "confirm"]))
        appt.refresh_from_db()
        self.assertEqual(appt.status, "confirmed")
        self.client.post(reverse("care:staff_action", args=[appt.pk, "complete"]))
        appt.refresh_from_db()
        self.assertEqual(appt.status, "completed")

    def test_invalid_status_change_is_refused(self):
        appt = Appointment.objects.create(
            patient=self.patient, clinic=self.clinic_a, service=self.clinic_a.services.first(),
            date=future_day(), time=time(9, 0))
        self.client.login(username="staff_a", password="pass12345")
        self.client.post(reverse("care:staff_action", args=[appt.pk, "complete"]))  # pending -> complete is not allowed
        appt.refresh_from_db()
        self.assertEqual(appt.status, "pending")

    def test_staff_dashboard_loads(self):
        self.client.login(username="staff_a", password="pass12345")
        self.assertEqual(self.client.get(reverse("care:dashboard")).status_code, 200)


class RegistrationTests(TestCase):
    def test_patient_registration_creates_profile(self):
        response = self.client.post(reverse("care:register"), {
            "first_name": "Aline", "last_name": "Uwase", "username": "aline",
            "email": "aline@example.com", "phone": "0788000000",
            "password1": "Str0ng-pass-99", "password2": "Str0ng-pass-99"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(User.objects.get(username="aline").profile.role, "patient")

    def test_clinic_registration_creates_clinic_and_staff(self):
        self.client.post(reverse("care:register_clinic"), {
            "clinic_name": "New Clinic", "district": "Huye", "sector": "Butare", "clinic_phone": "",
            "first_name": "Sam", "last_name": "K", "username": "sam", "email": "sam@example.com",
            "password1": "Str0ng-pass-99", "password2": "Str0ng-pass-99"})
        user = User.objects.get(username="sam")
        self.assertEqual(user.profile.role, "staff")
        self.assertEqual(user.profile.clinic.name, "New Clinic")

    def test_public_pages_load(self):
        clinic = make_clinic()
        for name, args in [("care:home", []), ("care:clinic_list", []),
                           ("care:clinic_detail", [clinic.pk]), ("care:login", []),
                           ("care:register", []), ("care:register_clinic", [])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)


class StaffRoleTests(TestCase):
    def setUp(self):
        self.clinic = make_clinic()
        make_staff(self.clinic, "boss")
        self.client.login(username="boss", password="pass12345")

    def add(self, username, staff_type):
        return self.client.post(reverse("care:team_add"), {
            "staff_type": staff_type, "first_name": "A", "last_name": "B", "username": username,
            "email": f"{username}@x.com", "password1": "Str0ng-pass-99", "password2": "Str0ng-pass-99"})

    def test_admin_creates_accounts_and_roles_are_limited(self):
        self.add("doc", "doctor")
        self.add("desk", "receptionist")
        appt = Appointment.objects.create(
            patient=make_patient(), clinic=self.clinic, service=self.clinic.services.first(),
            date=future_day(), time=time(9, 0))
        confirm = reverse("care:staff_action", args=[appt.pk, "confirm"])
        for username, role, allowed in [("doc", "doctor", False), ("desk", "receptionist", True)]:
            self.client.logout()
            data = {"clinic": self.clinic.pk, "username": username, "password": "Str0ng-pass-99"}
            self.client.post(reverse("care:staff_login"), {**data, "staff_type": "admin"})
            self.assertNotIn("_auth_user_id", self.client.session)
            self.client.post(reverse("care:staff_login"), {**data, "staff_type": role})
            self.assertIn("_auth_user_id", self.client.session)
            for page in ["care:dashboard", "care:staff_profile"]:
                self.assertEqual(self.client.get(reverse(page)).status_code, 200)
            self.assertEqual(self.client.get(reverse("care:team_list")).status_code, 403)
            self.assertEqual(self.client.post(confirm).status_code, 302 if allowed else 403)

    def test_admin_pages_and_edit(self):
        self.add("doc", "doctor")
        pk = User.objects.get(username="doc").profile.pk
        for url in [reverse("care:team_list"), reverse("care:team_add"),
                    reverse("care:team_edit", args=[pk])]:
            self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(reverse("care:team_edit", args=[pk]), {
            "staff_type": "doctor", "first_name": "A", "last_name": "B", "email": "doc@x.com"})
        self.assertFalse(User.objects.get(username="doc").is_active)
