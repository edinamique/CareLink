from .models import user_role


def role(request):
    """Makes `user_role` ('patient', 'staff', ...) available in every template."""
    if request.user.is_authenticated:
        return {"user_role": user_role(request.user)}
    return {"user_role": None}
