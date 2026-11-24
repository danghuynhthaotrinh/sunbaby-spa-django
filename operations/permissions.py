from django.core.exceptions import PermissionDenied
from accounts.permissions import has_module

def require_user(user, management=False):
    if not user.is_authenticated or not user.is_active:
        raise PermissionDenied('Vui lòng đăng nhập bằng tài khoản đang hoạt động.')
    if management and not has_module(user, 'operations'):
        raise PermissionDenied('Chức năng dành cho Quản lý và Thủ kho.')
