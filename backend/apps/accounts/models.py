import hashlib
import uuid

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone

DEFAULT_NOTIFICATION_PREFS = {
    'visitor_at_gate': True,
    'daily_help_entry': True,
    'deliveries': True,
    'notices': True,
    'payment_reminders': True,
    'polls_events': False,
    'forum_replies': False,
    'helpdesk_updates': True,
}

DEFAULT_PRIVACY_PREFS = {
    # Opt-in (PDPL consent): residents appear in the directory only after they switch this on.
    'show_in_directory': False,
    'show_phone': False,
    'show_unit': True,
    'allow_messages': True,
    'allow_guard_calls': True,
}


def default_notification_prefs():
    return dict(DEFAULT_NOTIFICATION_PREFS)


def default_privacy_prefs():
    return dict(DEFAULT_PRIVACY_PREFS)


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, phone, password=None, **extra):
        if not phone:
            raise ValueError('Phone is required')
        user = self.model(phone=phone, **extra)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, phone, password, **extra):
        extra.setdefault('is_staff', True)
        extra.setdefault('is_superuser', True)
        return self.create_user(phone, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """Phone-first user (E.164, e.g. +971501234567). Email is optional."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    phone = models.CharField(max_length=20, unique=True)
    email = models.EmailField(unique=True, null=True, blank=True)
    full_name = models.CharField(max_length=150, blank=True)
    avatar = models.ImageField(upload_to='avatars/', null=True, blank=True)
    country = models.ForeignKey('locations.Country', on_delete=models.SET_NULL, null=True, blank=True)
    language = models.CharField(max_length=8, default='en')
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False, help_text='Platform admin: can manage countries and communities.')
    date_joined = models.DateTimeField(default=timezone.now)
    # Two-factor authentication (authenticator app). The secret is stored encrypted.
    totp_secret = models.TextField(blank=True, editable=False)
    totp_enabled = models.BooleanField(default=False)
    #: Set when the person asked to delete their account; personal data is anonymised.
    anonymized_at = models.DateTimeField(null=True, blank=True, editable=False)

    objects = UserManager()

    USERNAME_FIELD = 'phone'
    REQUIRED_FIELDS = ['full_name']

    class Meta:
        ordering = ['full_name']

    def __str__(self):
        return self.full_name or self.phone

    def save(self, *args, **kwargs):
        if not self.email:
            self.email = None
        super().save(*args, **kwargs)


class UserSettings(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='app_settings')
    notification_prefs = models.JSONField(default=default_notification_prefs)
    privacy_prefs = models.JSONField(default=default_privacy_prefs)

    class Meta:
        verbose_name_plural = 'user settings'

    @classmethod
    def for_user(cls, user):
        obj, _ = cls.objects.get_or_create(user=user)
        return obj


def hash_code(code: str) -> str:
    return hashlib.sha256(f'{settings.SECRET_KEY}:{code}'.encode()).hexdigest()


class OTPCode(models.Model):
    phone = models.CharField(max_length=20, db_index=True)
    code_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    is_used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def is_expired(self):
        return timezone.now() >= self.expires_at

    def matches(self, code: str) -> bool:
        return self.code_hash == hash_code(code)


class DeviceSession(models.Model):
    """One signed-in device. Every token carries its id (``sid``); ending the session signs that device out."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='device_sessions')
    device = models.CharField(max_length=200, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    two_factor = models.BooleanField(default=False, help_text='Signed in with an authenticator code')
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(default=timezone.now)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ['-last_seen_at']

    @property
    def is_active(self):
        return self.revoked_at is None

    @classmethod
    def revoke_all(cls, user, reason, keep=None):
        qs = cls.objects.filter(user=user, revoked_at__isnull=True)
        if keep:
            qs = qs.exclude(pk=keep)
        return qs.update(revoked_at=timezone.now(), revoked_reason=reason)


class ConsentRecord(models.Model):
    """Recorded consent (PDPL): what the person agreed to or withdrew, which version, when and from where."""

    class Kind(models.TextChoices):
        TERMS = 'terms', 'Terms of use'
        PRIVACY = 'privacy', 'Privacy policy'
        DIRECTORY = 'directory', 'Show me in the resident directory'
        PHONE = 'phone', 'Show my phone number to residents'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='consents')
    kind = models.CharField(max_length=20, choices=Kind.choices)
    version = models.CharField(max_length=20, blank=True)
    granted = models.BooleanField()
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
