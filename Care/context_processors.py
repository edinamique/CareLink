from .models import STAFF_ACTIONS, user_role


def role(request):
    """Makes `user_role` ('patient', 'staff', ...) available in every template."""
    if not request.user.is_authenticated:
        return {"user_role": None}
    data = {"user_role": user_role(request.user)}
    if data["user_role"] == "staff":
        data["staff_type"] = request.user.profile.staff_type
        data["staff_actions"] = STAFF_ACTIONS[data["staff_type"]]
    return data
