"""Who lives in a flat, and what happens when people join, rent, sell, or move out.

One place for the rules so the dashboard, the apps and move-in / move-out requests behave the same:

* Owners and tenants head a household; family members belong to one (``Membership.primary``).
* A new owner can be added as a **co-owner** or replace the current owners (**ownership transfer**, e.g. a sale).
* A new tenant can be added alongside, or **end the current tenancy** (old tenants and their family move out).
* When a tenant is approved, owners are marked as living elsewhere: gate calls then go to the people who live there.
* Moving out keeps history (status ``moved_out`` + date), takes the household along and cancels future guest passes.
* People who moved out (or were declined) can ask again: the old record is reused.
"""

from datetime import timedelta

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from .models import Membership, Unit

M = Membership
PRIMARY_ROLES = (M.Role.OWNER, M.Role.TENANT)


def current(unit):
    """Approved memberships of ``unit``."""
    return M.objects.filter(unit=unit, status=M.Status.APPROVED).select_related('user')


def primaries_of(unit, residents_only=False):
    qs = current(unit).filter(role__in=PRIMARY_ROLES)
    return qs.filter(is_resident=True) if residents_only else qs


def outstanding_dues(unit):
    """(amount, currency_code) still unpaid on the flat."""
    from apps.finance.models import Invoice

    open_ = Invoice.objects.filter(unit=unit, status__in=[Invoice.Status.UNPAID, Invoice.Status.PARTIALLY_PAID])
    totals = open_.aggregate(total=Sum('total'), paid=Sum('paid_amount'))
    amount = (totals['total'] or 0) - (totals['paid'] or 0)
    return amount, unit.community.currency.code if amount else None


def _name(m):
    return m.user.full_name or m.user.phone


def conflicts(m):
    """Plain-language warnings for a pending request, with the choices the admin has."""
    if m.status != M.Status.PENDING:
        return []
    out = []
    unit = m.unit
    owners = list(current(unit).filter(role=M.Role.OWNER))
    tenants = list(current(unit).filter(role=M.Role.TENANT))
    if unit.status != Unit.Status.READY:
        out.append({'code': 'unit_not_ready', 'severity': 'danger',
                    'message': f'{unit.label} is {unit.get_status_display().lower()}. Change the flat to Ready first.'})
    if m.role == M.Role.OWNER and owners:
        out.append({'code': 'owner_exists', 'severity': 'warning', 'can_replace': True,
                    'message': f'{unit.label} already has an owner: {", ".join(map(_name, owners))}. Approve as a co-owner, '
                               'or choose "Transfer ownership" if the flat was sold (current owners move out).'})
    if m.role == M.Role.TENANT and tenants:
        out.append({'code': 'tenant_exists', 'severity': 'warning', 'can_replace': True,
                    'message': f'{unit.label} is already rented to {", ".join(map(_name, tenants))}. Approve as another '
                               'tenant of the same household, or choose "End current tenancy" (they and their family move out).'})
    if m.role == M.Role.FAMILY and not (owners or tenants):
        out.append({'code': 'no_household', 'severity': 'warning',
                    'message': f'Nobody is approved as owner or tenant of {unit.label} yet, so there is no household to join.'})
    rivals = M.objects.filter(unit=unit, status=M.Status.PENDING, role=m.role).exclude(pk=m.pk).select_related('user')
    if m.role in PRIMARY_ROLES and rivals:
        out.append({'code': 'competing_requests', 'severity': 'info',
                    'message': f'{len(rivals)} other pending {m.role} request(s) for {unit.label}: '
                               f'{", ".join(map(_name, rivals))}. Check which one is genuine.'})
    return out


@transaction.atomic
def approve(m, by, replace=False, lease_start=None, lease_end=None, moved_in_at=None, note=None):
    """Approve a request. ``replace`` = ownership transfer (owner) or end the current tenancy (tenant)."""
    from apps.notifications.models import Notification
    from apps.notifications.service import notify

    if m.unit.status != Unit.Status.READY:
        from rest_framework.exceptions import ValidationError

        raise ValidationError({'detail': f'{m.unit.label} is {m.unit.get_status_display().lower()}. Set it to Ready first.'})
    today = timezone.localdate()
    replaced = []
    if replace and m.role in PRIMARY_ROLES:
        for old in current(m.unit).filter(role=m.role).exclude(pk=m.pk):
            reason = 'Ownership transferred' if m.role == M.Role.OWNER else 'Tenancy ended: new tenant'
            replaced += move_out(old, by, reason=reason, notify_user=True)
    if m.role == M.Role.FAMILY and not m.primary_id:
        m.primary = primaries_of(m.unit, residents_only=True).first() or primaries_of(m.unit).first()
    m.status = M.Status.APPROVED
    m.approved_by = by
    m.approved_at = timezone.now()
    m.moved_in_at = moved_in_at or m.moved_in_at or today
    m.moved_out_at = None
    m.move_out_reason = ''
    if m.role == M.Role.TENANT:
        m.lease_start = lease_start or m.lease_start
        m.lease_end = lease_end or m.lease_end
        m.is_resident = True
    if note:
        m.note = note[:255]
    m.save()
    if m.role == M.Role.TENANT:
        # The flat is rented out: owners live elsewhere, so visitor calls go to the tenant's household.
        rented = current(m.unit).filter(role=M.Role.OWNER, is_resident=True)
        owners = [o.user for o in rented]
        rented.update(is_resident=False)
        notify(owners, f'{m.unit.label} is now rented to {_name(m)}',
               'Visitor calls for this flat now go to the tenant.', Notification.Category.COMMUNITY,
               {'membership_id': m.id})
    notify([m.user], 'Your request was approved', f'Welcome to {m.unit.label}', Notification.Category.COMMUNITY,
           {'membership_id': m.id})
    return replaced


