from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

from .models import Profile, user_role


def role_required(role):
    """Only let users with the given role ('patient' or 'staff') into a view."""

    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(request, *args, **kwargs):
            current = user_role(request.user)
            if current != role:
                if current == "unassigned":
                    messages.error(request, "Your staff account is not linked to a clinic yet. "
                                            "Please contact the administrator.")
                    return redirect("care:home")
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


patient_required = role_required("patient")
staff_required = role_required("staff")


def clinic_admin_required(view):
    """Only the admin of a clinic (not its doctors or receptionists)."""

    @wraps(view)
    @staff_required
    def wrapper(request, *args, **kwargs):
        if request.user.profile.staff_type != Profile.ADMIN:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapper
