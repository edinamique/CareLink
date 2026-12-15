"""Send reminder emails for appointments that start soon.

Usage:  python manage.py send_reminders --hours 24
In production run it every hour (cron / scheduled task). In development the
emails are printed in the terminal.
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from Care.models import Appointment
from Care.notifications import notify_patient


class Command(BaseCommand):
    help = "Email patients a reminder for appointments starting within the next N hours."

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=int, default=24,
                            help="Remind about appointments starting within this many hours.")

    def handle(self, *args, **options):
        now = timezone.now()
        limit = now + timedelta(hours=options["hours"])
        candidates = (Appointment.objects
                      .filter(status__in=("pending", "confirmed"), reminder_sent=False,
                              date__lte=limit.date())
                      .select_related("patient", "clinic", "service"))
        sent = 0
        for appointment in candidates:
            if now < appointment.starts_at <= limit:
                notify_patient(appointment, "Reminder: your clinic appointment",
                               "This is a friendly reminder about your upcoming appointment.")
                appointment.reminder_sent = True
                appointment.save(update_fields=["reminder_sent"])
                sent += 1
        self.stdout.write(self.style.SUCCESS(f"{sent} reminder(s) sent."))
