from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from .permissions import has_module, module_for_path


class RolePermissionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        module = module_for_path(request.path)
        if module is None:
            return None
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), '/accounts/login/')
        if not has_module(request.user, module):
            raise PermissionDenied("Bạn không có quyền truy cập chức năng này.")
        return None
    