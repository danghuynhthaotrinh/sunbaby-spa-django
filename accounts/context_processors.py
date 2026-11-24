from .permissions import MODULE_ROLES, has_module, home_url_for


def permissions(request):
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {}
    return {
        'can': {m: has_module(user, m) for m in MODULE_ROLES},
        'home_url': home_url_for(user),
    }
