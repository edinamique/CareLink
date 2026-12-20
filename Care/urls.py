from django.contrib.auth import views as auth_views
from django.urls import path

from . import views
from .forms import PatientLoginForm, StaffLoginForm

app_name = "care"

urlpatterns = [
    # Public pages
    path("", views.HomeView.as_view(), name="home"),
    path("clinics/", views.ClinicListView.as_view(), name="clinic_list"),
    path("clinics/<int:pk>/", views.ClinicDetailView.as_view(), name="clinic_detail"),
    path("clinics/<int:pk>/slots/", views.AvailableSlotsView.as_view(), name="available_slots"),

    # Accounts
    path("register/", views.PatientRegisterView.as_view(), name="register"),
    path("register/clinic/", views.ClinicRegisterView.as_view(), name="register_clinic"),
    path("login/", auth_views.LoginView.as_view(template_name="Care/login.html",
                                                authentication_form=PatientLoginForm,
                                                redirect_authenticated_user=True),
         name="login"),
    path("login/staff/", auth_views.LoginView.as_view(template_name="Care/staff_login.html",
                                                      authentication_form=StaffLoginForm,
                                                      redirect_authenticated_user=True),
         name="staff_login"),
    path("staff/profile/", views.StaffProfileView.as_view(), name="staff_profile"),
    path("staff/team/", views.TeamListView.as_view(), name="team_list"),
    path("staff/team/add/", views.TeamCreateView.as_view(), name="team_add"),
    path("staff/team/<int:pk>/edit/", views.TeamUpdateView.as_view(), name="team_edit"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("dashboard/", views.DashboardView.as_view(), name="dashboard"),

    # Patient: book, view, reschedule, cancel
    path("clinics/<int:pk>/book/", views.BookAppointmentView.as_view(), name="book"),
    path("appointments/", views.MyAppointmentsView.as_view(), name="my_appointments"),
    path("appointments/<int:pk>/reschedule/", views.RescheduleAppointmentView.as_view(), name="reschedule"),
    path("appointments/<int:pk>/cancel/", views.CancelAppointmentView.as_view(), name="cancel"),

    # Clinic staff
    path("staff/appointments/<int:pk>/comment/", views.AppointmentCommentView.as_view(),
         name="appointment_comment"),
    path("staff/appointments/<int:pk>/<str:action>/", views.StaffAppointmentActionView.as_view(),
         name="staff_action"),
    path("staff/clinic/", views.ClinicSettingsView.as_view(), name="clinic_settings"),
    path("staff/services/", views.ServiceListView.as_view(), name="service_list"),
    path("staff/services/new/", views.ServiceCreateView.as_view(), name="service_create"),
    path("staff/services/<int:pk>/edit/", views.ServiceUpdateView.as_view(), name="service_update"),
    path("staff/services/<int:pk>/delete/", views.ServiceDeleteView.as_view(), name="service_delete"),
]
