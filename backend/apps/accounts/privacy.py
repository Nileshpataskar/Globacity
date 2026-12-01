"""Data-protection (PDPL) actions for one person: export everything we hold, and erase on request.

Erasure anonymises the person instead of deleting rows: invoices, payments and the audit trail must be kept for the
legally required period, so they stay but no longer point to an identifiable person.
"""

import uuid

from django.db import transaction
from django.utils import timezone


def _rows(qs, *fields):
    return [{k: (str(v) if v is not None and not isinstance(v, (int, float, bool, str, list, dict)) else v)
             for k, v in row.items()} for row in qs.values(*fields)]


def export_user_data(user):
    """Everything linked to ``user``, as plain JSON (right of access / data portability)."""
    from apps.communities.models import Membership, StaffMember
    from apps.engagement.models import Classified, EventRSVP, ForumPost, PollVote
    from apps.finance.models import Invoice, Payment
    from apps.gate.models import Visitor
    from apps.helpdesk.models import Ticket
    from apps.household.models import FamilyMember, Pet, Vehicle
    from apps.notifications.models import Notification

    from .models import ConsentRecord, DeviceSession, UserSettings

    unit_ids = list(Membership.objects.filter(user=user).values_list('unit_id', flat=True))
    settings_obj = UserSettings.objects.filter(user=user).first()
    return {
        'exported_at': timezone.now().isoformat(),
        'profile': {'id': str(user.pk), 'full_name': user.full_name, 'phone': user.phone, 'email': user.email,
                    'language': user.language, 'date_joined': user.date_joined.isoformat(),
                    'two_factor_enabled': user.totp_enabled},
        'settings': {'notifications': settings_obj.notification_prefs, 'privacy': settings_obj.privacy_prefs}
        if settings_obj else {},
        'consents': _rows(ConsentRecord.objects.filter(user=user), 'kind', 'version', 'granted', 'created_at'),
        'memberships': _rows(Membership.objects.filter(user=user), 'unit__tower__community__name', 'unit__tower__name',
                             'unit__number', 'role', 'status', 'created_at', 'approved_at'),
        'staff_roles': _rows(StaffMember.objects.filter(user=user), 'community__name', 'role', 'designation', 'is_active'),
        'household': {
            'family': _rows(FamilyMember.objects.filter(unit_id__in=unit_ids), 'name', 'relation', 'phone', 'is_minor'),
            'vehicles': _rows(Vehicle.objects.filter(unit_id__in=unit_ids), 'number', 'make_model', 'color',
                              'parking_slot'),
            'pets': _rows(Pet.objects.filter(unit_id__in=unit_ids), 'name'),
        },
        'visitors_invited': _rows(Visitor.objects.filter(created_by=user), 'name', 'visitor_type', 'company', 'status',
                                  'expected_at', 'checked_in_at', 'checked_out_at'),
        'invoices': _rows(Invoice.objects.filter(unit_id__in=unit_ids), 'number', 'title', 'period_label',
                          'currency_id', 'total', 'paid_amount', 'status', 'due_date'),
        'payments': _rows(Payment.objects.filter(user=user), 'reference', 'currency_id', 'amount', 'method', 'status',
                          'paid_at'),
        'tickets': _rows(Ticket.objects.filter(raised_by=user), 'number', 'title', 'description', 'status',
                         'created_at'),
        'poll_votes': _rows(PollVote.objects.filter(user=user), 'poll__question', 'option__label', 'created_at'),
        'event_rsvps': _rows(EventRSVP.objects.filter(user=user), 'event__title', 'guests', 'created_at'),
        'forum_posts': _rows(ForumPost.objects.filter(author=user), 'title', 'body', 'created_at'),
        'classifieds': _rows(Classified.objects.filter(seller=user), 'title', 'price', 'status', 'created_at'),
        'signed_in_devices': _rows(DeviceSession.objects.filter(user=user), 'device', 'ip_address', 'created_at',
                                   'last_seen_at', 'revoked_at'),
        'notifications': _rows(Notification.objects.filter(user=user)[:500], 'title', 'body', 'created_at'),
    }


@transaction.atomic
def anonymise_user(user, reason='Deleted at the person\'s request'):
    """Right to erasure: remove personal details, keep financial and audit records (no longer identifiable)."""
    from apps.accounts.models import OTPCode, UserSettings
    from apps.communities.models import Membership, StaffMember
    from apps.notifications.models import Device, Notification

    from .models import DeviceSession

    old_phone = user.phone
    if user.avatar:
        user.avatar.delete(save=False)
    user.full_name = 'Deleted user'
    user.phone = f'deleted-{uuid.uuid4().hex[:12]}'
    user.email = None
    user.totp_secret = ''
    user.totp_enabled = False
    user.is_active = False
    user.anonymized_at = timezone.now()
    user.set_unusable_password()
    user.save()

    Membership.objects.filter(user=user).exclude(status=Membership.Status.MOVED_OUT).update(
        status=Membership.Status.MOVED_OUT)
    StaffMember.objects.filter(user=user).update(is_active=False, name='Deleted user', phone='')
    UserSettings.objects.filter(user=user).delete()
    Device.objects.filter(user=user).delete()
    Notification.objects.filter(user=user).delete()
    OTPCode.objects.filter(phone=old_phone).delete()
    DeviceSession.revoke_all(user, reason='account_deleted')
    return user
