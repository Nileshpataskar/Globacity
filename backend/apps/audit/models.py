import hashlib
import json

from django.db import models
from django.utils import timezone


class AuditLog(models.Model):
    """Permanent record of who did what, in which role, from where and when.

    Entries can't be edited or deleted: the model refuses it and, on PostgreSQL, a database trigger blocks
    UPDATE and DELETE. Each entry stores the hash of the previous one (a hash chain), so any change to an old
    entry is detectable with ``python manage.py verify_audit_log``.

    People and communities are stored as plain ids + labels (not foreign keys) so the trail survives deletions.
    """

    id = models.BigAutoField(primary_key=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    actor_id = models.UUIDField(null=True, blank=True, db_index=True)
    actor_label = models.CharField(max_length=200, blank=True)
    actor_roles = models.CharField(max_length=500, blank=True)
    community_id = models.UUIDField(null=True, blank=True, db_index=True)
    action = models.CharField(max_length=40, db_index=True)
    method = models.CharField(max_length=10, blank=True)
    path = models.CharField(max_length=300, blank=True)
    object_type = models.CharField(max_length=100, blank=True, db_index=True)
    object_id = models.CharField(max_length=64, blank=True)
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    details = models.JSONField(default=dict, blank=True)
    prev_hash = models.CharField(max_length=64, blank=True)
    hash = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ['-id']

    def __str__(self):
        return f'{self.created_at:%Y-%m-%d %H:%M} {self.actor_label} {self.action} {self.object_type}'

    def compute_hash(self):
        payload = json.dumps({
            'prev': self.prev_hash, 'at': self.created_at.isoformat() if self.created_at else '',
            'actor': str(self.actor_id or ''), 'label': self.actor_label, 'roles': self.actor_roles,
            'community': str(self.community_id or ''), 'action': self.action, 'method': self.method, 'path': self.path,
            'type': self.object_type, 'object': self.object_id, 'status': self.status_code, 'ip': self.ip_address or '',
            'details': self.details,
        }, sort_keys=True, default=str)
        return hashlib.sha256(payload.encode()).hexdigest()

    def save(self, *args, **kwargs):
        if self.pk is not None and not kwargs.pop('_allow_update', False):
            raise ValueError('Audit log entries cannot be changed.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Audit log entries cannot be deleted.')
