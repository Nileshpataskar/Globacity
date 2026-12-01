"""Writes an audit entry for every change made through the API or the Django admin."""

import json
import re

from apps.accounts.security import client_ip

from .services import UUID_RE, record

WRITE_METHODS = {'POST', 'PUT', 'PATCH', 'DELETE'}
SKIP = re.compile(r'^/api/v1/(auth/token/refresh/|devices/|notifications/.*read|internal/)')
AUTH_ACTIONS = {
    '/api/v1/auth/login/': 'login', '/api/v1/auth/otp/verify/': 'login', '/api/v1/auth/2fa/verify/': 'login_2fa',
    '/api/v1/auth/otp/request/': 'otp_requested', '/api/v1/auth/logout/': 'logout',
}


def _object_type(path):
    parts = [p for p in path.split('/') if p and p not in ('api', 'v1') and not UUID_RE.fullmatch(p)]
    return '/'.join(parts)[:100]


class AuditMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        audited = request.method in WRITE_METHODS and (path.startswith('/api/v1/') or path.startswith('/admin/')) \
            and not SKIP.match(path)
        body = {}
        if audited and request.content_type == 'application/json':
            try:
                body = json.loads(request.body or b'{}')
            except (ValueError, UnicodeDecodeError):
                body = {}
        elif audited and request.method == 'POST' and request.content_type in (
                'multipart/form-data', 'application/x-www-form-urlencoded'):
            body = {k: v for k, v in request.POST.items() if k != 'csrfmiddlewaretoken'}
        response = self.get_response(request)
        if audited:
            self._record(request, response, body if isinstance(body, dict) else {'items': body})
        return response

    def _record(self, request, response, body):
        user = getattr(request, 'user', None)
        path = request.path
        data = getattr(response, 'data', None)
        ok = response.status_code < 400
        action = AUTH_ACTIONS.get(path)
        if action in ('login', 'login_2fa') and not ok:
            action = 'login_failed'
        elif action is None:
            action = {'POST': 'create', 'PUT': 'update', 'PATCH': 'update', 'DELETE': 'delete'}[request.method]
            last = path.rstrip('/').split('/')[-1]
            if request.method == 'POST' and UUID_RE.search(path) and not UUID_RE.fullmatch(last):
                action = last[:40]  # detail actions: approve, check-in, vote...
            if path.endswith('/bulk-delete/'):
                action = 'bulk_delete'
        if action in ('login', 'login_2fa') and isinstance(data, dict) and isinstance(data.get('user'), dict):
            from apps.accounts.models import User

            user = User.objects.filter(pk=data['user'].get('id')).first() or user
        match = UUID_RE.search(path)
        object_id = match.group(0) if match else (data.get('id', '') if isinstance(data, dict) else '')
        details = {'request': body}
        if not ok and isinstance(data, dict):
            details['error'] = data.get('detail') or data
        label = ''
        if not (user and user.is_authenticated):
            label = str(body.get('phone') or body.get('identifier') or 'anonymous')
        record(action=action, user=user if user and user.is_authenticated else None, actor_label=label,
               community_id=self._community(request, body, data, user), method=request.method, path=path,
               object_type=_object_type(path), object_id=object_id, status_code=response.status_code,
               ip=client_ip(request), user_agent=request.META.get('HTTP_USER_AGENT', ''), details=details)

    @staticmethod
    def _community(request, body, data, user):
        for source in (body, data if isinstance(data, dict) else {}):
            value = source.get('community') if isinstance(source, dict) else None
            if isinstance(value, dict):
                value = value.get('id')
            if value and UUID_RE.fullmatch(str(value)):
                return value
        unit_id = request.headers.get('X-Unit-ID')
        if unit_id and UUID_RE.fullmatch(unit_id):
            from apps.communities.models import Unit

            return Unit.objects.filter(pk=unit_id).values_list('tower__community_id', flat=True).first()
        if user and user.is_authenticated:
            from apps.communities.models import Membership, StaffMember

            ids = set(StaffMember.objects.filter(user=user, is_active=True).values_list('community_id', flat=True)[:2])
            if not ids:
                ids = set(Membership.objects.filter(user=user, status='approved')
                          .values_list('unit__tower__community_id', flat=True)[:2])
            if len(ids) == 1:
                return ids.pop()
        return None