@transaction.atomic
def move_out(m, by=None, on=None, reason='', household=True, notify_user=False):
    """Mark ``m`` (and, for an owner / tenant, their family) as moved out. Returns everyone moved out."""
    from apps.gate.models import Visitor
    from apps.notifications.models import Notification
    from apps.notifications.service import notify

    if m.status != M.Status.APPROVED:
        if m.status == M.Status.PENDING:
            m.delete()  # a request that was never approved leaves no history
        return []
    day = on or timezone.localdate()
    people = [m]
    if household and m.is_primary:
        people += list(m.dependents.filter(status=M.Status.APPROVED))
    for p in people:
        p.status = M.Status.MOVED_OUT
        p.moved_out_at = day
        p.move_out_reason = (reason or ('Moved out with the household' if p is not m else 'Moved out'))[:255]
        p.save(update_fields=['status', 'moved_out_at', 'move_out_reason', 'updated_at'])
        # Guest passes they created for this flat stop working.
        Visitor.objects.filter(unit=m.unit, created_by=p.user, status=Visitor.Status.EXPECTED).update(
            status=Visitor.Status.CANCELLED)
    if notify_user:
        notify([p.user for p in people], f'You have been moved out of {m.unit.label}', reason or '',
               Notification.Category.COMMUNITY)
    # Nobody left who lives there: owners who live elsewhere stay owners; nothing else to do.
    return people


@transaction.atomic
def request_join(user, unit, role, note=''):
    """Create (or reopen) a join request. Reuses an old record after moving out or a declined request."""
    from rest_framework.exceptions import ValidationError

    if unit.status != Unit.Status.READY:
        raise ValidationError({'unit': f'{unit.label} is {unit.get_status_display().lower()} and cannot be joined yet.'})
    m = M.objects.filter(user=user, unit=unit).first()
    if m and m.status in (M.Status.PENDING, M.Status.APPROVED):
        raise ValidationError({'unit': 'You already have a request or membership for this unit.'})
    if m is None:
        m = M(user=user, unit=unit)
    m.role, m.note, m.status = role, note, M.Status.PENDING
    m.approved_at = m.approved_by = m.moved_out_at = m.primary = None
    m.move_out_reason = ''
    m.is_resident = True
    m.save()
    return m


def leases_ending(community, days=30):
    today = timezone.localdate()
    return current_in(community).filter(role=M.Role.TENANT, lease_end__isnull=False,
                                        lease_end__lte=today + timedelta(days=days))


def current_in(community):
    return M.objects.filter(unit__tower__community=community, status=M.Status.APPROVED)


def send_lease_reminders():
    """Daily: tell tenants, owners and managers about tenancies ending within 30 days or already ended."""
    from apps.core.permissions import MANAGER_ROLES
    from apps.notifications.models import Notification
    from apps.notifications.service import notify, notify_community_staff

    today = timezone.localdate()
    sent = 0
    qs = M.objects.filter(status=M.Status.APPROVED, role=M.Role.TENANT, lease_end__isnull=False,
                          lease_end__lte=today + timedelta(days=30)).select_related('user', 'unit__tower__community')
    for m in qs:
        ended = m.lease_end < today
        # One reminder before the end, one after it.
        if m.lease_reminder_sent and (not ended or m.lease_reminder_sent >= m.lease_end):
            continue
        title = (f'Tenancy for {m.unit.label} ended on {m.lease_end:%d %b %Y}' if ended
                 else f'Tenancy for {m.unit.label} ends on {m.lease_end:%d %b %Y}')
        body = 'Renew the tenancy or request a move-out.' if ended else 'Plan a renewal or a move-out.'
        owners = [o.user for o in current(m.unit).filter(role=M.Role.OWNER)]
        notify([m.user, *owners], title, body, Notification.Category.COMMUNITY, {'membership_id': m.id})
        notify_community_staff(m.unit.community, MANAGER_ROLES, title, f'{_name(m)} · {body}',
                               Notification.Category.COMMUNITY, {'membership_id': m.id}, tower=m.unit.tower)
        m.lease_reminder_sent = today
        m.save(update_fields=['lease_reminder_sent'])
        sent += 1
    return sent
