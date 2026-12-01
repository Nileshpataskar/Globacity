from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from .models import DEFAULT_NOTIFICATION_PREFS, DEFAULT_PRIVACY_PREFS, User, UserSettings


class UserSerializer(serializers.ModelSerializer):
    is_platform_admin = serializers.BooleanField(source='is_staff', read_only=True)
    has_password = serializers.SerializerMethodField()
    two_factor_enabled = serializers.BooleanField(source='totp_enabled', read_only=True)
    two_factor_setup_required = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['id', 'phone', 'email', 'full_name', 'avatar', 'country', 'language', 'is_platform_admin',
                  'has_password', 'two_factor_enabled', 'two_factor_setup_required', 'date_joined']
        read_only_fields = ['id', 'phone', 'country', 'date_joined']

    def get_has_password(self, obj) -> bool:
        return bool(obj.password) and obj.has_usable_password()

    def get_two_factor_setup_required(self, obj) -> bool:
        """True when the admin must turn on 2FA before management features work (REQUIRE_ADMIN_2FA)."""
        from django.conf import settings

        from .security import is_admin_user

        return bool(getattr(settings, 'REQUIRE_ADMIN_2FA', False) and not obj.totp_enabled and is_admin_user(obj))


class UserMiniSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'full_name', 'phone', 'avatar']


class OTPRequestSerializer(serializers.Serializer):
    phone = serializers.CharField(help_text='International format, e.g. +971501234567')
    purpose = serializers.ChoiceField(
        choices=['login', 'signup'], required=False,
        help_text='login: the number must already have an account. signup: the number must be new. '
                  'Omit for the legacy behaviour (sign in or create).')


class OTPRequestResponseSerializer(serializers.Serializer):
    detail = serializers.CharField()
    expires_in = serializers.IntegerField()
    debug_code = serializers.CharField(required=False, help_text='Only returned when DEBUG=true')


class OTPVerifySerializer(serializers.Serializer):
    phone = serializers.CharField()
    code = serializers.CharField(min_length=6, max_length=6)
    full_name = serializers.CharField(required=False, allow_blank=True, help_text='Used when creating a new account')
    purpose = serializers.ChoiceField(choices=['login', 'signup'], required=False,
                                      help_text='login: never creates an account.')
    accept_terms = serializers.BooleanField(required=False, default=False,
                                            help_text='Sign-up: the person accepted the terms of use and privacy policy')


class AuthResponseSerializer(serializers.Serializer):
    access = serializers.CharField(required=False)
    refresh = serializers.CharField(required=False)
    is_new_user = serializers.BooleanField(required=False)
    user = UserSerializer(required=False)
    two_factor_required = serializers.BooleanField(
        required=False, help_text='When true there are no tokens yet: send `ticket` + authenticator code to /auth/2fa/verify/')
    ticket = serializers.CharField(required=False)


class TwoFactorVerifySerializer(serializers.Serializer):
    ticket = serializers.CharField()
    code = serializers.CharField(max_length=10)


class TwoFactorCodeSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=10)


class TwoFactorSetupSerializer(serializers.Serializer):
    secret = serializers.CharField()
    otpauth_uri = serializers.CharField()
    qr_svg = serializers.CharField(help_text='data: URI of a QR code to scan with the authenticator app')


class DeviceSessionSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    device = serializers.CharField()
    ip_address = serializers.CharField(allow_null=True)
    two_factor = serializers.BooleanField()
    created_at = serializers.DateTimeField()
    last_seen_at = serializers.DateTimeField()
    is_current = serializers.BooleanField()


class DeleteAccountSerializer(serializers.Serializer):
    confirm = serializers.CharField(help_text='Type DELETE to confirm')


class ConsentSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=['terms', 'privacy', 'directory', 'phone'])
    granted = serializers.BooleanField()
    version = serializers.CharField(required=False, allow_blank=True)
    created_at = serializers.DateTimeField(read_only=True)


class PasswordLoginSerializer(serializers.Serializer):
    identifier = serializers.CharField(help_text='Email or phone (+971...)')
    password = serializers.CharField()


class RefreshSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()


class ResetPasswordSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(validators=[validate_password])


class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(required=False, allow_blank=True)
    new_password = serializers.CharField(validators=[validate_password])


class DetailSerializer(serializers.Serializer):
    detail = serializers.CharField()


def _validate_prefs(value, defaults, field):
    if not isinstance(value, dict):
        raise serializers.ValidationError('Must be an object.')
    unknown = set(value) - set(defaults)
    if unknown:
        raise serializers.ValidationError(f'Unknown keys: {", ".join(sorted(unknown))}')
    if not all(isinstance(v, bool) for v in value.values()):
        raise serializers.ValidationError('Values must be true/false.')
    return value


class UserSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserSettings
        fields = ['notification_prefs', 'privacy_prefs']

    def validate_notification_prefs(self, value):
        return _validate_prefs(value, DEFAULT_NOTIFICATION_PREFS, 'notification_prefs')

    def validate_privacy_prefs(self, value):
        return _validate_prefs(value, DEFAULT_PRIVACY_PREFS, 'privacy_prefs')

    def update(self, instance, validated_data):
        # Merge partial updates instead of replacing the whole object.
        for field in ('notification_prefs', 'privacy_prefs'):
            if field in validated_data:
                setattr(instance, field, {**getattr(instance, field), **validated_data[field]})
        instance.save()
        return instance
