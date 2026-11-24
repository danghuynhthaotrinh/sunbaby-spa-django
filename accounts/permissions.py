ADMIN, QUAN_LY, THU_KHO, LE_TAN, KTV = 'ADMIN', 'QUAN_LY', 'THU_KHO', 'LE_TAN', 'KTV'

MODULE_ROLES = {
    'dashboard':      {QUAN_LY},
    'inventory':      {QUAN_LY, THU_KHO},
    'services':       {QUAN_LY},
    'shifts_view':    {QUAN_LY, THU_KHO, LE_TAN, KTV},
    'shifts_operate': {QUAN_LY, LE_TAN, KTV},
    'operations':     {QUAN_LY, THU_KHO},
    'damage_create':  {QUAN_LY, THU_KHO, LE_TAN, KTV},
    'management':     {QUAN_LY},
    'accounts':       {QUAN_LY, ADMIN},
    'technical':      {ADMIN},
}

HOME_URL = {
    ADMIN: '/accounts/users/', QUAN_LY: '/management/dashboard/',
    THU_KHO: '/inventory/', LE_TAN: '/shifts/', KTV: '/shifts/',
}

# Khớp từ trên xuống; None = không kiểm tra vai trò
PATH_RULES = [
    ('/accounts/users/',           'accounts'),
    ('/inventory/',                'inventory'),
    ('/services/',                 'services'),
    ('/operations/dang-nhap/',     None),
    ('/operations/dang-xuat/',     None),
    ('/operations/',               'operations'),
    ('/shifts/reset-demo/',        'technical'),
    ('/shifts/',                   'shifts_view'),
    ('/management/damage/create/', 'damage_create'),
]


def effective_role(user):
    """Superuser luôn được coi là ADMIN (kỹ thuật)."""
    if not getattr(user, 'is_authenticated', False):
        return None
    if user.is_superuser:
        return ADMIN
    return getattr(user, 'role', None)


def has_module(user, module):
    if not getattr(user, 'is_authenticated', False) or not user.is_active:
        return False
    return effective_role(user) in MODULE_ROLES.get(module, set())


def module_for_path(path):
    if path.rstrip('/') == '/management':
        return None
    for prefix, module in PATH_RULES:
        if path.startswith(prefix):
            return module
    if path.startswith('/management/'):
        return 'management'
    return None


def home_url_for(user):
    return HOME_URL.get(effective_role(user), '/accounts/login/')
