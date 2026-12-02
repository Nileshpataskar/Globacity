"""Platform admins create management users and decide exactly what each one can manage.

One person, many grants: each grant is a community + role, optionally limited to some towers of that community.
Examples: "admin of Lodha Belmondo (whole community)", "manager of Waters Edge, towers A and B only",
"finance admin of three communities". Grants are stored as ``StaffMember`` rows, so all existing scoping,
read-only roles and audit rules apply unchanged.
"""

from django.contrib.auth.password_validation import validate_password
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.models import User
from apps.accounts.phone import normalize_phone
from apps.core.permissions import IsPlatformAdmin

from .models import Community, StaffMember, Tower

#: Roles that use the admin dashboard. Guards and facility staff are managed per community on the Staff page.
ADMIN_ROLES = ('admin', 'manager', 'finance', 'auditor', 'committee')


class GrantSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    community = serializers.PrimaryKeyRelatedField(queryset=Community.objects.all())
    community_name = serializers.CharField(source='community.name', read_only=True)
    role = serializers.ChoiceField(choices=[(r, StaffMember.Role(r).label) for r in ADMIN_ROLES])
    role_label = serializers.CharField(source='get_role_display', read_only=True)
    towers = serializers.PrimaryKeyRelatedField(queryset=Tower.objects.all(), many=True, required=False,
                                                help_text='Empty = the whole community')
    tower_names = serializers.SerializerMethodField()

    def get_tower_names(self, obj) -> list[str]:
        return [t.name for t in obj.towers.all()]

    def validate(self, attrs):
        if any(t.community_id != attrs['community'].pk for t in attrs.get('towers', [])):
            raise ValidationError({'towers': f'Pick towers of {attrs["community"].name} only.'})
        return attrs


class AdminUserSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    full_name = serializers.CharField(max_length=150)
    phone = serializers.CharField(help_text='International format, e.g. +971501234567. Used to sign in.')
    email = serializers.EmailField(required=False, allow_blank=True, allow_null=True)
    password = serializers.CharField(write_only=True, required=False, allow_blank=True,
                                     help_text='Dashboard password. Leave empty to sign in with a phone code only '
                                               '(or to keep the current password when editing).')
    is_platform_admin = serializers.BooleanField(required=False, default=False,
                                                 help_text='Full access to every community, and can manage admins')
    is_active = serializers.BooleanField(required=False, default=True)
    access = GrantSerializer(many=True, required=False)
    has_password = serializers.SerializerMethodField()
    two_factor_enabled = serializers.BooleanField(read_only=True, source='totp_enabled')
    last_login = serializers.DateTimeField(read_only=True)

    def get_has_password(self, obj) -> bool:
        return bool(obj.password) and obj.has_usable_password()

    def to_representation(self, user):
        data = super().to_representation(user)
        data['is_platform_admin'] = user.is_staff
        data['access'] = GrantSerializer(getattr(user, 'admin_grants', []), many=True).data
        return data

    def validate_phone(self, value):
        try:
            phone, _ = normalize_phone(value)
        except ValidationError as e:  # bad format / unsupported country
            detail = e.detail.get('phone', e.detail) if isinstance(e.detail, dict) else e.detail
            raise ValidationError(detail)
        return phone

    def validate_password(self, value):
        if value:
            validate_password(value)
        return value

    def validate(self, attrs):
        grants = attrs.get('access')
        if grants is not None:
            seen = set()
            for g in grants:
                key = (g['community'].pk, g['role'])
                if key in seen:
                    raise ValidationError({'access': f'{g["community"].name} is listed twice with the same role.'})
                seen.add(key)
        platform = attrs.get('is_platform_admin', getattr(self.instance, 'is_staff', False))
        has_grants = bool(grants) if grants is not None else bool(self.instance and self.instance.admin_grants)
        if not platform and not has_grants:
            raise ValidationError({'access': 'Give access to at least one community (or make them a platform admin).'})
        return attrs


def admins_queryset():
    grants = StaffMember.objects.filter(role__in=ADMIN_ROLES).select_related('community').prefetch_related('towers') \
        .order_by('community__name', 'role')
    return User.objects.filter(Q(is_staff=True) | Q(staff_roles__role__in=ADMIN_ROLES)).distinct() \
        .prefetch_related(Prefetch('staff_roles', queryset=grants, to_attr='admin_grants')).order_by('full_name')


