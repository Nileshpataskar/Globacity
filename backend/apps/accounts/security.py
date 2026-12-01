"""Security building blocks: field encryption, two-factor (authenticator app), device sessions, 2FA enforcement.

* Encryption   -> ``encrypt`` / ``decrypt`` (Fernet, key from ``FIELD_ENCRYPTION_KEY`` or derived from SECRET_KEY).
* Sessions     -> every token carries ``sid`` (a ``DeviceSession``) and ``mfa`` (signed in with 2FA).
                  Revoking the session signs that device out on its next request.
* 2FA          -> TOTP codes from Google Authenticator, Microsoft Authenticator, Authy...
                  With ``REQUIRE_ADMIN_2FA`` on, admins must set it up before using management APIs.
"""

import base64
import hashlib
from datetime import timedelta

import pyotp
from django.conf import settings
from django.core import signing
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken

# ---------------------------------------------------------------------------
# Field encryption
# ---------------------------------------------------------------------------


def _fernet():
    from cryptography.fernet import Fernet

    key = getattr(settings, 'FIELD_ENCRYPTION_KEY', '') or base64.urlsafe_b64encode(
        hashlib.sha256(f'field-encryption:{settings.SECRET_KEY}'.encode()).digest()).decode()
    return Fernet(key.encode())


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode() if value else ''


def decrypt(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode() if value else ''


# ---------------------------------------------------------------------------
# Request helpers
# ---------------------------------------------------------------------------


def client_ip(request):
    request = getattr(request, '_request', request)
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    ip = forwarded.split(',')[0].strip() if forwarded else request.META.get('REMOTE_ADDR')
    return ip or None


def device_name(request):
    request = getattr(request, '_request', request)
    name = request.META.get('HTTP_X_DEVICE_NAME') or request.META.get('HTTP_USER_AGENT') or 'Unknown device'
    return name[:200]


# ---------------------------------------------------------------------------
# Sessions and tokens
# ---------------------------------------------------------------------------


def issue_tokens(user, request, two_factor=False):
    """New device session + JWT pair carrying ``sid`` and ``mfa``."""
    from .models import DeviceSession

    session = DeviceSession.objects.create(user=user, device=device_name(request), ip_address=client_ip(request),
                                           two_factor=two_factor)
    refresh = RefreshToken.for_user(user)
    refresh['sid'] = str(session.pk)
    refresh['mfa'] = two_factor
    from django.contrib.auth.models import update_last_login

    update_last_login(None, user)
    return refresh


class SessionJWTAuthentication(JWTAuthentication):
    """JWT auth that also rejects tokens of a signed-out device session."""

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        sid = validated_token.get('sid')
        if sid:
            from .models import DeviceSession

            row = DeviceSession.objects.filter(pk=sid).values('revoked_at', 'last_seen_at').first()
            if row is None or row['revoked_at'] is not None:
                raise AuthenticationFailed('You were signed out on this device. Please sign in again.',
                                           code='session_ended')
            if timezone.now() - row['last_seen_at'] > timedelta(minutes=5):
                DeviceSession.objects.filter(pk=sid).update(last_seen_at=timezone.now())
        return user


class SessionTokenRefreshSerializer(TokenRefreshSerializer):
    """Refresh is refused once the device session has been ended (sign-out, role change, account deletion)."""

    def validate(self, attrs):
        from .models import DeviceSession

        try:
            sid = RefreshToken(attrs['refresh']).get('sid')
        except Exception:
            raise InvalidToken('Token is invalid or expired')
        if sid and not DeviceSession.objects.filter(pk=sid, revoked_at__isnull=True).exists():
            raise InvalidToken('You were signed out on this device. Please sign in again.')
        return super().validate(attrs)


def user_from_access_token(token):
    """For WebSockets: the active user of a valid access token whose session is still open, else None."""
    from rest_framework_simplejwt.exceptions import TokenError
    from rest_framework_simplejwt.tokens import AccessToken

    from .models import DeviceSession, User

    try:
        t = AccessToken(token)
        sid = t.get('sid')
        if sid and not DeviceSession.objects.filter(pk=sid, revoked_at__isnull=True).exists():
            return None
        return User.objects.get(pk=t['user_id'], is_active=True)
    except (TokenError, KeyError, User.DoesNotExist):
        return None


# ---------------------------------------------------------------------------
# Two-factor authentication (TOTP)
# ---------------------------------------------------------------------------

TICKET_SALT = 'two-factor-login'
TICKET_MAX_AGE = 300


def totp_for(user):
    return pyotp.TOTP(decrypt(user.totp_secret)) if user.totp_secret else None


def verify_totp(user, code):
    totp = totp_for(user)
    code = (code or '').replace(' ', '')
    return bool(totp and code.isdigit() and totp.verify(code, valid_window=1))


def two_factor_ticket(user):
    """Short-lived signed proof that the first factor (password / OTP) passed."""
    return signing.dumps({'uid': str(user.pk)}, salt=TICKET_SALT)


def user_from_ticket(ticket):
    from .models import User

    try:
        data = signing.loads(ticket, salt=TICKET_SALT, max_age=TICKET_MAX_AGE)
    except signing.BadSignature:
        return None
    return User.objects.filter(pk=data.get('uid'), is_active=True).first()


def is_admin_user(user):
    """Platform admin or anyone with a management / finance / read-only role."""
    if not (user and user.is_authenticated):
        return False
    if user.is_staff:
        return True
    from apps.communities.models import StaffMember
    from apps.core.permissions import FINANCE_ROLES, MANAGER_ROLES, READ_ONLY_ROLES

    return StaffMember.objects.filter(user=user, is_active=True,
                                      role__in=MANAGER_ROLES + FINANCE_ROLES + READ_ONLY_ROLES).exists()


def enforce_admin_2fa(request):
    """Management APIs: a 2FA user must have signed in with the code; with REQUIRE_ADMIN_2FA, admins must set it up."""
    user = request.user
    token = getattr(request, 'auth', None)
    signed_with_2fa = bool(token is not None and hasattr(token, 'get') and token.get('mfa'))
    if user.totp_enabled and token is not None and hasattr(token, 'get') and not signed_with_2fa:
        raise PermissionDenied({'code': 'two_factor_required',
                                'detail': 'Sign in again with your authenticator code to use management features.'})
    if getattr(settings, 'REQUIRE_ADMIN_2FA', False) and not user.totp_enabled:
        raise PermissionDenied({'code': 'two_factor_setup_required',
                                'detail': 'Turn on two-factor authentication in the admin dashboard (Security page) to use management features.'})
