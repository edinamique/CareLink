"""Fill the database with demo clinics, services, users and appointments.

Usage:  python manage.py seed_demo
Safe to run more than once (it will not create duplicates).
"""
from datetime import date, time, timedelta

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.utils import timezone

from Care.models import Appointment, Clinic, Profile, Service

PASSWORD = "carelink123"

CLINICS = [
    {
        "key": "kimironko", "name": "Kimironko Community Clinic", "district": "Gasabo",
        "sector": "Kimironko, near the market", "phone": "0788 100 001",
        "description": "A friendly neighbourhood clinic for families, with same-week appointments.",
        "days": "0,1,2,3,4,5", "open": time(8, 0), "close": time(17, 0), "slot": 30,
        "services": [("General consultation", "Check-ups and common illnesses", 3000),
                     ("Vaccination", "Child and adult vaccines", 0),
                     ("Antenatal care", "Check-ups during pregnancy", 5000),
                     ("Laboratory tests", "Malaria, blood and urine tests", 4000)],
    },
    {
        "key": "remera", "name": "Remera Family Health Centre", "district": "Gasabo",
        "sector": "Remera, Kigali", "phone": "0788 100 002",
        "description": "Family medicine and child health under one roof.",
        "days": "0,1,2,3,4", "open": time(7, 30), "close": time(16, 30), "slot": 20,
        "services": [("General consultation", "", 3500), ("Child health", "Growth checks and treatment", 3000),
                     ("Family planning", "Advice and services", 0)],
    },
    {
        "key": "nyamirambo", "name": "Nyamirambo Women's Clinic", "district": "Nyarugenge",
        "sector": "Nyamirambo, Kigali", "phone": "0788 100 003",
        "description": "Women's health, maternity follow-up and family planning.",
        "days": "0,1,2,3,4,5", "open": time(8, 30), "close": time(16, 0), "slot": 30,
        "services": [("Antenatal care", "", 5000), ("Family planning", "", 0),
                     ("General consultation", "", 3000)],
    },
    {
        "key": "kicukiro", "name": "Kicukiro Dental and Eye Care", "district": "Kicukiro",
        "sector": "Kicukiro Centre", "phone": "0788 100 004",
        "description": "Dental check-ups, fillings and eye tests.",
        "days": "0,1,2,3,4", "open": time(9, 0), "close": time(17, 0), "slot": 45,
        "services": [("Dental check-up", "Examination and cleaning", 8000),
                     ("Eye test", "Vision test and glasses advice", 6000)],
    },
    {
        "key": "huye", "name": "Huye Town Clinic", "district": "Huye",
        "sector": "Butare town", "phone": "0788 100 005",
        "description": "General care for Huye and surrounding sectors.",
        "days": "0,1,2,3,4,5", "open": time(8, 0), "close": time(16, 0), "slot": 30,
        "services": [("General consultation", "", 2500), ("Vaccination", "", 0),
                     ("Laboratory tests", "", 3500)],
    },
]


def next_open_day(clinic, start):
    day = start
    for _ in range(14):
        if clinic.is_open_on(day):
            return day
        day += timedelta(days=1)
    return start


class Command(BaseCommand):
    help = "Create demo clinics, staff, patients and appointments for the presentation."

    def handle(self, *args, **options):
        clinics = {}
        for i, c in enumerate(CLINICS, start=1):
            clinic, _ = Clinic.objects.get_or_create(
                name=c["name"],
                defaults=dict(district=c["district"], sector=c["sector"], phone=c["phone"],
                              description=c["description"], open_days=c["days"],
                              opening_time=c["open"], closing_time=c["close"],
                              slot_minutes=c["slot"]))
            for name, desc, price in c["services"]:
                Service.objects.get_or_create(clinic=clinic, name=name,
                                              defaults={"description": desc, "price_rwf": price})
            staff, created = User.objects.get_or_create(
                username=f"staff{i}",
                defaults={"first_name": "Staff", "last_name": c["key"].title(),
                          "email": f"staff{i}@carelink.rw"})
            if created:
                staff.set_password(PASSWORD)
                staff.save()
            Profile.objects.get_or_create(user=staff, defaults={"role": Profile.STAFF, "clinic": clinic})
            clinics[c["key"]] = clinic

        patients = []
        for username, first, last in [("patient1", "Aline", "Uwase"), ("patient2", "Eric", "Mugisha")]:
            user, created = User.objects.get_or_create(
                username=username,
                defaults={"first_name": first, "last_name": last, "email": f"{username}@example.com"})
            if created:
                user.set_password(PASSWORD)
                user.save()
            Profile.objects.get_or_create(user=user, defaults={"role": Profile.PATIENT, "phone": "0788 200 00" + username[-1]})
            patients.append(user)

        today = timezone.localdate()
        kim = clinics["kimironko"]
        svc = lambda name: kim.services.get(name=name)
        first_day = next_open_day(kim, today + timedelta(days=1))
        samples = [
            (patients[0], svc("General consultation"), first_day, time(9, 0), "pending", "Cough and fever for three days"),
            (patients[1], svc("Vaccination"), first_day, time(9, 30), "confirmed", "Child vaccination"),
            (patients[0], svc("Laboratory tests"), first_day, time(11, 0), "confirmed", "Malaria test"),
            (patients[1], svc("Antenatal care"), first_day, time(14, 0), "cancelled", ""),
            (patients[0], svc("General consultation"), today - timedelta(days=10), time(10, 0), "completed", "Follow-up"),
        ]
        for patient, service, day, slot, status, reason in samples:
            Appointment.objects.get_or_create(
                clinic=kim, date=day, time=slot, status=status,
                defaults={"patient": patient, "service": service, "reason": reason})

        self.stdout.write(self.style.SUCCESS("Demo data ready."))
        self.stdout.write(f"  Patients:  patient1 / patient2   password: {PASSWORD}")
        self.stdout.write(f"  Staff:     staff1 (Kimironko) ... staff5   password: {PASSWORD}")
