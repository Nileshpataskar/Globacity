"""Sign a person out everywhere when their access changes (role changed, removed, deactivated, made platform admin).

Their apps get 401 on the next request and return to the sign-in screen, so they can't keep using old rights.
"""

from django.db.models.signals import m2m_changed, post_delete, pre_save
from django.dispatch import receiver
from django.utils import timezone

from apps.communities.models import StaffMember

from .models import DeviceSession, User


def _revoke(user_id, reason):
    if user_id:
        DeviceSession.objects.filter(user_id=user_id, revoked_at__isnull=True).update(
            revoked_at=timezone.now(), revoked_reason=reason)


@receiver(pre_save, sender=StaffMember)
def staff_role_changed(sender, instance, **kwargs):
    if instance._state.adding or not instance.user_id:
        return
    old = StaffMember.objects.filter(pk=instance.pk).values('role', 'is_active', 'user_id').first()
    if old and (old['role'] != instance.role or old['is_active'] != instance.is_active):
        _revoke(old['user_id'], 'role_changed')
        if old['user_id'] != instance.user_id:
            _revoke(instance.user_id, 'role_changed')


@receiver(post_delete, sender=StaffMember)
def staff_removed(sender, instance, **kwargs):
    _revoke(instance.user_id, 'role_removed')


@receiver(m2m_changed, sender=StaffMember.towers.through)
def staff_towers_changed(sender, instance, action, **kwargs):
    if action in ('post_add', 'post_remove', 'post_clear') and isinstance(instance, StaffMember):
        _revoke(instance.user_id, 'role_changed')


@receiver(pre_save, sender=User)
def platform_admin_changed(sender, instance, **kwargs):
    if instance._state.adding:
        return
    old = User.objects.filter(pk=instance.pk).values('is_staff', 'is_active').first()
    if old and (old['is_staff'] != instance.is_staff or (old['is_active'] and not instance.is_active)):
        _revoke(instance.pk, 'role_changed')
