"""Small helpers that email patients about their appointments.

In development the email backend prints messages in the terminal, which is
handy for demonstrating reminders and status updates without a mail server.
"""
from django.core.mail import send_mail


def notify_patient(appointment, subject, body):
    patient = appointment.patient
    if not patient.email:
        return False
    details = (
        f"\n\nClinic: {appointment.clinic.name}"
        f"\nService: {appointment.service.name if appointment.service else '-'}"
        f"\nWhen: {appointment.date:%A %d %B %Y} at {appointment.time:%H:%M}"
        f"\nStatus: {appointment.get_status_display()}"
        "\n\n- CareLink Rwanda"
    )
    send_mail(subject, f"Hello {patient.first_name or patient.username},\n\n{body}{details}",
              None, [patient.email], fail_silently=True)
    return True
