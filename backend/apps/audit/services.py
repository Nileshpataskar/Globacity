"""Write audit entries. ``record()`` never raises: auditing must not break the request it describes."""

import logging
import re

from django.db import connection, transaction
from django.utils import timezone

from .models import AuditLog

log = logging.getLogger('apps.audit')

SECRET_KEYS = re.compile(r'pass|code|token|secret|refresh|access|otp|ticket', re.I)
UUID_RE = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', re.I)
LOCK_ID = 74210931  # pg advisory lock that serialises the hash chain


def redact(value, depth=0):
    if depth > 4:
        return '…'
    if isinstance(value, dict):
        return {k: ('***' if SECRET_KEYS.search(str(k)) else redact(v, depth + 1)) for k, v in list(value.items())[:50]}
    if isinstance(value, list):
        return [redact(v, depth + 1) for v in value[:20]]
    if isinstance(value, str) and len(value) > 300:
        return value[:300] + '…'
    return value


def roles_label(user):
    if not (user and getattr(user, 'is_authenticated', False)):
        return ''
    from apps.communities.models import Membership, StaffMember

    parts = ['platform-admin'] if user.is_staff else []
    parts += [f'{s.role}@{s.community.name}' for s in
              StaffMember.objects.filter(user=user, is_active=True).select_related('community')[:10]]
    for m in Membership.objects.filter(user=user, status='approved').select_related('unit__tower')[:5]:
        parts.append(f'{m.role}@{m.unit.label}')
    return ', '.join(parts)[:500]


def record(*, action, user=None, actor_label='', community_id=None, method='', path='', object_type='', object_id='',
           status_code=None, ip=None, user_agent='', details=None):
    try:
        authed = user is not None and getattr(user, 'is_authenticated', False)
        entry = AuditLog(
            actor_id=user.pk if authed else None,
            actor_label=(actor_label or (f'{user.full_name or ""} ({user.phone})'.strip() if authed else ''))[:200],
            actor_roles=roles_label(user) if authed else '', community_id=community_id, action=action[:40],
            method=method[:10], path=path[:300], object_type=object_type[:100], object_id=str(object_id or '')[:64],
            status_code=status_code, ip_address=ip, user_agent=(user_agent or '')[:300], details=redact(details or {}),
        )
        with transaction.atomic():
            if connection.vendor == 'postgresql':
                with connection.cursor() as c:
                    c.execute('SELECT pg_advisory_xact_lock(%s)', [LOCK_ID])
            last = AuditLog.objects.order_by('-id').values_list('hash', flat=True).first()
            entry.prev_hash = last or ''
            entry.created_at = timezone.now()
            entry.hash = entry.compute_hash()
            entry.save()
        return entry
    except Exception:  # pragma: no cover - never break the request
        log.exception('Could not write audit entry')
        return None


def verify_chain(batch=2000):
    """Recompute the chain. Returns (checked, first_broken_id or None)."""
    prev, checked, last_id = '', 0, 0
    while True:
        rows = list(AuditLog.objects.filter(id__gt=last_id).order_by('id')[:batch])
        if not rows:
            return checked, None
        for row in rows:
            if row.prev_hash != prev or row.compute_hash() != row.hash:
                return checked, row.id
            prev, last_id = row.hash, row.id
            checked += 1