@extend_schema(tags=['Platform'])
class PlatformAdminViewSet(viewsets.ModelViewSet):
    """Management users and what they can manage (platform admins only).

    ``access`` is the full list of grants: saving replaces the person's dashboard roles with exactly this list.
    Guard / facility roles are not touched.
    """

    serializer_class = AdminUserSerializer
    permission_classes = [IsAuthenticated, IsPlatformAdmin]
    filter_backends = []

    def get_queryset(self):
        qs = admins_queryset()
        term = self.request.query_params.get('search')
        if term:
            qs = qs.filter(Q(full_name__icontains=term) | Q(phone__icontains=term) | Q(email__icontains=term))
        community = self.request.query_params.get('community')
        if community:
            # Platform admins manage every community, so they are listed too.
            granted = StaffMember.objects.filter(community_id=community, role__in=ADMIN_ROLES).values('user_id')
            qs = qs.filter(Q(is_staff=True) | Q(pk__in=granted))
        return qs

    def _reload(self, user):
        return admins_queryset().get(pk=user.pk)

    @transaction.atomic
    def _save(self, user, data, creating):
        for field in ('full_name', 'phone'):
            if field in data:
                setattr(user, field, data[field])
        if 'email' in data:
            user.email = data['email'] or None
        if 'is_active' in data:
            user.is_active = data['is_active']
        if 'is_platform_admin' in data:
            if not data['is_platform_admin'] and user.pk == self.request.user.pk:
                raise ValidationError({'is_platform_admin': "You can't remove your own platform admin access."})
            user.is_staff = data['is_platform_admin']
        if data.get('password'):
            user.set_password(data['password'])
        elif creating and not user.has_usable_password():
            user.set_unusable_password()
        try:
            user.save()
        except IntegrityError:
            raise ValidationError({'email': 'Another account already uses this email.'})
        if 'access' in data:
            self._sync_grants(user, data['access'])
        return user

    def _sync_grants(self, user, grants):
        existing = {(s.community_id, s.role): s for s in StaffMember.objects.filter(user=user, role__in=ADMIN_ROLES)}
        wanted = set()
        for g in grants:
            key = (g['community'].pk, g['role'])
            wanted.add(key)
            staff = existing.get(key)
            if staff is None:
                staff = StaffMember.objects.create(community=g['community'], user=user, role=g['role'],
                                                   name=user.full_name or user.phone, phone=user.phone,
                                                   designation=StaffMember.Role(g['role']).label)
            else:
                changed = []
                if not staff.is_active:
                    staff.is_active = True
                    changed.append('is_active')
                if staff.name != (user.full_name or staff.name):
                    staff.name = user.full_name
                    changed.append('name')
                if changed:
                    staff.save(update_fields=changed)
            towers = {t.pk for t in g.get('towers', [])}
            if {t.pk for t in staff.towers.all()} != towers:
                staff.towers.set(towers)
        for key, staff in existing.items():
            if key not in wanted:
                staff.delete()

    def create(self, request, *args, **kwargs):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        data = s.validated_data
        user = User.objects.filter(phone=data['phone']).first()
        if user is not None and (user.is_staff or StaffMember.objects.filter(user=user, role__in=ADMIN_ROLES).exists()):
            raise ValidationError({'phone': 'This person is already an admin. Edit them in the list instead.'})
        if user is None:
            _, country = normalize_phone(data['phone'])
            user = User(phone=data['phone'], country=country, language=country.default_language)
        user = self._save(user, data, creating=True)
        return Response(self.get_serializer(self._reload(user)).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        user = self.get_object()
        s = self.get_serializer(user, data=request.data, partial=kwargs.get('partial', False))
        s.is_valid(raise_exception=True)
        data = s.validated_data
        if 'phone' in data and User.objects.filter(phone=data['phone']).exclude(pk=user.pk).exists():
            raise ValidationError({'phone': 'Another account already uses this phone number.'})
        self._save(user, data, creating=False)
        return Response(self.get_serializer(self._reload(user)).data)

    def destroy(self, request, *args, **kwargs):
        """Remove all dashboard access (the person's account and any resident / guard roles stay)."""
        user = self.get_object()
        if user.pk == request.user.pk:
            raise ValidationError({'detail': "You can't remove your own access."})
        with transaction.atomic():
            StaffMember.objects.filter(user=user, role__in=ADMIN_ROLES).delete()
            if user.is_staff:
                user.is_staff = False
                user.save(update_fields=['is_staff'])
        return Response(status=status.HTTP_204_NO_CONTENT)
