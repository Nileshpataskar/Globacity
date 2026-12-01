import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from drf_spectacular.utils import extend_schema
from rest_framework import generics, permissions, status
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from . import security
from .models import ConsentRecord, DeviceSession, OTPCode, User, UserSettings, hash_code
from .phone import normalize_phone
from .serializers import (
    AuthResponseSerializer,
    ChangePasswordSerializer,
    ConsentSerializer,
    DeleteAccountSerializer,
    DetailSerializer,
    DeviceSessionSerializer,
    TwoFactorCodeSerializer,
    TwoFactorSetupSerializer,
    TwoFactorVerifySerializer,
    ForgotPasswordSerializer,
    OTPRequestResponseSerializer,
    OTPRequestSerializer,
    OTPVerifySerializer,
    PasswordLoginSerializer,
    RefreshSerializer,
    ResetPasswordSerializer,
    UserSerializer,
    UserSettingsSerializer,
)
from .sms import send_sms


def auth_payload(user, request, is_new_user=False, two_factor=False):
    refresh = security.issue_tokens(user, request, two_factor=two_factor)
    return {
        'access': str(refresh.access_token),
        'refresh': str(refresh),
        'is_new_user': is_new_user,
        'user': UserSerializer(user).data,
    }


def sign_in(user, request, is_new_user=False):
    """First factor passed. With 2FA on, return a short-lived ticket instead of tokens."""
    if user.totp_enabled:
        return {'two_factor_required': True, 'ticket': security.two_factor_ticket(user),
                'detail': 'Enter the 6-digit code from your authenticator app.'}
    return auth_payload(user, request, is_new_user=is_new_user)


def record_consent(user, request, kind, granted, version=''):
    ConsentRecord.objects.create(user=user, kind=kind, granted=granted, version=version,
                                 ip_address=security.client_ip(request))


class OTPRequestView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_scope = 'otp'

    @extend_schema(request=OTPRequestSerializer, responses=OTPRequestResponseSerializer, tags=['Auth'])
    def post(self, request):
        s = OTPRequestSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        phone, _ = normalize_phone(s.validated_data['phone'])
        purpose = s.validated_data.get('purpose')
        existing = User.objects.filter(phone=phone).first()
        if purpose == 'login' and existing is None:
            return Response({'code': 'not_registered',
                             'detail': 'This number is not registered yet. Please sign up first.'}, status=404)
        if purpose == 'login' and not existing.is_active:
            return Response({'code': 'disabled', 'detail': 'This account is disabled. Contact your community office.'},
                            status=403)
        if purpose == 'signup' and existing is not None:
            return Response({'code': 'already_registered',
                             'detail': 'This number is already registered. Please sign in instead.'}, status=409)
        code = f'{secrets.randbelow(1_000_000):06d}'
        OTPCode.objects.filter(phone=phone, is_used=False).update(is_used=True)
        OTPCode.objects.create(
            phone=phone, code_hash=hash_code(code),
            expires_at=timezone.now() + timedelta(seconds=settings.OTP_TTL_SECONDS),
        )
        send_sms(phone, f'Your verification code is {code}')
        body = {'detail': 'Verification code sent.', 'expires_in': settings.OTP_TTL_SECONDS}
        if settings.OTP_SHOW_CODE:
            body['debug_code'] = code
        return Response(body)


