from django.contrib.auth import views as auth_views
from django.urls import path

from . import views
from .forms import PatientLoginForm, StaffLoginForm

app_name = "care"

urlpatterns = [
    # Public pages
    path("", views.home, name="home"),
    path("clinics/", views.clinic_list, name="clinic_list"),
    path("clinics/<int:pk>/", views.clinic_detail, name="clinic_detail"),
    path("clinics/<int:pk>/slots/", views.available_slots, name="available_slots"),

    # Accounts
    path("register/", views.register_patient, name="register"),
    path("register/clinic/", views.register_clinic, name="register_clinic"),
    path("login/", auth_views.LoginView.as_view(template_name="Care/login.html",
                                                authentication_form=PatientLoginForm,
                                                redirect_authenticated_user=True),
         name="login"),
    path("login/staff/", auth_views.LoginView.as_view(template_name="Care/staff_login.html",
                                                      authentication_form=StaffLoginForm,
                                                      redirect_authenticated_user=True),
         name="staff_login"),
    path("staff/profile/", views.staff_profile, name="staff_profile"),
    path("staff/team/", views.team_list, name="team_list"),
    path("staff/team/add/", views.team_add, name="team_add"),
    path("staff/team/<int:pk>/edit/", views.team_edit, name="team_edit"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("dashboard/", views.dashboard, name="dashboard"),

    # Patient: book, view, reschedule, cancel
    path("clinics/<int:pk>/book/", views.book_appointment, name="book"),
    path("appointments/", views.my_appointments, name="my_appointments"),
    path("appointments/<int:pk>/reschedule/", views.reschedule_appointment, name="reschedule"),
    path("appointments/<int:pk>/cancel/", views.cancel_appointment, name="cancel"),

    # Clinic staff
    path("staff/appointments/<int:pk>/<str:action>/", views.staff_appointment_action,
         name="staff_action"),
    path("staff/clinic/", views.clinic_settings, name="clinic_settings"),
    path("staff/services/", views.service_list, name="service_list"),
    path("staff/services/new/", views.service_create, name="service_create"),
    path("staff/services/<int:pk>/edit/", views.service_update, name="service_update"),
    path("staff/services/<int:pk>/delete/", views.service_delete, name="service_delete"),
]
