"""Data retention (PDPL data minimisation): remove personal data once it is no longer needed.

* Visitors: after each community's ``settings.visitor_retention_days`` (default 90) the name, phone, photo, vehicle
  number and note are removed. The entry itself (date, flat, type, company) stays for security statistics.
* Expired sign-in codes, old notifications and ended device sessions are deleted.
* Audit logs, invoices and payments are never removed here (legal record-keeping).

Also sends tenancy reminders (30 days before a lease ends, and once after it ended).

Run daily: ``python manage.py purge_expired_data`` or POST /api/v1/internal/retention/ with ``X-Job-Token``.
"""

from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

DEFAULT_VISITOR_DAYS = 90
REMOVED = 'Visitor (details removed)'


def run_retention(dry_run=False):
    from apps.accounts.models import DeviceSession, OTPCode
    from apps.communities.models import Community
    from apps.gate.models import Visitor
    from apps.notifications.models import Notification

    now = timezone.now()
    report = {'visitors_anonymised': 0, 'otp_codes_deleted': 0, 'notifications_deleted': 0, 'sessions_deleted': 0,
              'lease_reminders_sent': 0}
    finished = ['exited', 'denied', 'left_at_gate', 'cancelled', 'expired']
    for c in Community.objects.only('id', 'settings'):
        days = (c.settings or {}).get('visitor_retention_days', DEFAULT_VISITOR_DAYS)
        try:
            days = int(days)
        except (TypeError, ValueError):
            days = DEFAULT_VISITOR_DAYS
        if days <= 0:
            continue
        qs = Visitor.objects.filter(community=c, status__in=finished, created_at__lt=now - timedelta(days=days)) \
            .exclude(name=REMOVED)
        report['visitors_anonymised'] += qs.count()
        if not dry_run:
            for v in qs.exclude(Q(photo='') | Q(photo__isnull=True)).only('id', 'photo'):
                v.photo.delete(save=False)
            qs.update(name=REMOVED, phone='', vehicle_no='', note='', photo=None)

    otp = OTPCode.objects.filter(created_at__lt=now - timedelta(days=1))
    notes = Notification.objects.filter(created_at__lt=now - timedelta(days=settings.NOTIFICATION_RETENTION_DAYS))
    sessions = DeviceSession.objects.filter(
        Q(revoked_at__lt=now - timedelta(days=settings.SESSION_RETENTION_DAYS))
        | Q(last_seen_at__lt=now - timedelta(days=settings.SESSION_RETENTION_DAYS)))
    report['otp_codes_deleted'] = otp.count()
    report['notifications_deleted'] = notes.count()
    report['sessions_deleted'] = sessions.count()
    if not dry_run:
        from apps.communities.occupancy import send_lease_reminders

        report['lease_reminders_sent'] = send_lease_reminders()
        otp.delete()
        notes.delete()
        sessions.delete()
    return report