class OTPVerifyView(APIView):
    """Verifies the OTP and signs in. Creates the account on first login."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_scope = 'verify'

    @extend_schema(request=OTPVerifySerializer, responses=AuthResponseSerializer, tags=['Auth'])
    def post(self, request):
        s = OTPVerifySerializer(data=request.data)
        s.is_valid(raise_exception=True)
        phone, country = normalize_phone(s.validated_data['phone'])
        otp = OTPCode.objects.filter(phone=phone, is_used=False).first()
        if otp is None or otp.is_expired:
            raise ValidationError({'code': 'Code expired. Request a new one.'})
        if otp.attempts >= settings.OTP_MAX_ATTEMPTS:
            raise ValidationError({'code': 'Too many attempts. Request a new code.'})
        if not otp.matches(s.validated_data['code']):
            otp.attempts += 1
            otp.save(update_fields=['attempts'])
            raise ValidationError({'code': 'Incorrect code.'})
        otp.is_used = True
        otp.save(update_fields=['is_used'])

        if s.validated_data.get('purpose') == 'login' and not User.objects.filter(phone=phone).exists():
            return Response({'code': 'not_registered',
                             'detail': 'This number is not registered yet. Please sign up first.'}, status=404)
        user, created = User.objects.get_or_create(
            phone=phone,
            defaults={
                'full_name': s.validated_data.get('full_name', ''),
                'country': country,
                'language': country.default_language,
            },
        )
        if created:
            user.set_unusable_password()
            user.save(update_fields=['password'])
        if not user.is_active:
            raise AuthenticationFailed('This account is disabled.')
        if s.validated_data.get('accept_terms'):
            record_consent(user, request, 'terms', True, settings.TERMS_VERSION)
            record_consent(user, request, 'privacy', True, settings.PRIVACY_VERSION)
        return Response(sign_in(user, request, is_new_user=created))


class PasswordLoginView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_scope = 'login'

    @extend_schema(request=PasswordLoginSerializer, responses=AuthResponseSerializer, tags=['Auth'])
    def post(self, request):
        s = PasswordLoginSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        ident = s.validated_data['identifier'].strip()
        lookup = {'email__iexact': ident} if '@' in ident else {'phone': ident.replace(' ', '')}
        user = User.objects.filter(**lookup).first()
        if not user or not user.is_active or not user.check_password(s.validated_data['password']):
            raise AuthenticationFailed('Invalid credentials.')
        return Response(sign_in(user, request))


class LogoutView(APIView):
    @extend_schema(request=RefreshSerializer, responses=DetailSerializer, tags=['Auth'])
    def post(self, request):
        s = RefreshSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            token = RefreshToken(s.validated_data['refresh'])
            sid = token.get('sid')
            token.blacklist()
            if sid:
                DeviceSession.objects.filter(pk=sid, user=request.user, revoked_at__isnull=True).update(
                    revoked_at=timezone.now(), revoked_reason='signed_out')
        except TokenError:
            pass
        return Response({'detail': 'Logged out.'})


# ---------------------------------------------------------------------------
# Two-factor authentication
# ---------------------------------------------------------------------------


class TwoFactorVerifyView(APIView):
    """Second step of sign-in for accounts with 2FA: the ticket from the first step + the authenticator code."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_scope = 'verify'

    @extend_schema(request=TwoFactorVerifySerializer, responses=AuthResponseSerializer, tags=['Auth'])
    def post(self, request):
        s = TwoFactorVerifySerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = security.user_from_ticket(s.validated_data['ticket'])
        if user is None:
            raise ValidationError({'ticket': 'Sign-in expired. Please start again.'})
        if not security.verify_totp(user, s.validated_data['code']):
            raise ValidationError({'code': 'Incorrect code. Check the time on your phone and try again.'})
        return Response(auth_payload(user, request, two_factor=True))


class TwoFactorSetupView(APIView):
    """Step 1: create a secret and a QR code to scan with Google / Microsoft Authenticator."""

    @extend_schema(request=None, responses=TwoFactorSetupSerializer, tags=['Me · Security'])
    def post(self, request):
        import pyotp
        import segno

        user = request.user
        if user.totp_enabled:
            raise ValidationError({'detail': 'Two-factor authentication is already on.'})
        secret = pyotp.random_base32()
        user.totp_secret = security.encrypt(secret)
        user.save(update_fields=['totp_secret'])
        uri = pyotp.TOTP(secret).provisioning_uri(name=user.email or user.phone, issuer_name='GlobaCity')
        qr = segno.make(uri, error='m').svg_data_uri(scale=6, border=2)
        return Response({'secret': secret, 'otpauth_uri': uri, 'qr_svg': qr})


class TwoFactorEnableView(APIView):
    """Step 2: confirm with a code. Signs out every other device and returns new tokens for this one."""

    @extend_schema(request=TwoFactorCodeSerializer, responses=AuthResponseSerializer, tags=['Me · Security'])
    def post(self, request):
        s = TwoFactorCodeSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = request.user
        if user.totp_enabled:
            raise ValidationError({'detail': 'Two-factor authentication is already on.'})
        if not user.totp_secret or not security.verify_totp(user, s.validated_data['code']):
            raise ValidationError({'code': 'Incorrect code. Scan the QR code again and enter the current code.'})
        user.totp_enabled = True
        user.save(update_fields=['totp_enabled'])
        DeviceSession.revoke_all(user, reason='two_factor_enabled')
        return Response(auth_payload(user, request, two_factor=True))


class TwoFactorDisableView(APIView):
    @extend_schema(request=TwoFactorCodeSerializer, responses=DetailSerializer, tags=['Me · Security'])
    def post(self, request):
        s = TwoFactorCodeSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = request.user
        if not user.totp_enabled:
            raise ValidationError({'detail': 'Two-factor authentication is not on.'})
        if settings.REQUIRE_ADMIN_2FA and security.is_admin_user(user):
            raise ValidationError({'detail': 'Two-factor authentication is required for admin accounts.'})
        if not security.verify_totp(user, s.validated_data['code']):
            raise ValidationError({'code': 'Incorrect code.'})
        user.totp_enabled = False
        user.totp_secret = ''
        user.save(update_fields=['totp_enabled', 'totp_secret'])
        return Response({'detail': 'Two-factor authentication is off.'})


# ---------------------------------------------------------------------------
# Signed-in devices
# ---------------------------------------------------------------------------


def _current_sid(request):
    token = getattr(request, 'auth', None)
    return str(token.get('sid')) if token is not None and hasattr(token, 'get') and token.get('sid') else None


class SessionListView(APIView):
    @extend_schema(responses=DeviceSessionSerializer(many=True), tags=['Me · Security'])
    def get(self, request):
        current = _current_sid(request)
        rows = DeviceSession.objects.filter(user=request.user, revoked_at__isnull=True)[:50]
        return Response([{'id': r.pk, 'device': r.device, 'ip_address': r.ip_address, 'two_factor': r.two_factor,
                          'created_at': r.created_at, 'last_seen_at': r.last_seen_at,
                          'is_current': str(r.pk) == current} for r in rows])


class SessionDetailView(APIView):
    @extend_schema(responses=DetailSerializer, tags=['Me · Security'])
    def delete(self, request, pk):
        n = DeviceSession.objects.filter(pk=pk, user=request.user, revoked_at__isnull=True).update(
            revoked_at=timezone.now(), revoked_reason='signed_out_remotely')
        if not n:
            raise ValidationError({'detail': 'This device is already signed out.'})
        return Response({'detail': 'Device signed out.'})


class SignOutOthersView(APIView):
    @extend_schema(request=None, responses=DetailSerializer, tags=['Me · Security'])
    def post(self, request):
        n = DeviceSession.revoke_all(request.user, reason='signed_out_remotely', keep=_current_sid(request))
        return Response({'detail': f'Signed out {n} other device{"s" if n != 1 else ""}.'})


# ---------------------------------------------------------------------------
# Privacy: consent, data export, account deletion
# ---------------------------------------------------------------------------


class ConsentView(APIView):
    """Consent history (PDPL). POST records a new choice, e.g. accepting a new privacy policy version."""

    @extend_schema(responses=ConsentSerializer(many=True), tags=['Me · Privacy'])
    def get(self, request):
        return Response(ConsentSerializer(ConsentRecord.objects.filter(user=request.user)[:100], many=True).data)

    @extend_schema(request=ConsentSerializer, responses=ConsentSerializer, tags=['Me · Privacy'])
    def post(self, request):
        s = ConsentSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        version = s.validated_data.get('version') or {'terms': settings.TERMS_VERSION,
                                                     'privacy': settings.PRIVACY_VERSION}.get(s.validated_data['kind'], '')
        record_consent(request.user, request, s.validated_data['kind'], s.validated_data['granted'], version)
        return Response(ConsentSerializer(ConsentRecord.objects.filter(user=request.user).first()).data, status=201)


class DataExportView(APIView):
    """Download a copy of all personal data held about you (JSON)."""

    @extend_schema(responses={(200, 'application/json'): dict}, tags=['Me · Privacy'])
    def get(self, request):
        import json

        from django.http import HttpResponse

        from apps.audit.services import record

        from .privacy import export_user_data

        data = export_user_data(request.user)
        record(action='data_export', user=request.user, object_type='me/export', method='GET', path=request.path,
               status_code=200, ip=security.client_ip(request))
        resp = HttpResponse(json.dumps(data, indent=2, default=str), content_type='application/json')
        resp['Content-Disposition'] = 'attachment; filename="my-globacity-data.json"'
        return resp


class DeleteAccountView(APIView):
    """Right to erasure. Personal details are removed and the account is closed; bills and payments are kept
    without your name, as the law requires financial records to be retained."""

    @extend_schema(request=DeleteAccountSerializer, responses=DetailSerializer, tags=['Me · Privacy'])
    def post(self, request):
        s = DeleteAccountSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        if s.validated_data['confirm'].strip().upper() != 'DELETE':
            raise ValidationError({'confirm': 'Type DELETE to confirm.'})
        if request.user.is_staff:
            raise ValidationError({'detail': 'Platform admin accounts must be removed by another platform admin.'})
        from .privacy import anonymise_user

        anonymise_user(request.user)
        return Response({'detail': 'Your account has been deleted.'})


class LegalView(APIView):
    """Current versions and links of the terms of use and privacy policy (shown at sign-up)."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    @extend_schema(responses=dict, tags=['General'])
    def get(self, request):
        return Response({
            'terms': {'version': settings.TERMS_VERSION, 'url': request.build_absolute_uri('/legal/terms/')},
            'privacy': {'version': settings.PRIVACY_VERSION, 'url': request.build_absolute_uri('/legal/privacy/')},
        })


class ForgotPasswordView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_scope = 'otp'

    @extend_schema(request=ForgotPasswordSerializer, responses=DetailSerializer, tags=['Auth'])
    def post(self, request):
        s = ForgotPasswordSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = User.objects.filter(email__iexact=s.validated_data['email'], is_active=True).first()
        if user:
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
            send_mail(
                'Reset your password',
                f'Use these values in the app to reset your password.\nuid: {uid}\ntoken: {token}',
                settings.DEFAULT_FROM_EMAIL,
                [user.email],
            )
        return Response({'detail': 'If that email is registered, a reset link has been sent.'})


class ResetPasswordView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    @extend_schema(request=ResetPasswordSerializer, responses=DetailSerializer, tags=['Auth'])
    def post(self, request):
        s = ResetPasswordSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            user = User.objects.get(pk=force_str(urlsafe_base64_decode(s.validated_data['uid'])))
        except (User.DoesNotExist, ValueError, TypeError, OverflowError):
            raise ValidationError({'uid': 'Invalid reset link.'})
        if not default_token_generator.check_token(user, s.validated_data['token']):
            raise ValidationError({'token': 'Reset link is invalid or has expired.'})
        user.set_password(s.validated_data['new_password'])
        user.save(update_fields=['password'])
        return Response({'detail': 'Password updated.'})


class ChangePasswordView(APIView):
    @extend_schema(request=ChangePasswordSerializer, responses=DetailSerializer, tags=['Me'])
    def post(self, request):
        s = ChangePasswordSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = request.user
        has_password = bool(user.password) and user.has_usable_password()
        if has_password and not user.check_password(s.validated_data.get('old_password', '')):
            raise ValidationError({'old_password': 'Incorrect password.'})
        user.set_password(s.validated_data['new_password'])
        user.save(update_fields=['password'])
        return Response({'detail': 'Password updated.'}, status=status.HTTP_200_OK)


class MeView(generics.RetrieveUpdateAPIView):
    """Profile. PATCH as JSON, or multipart with an ``avatar`` file to upload a photo."""

    serializer_class = UserSerializer
    http_method_names = ['get', 'patch']
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get_object(self):
        return self.request.user


class MeSettingsView(generics.RetrieveUpdateAPIView):
    serializer_class = UserSettingsSerializer
    http_method_names = ['get', 'patch']

    def get_object(self):
        return UserSettings.for_user(self.request.user)

    def perform_update(self, serializer):
        before = dict(serializer.instance.privacy_prefs)
        obj = serializer.save()
        # Directory visibility and phone sharing are optional uses of personal data: keep a consent record.
        for key, kind in (('show_in_directory', 'directory'), ('show_phone', 'phone')):
            if key in obj.privacy_prefs and obj.privacy_prefs[key] != before.get(key):
                record_consent(self.request.user, self.request, kind, obj.privacy_prefs[key])
