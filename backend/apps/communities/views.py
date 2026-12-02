from django.db import IntegrityError, transaction
from django.db.models import Count
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.generics import GenericAPIView
from rest_framework.response import Response

from apps.accounts.models import User, UserSettings
from apps.accounts.phone import normalize_phone
from apps.core.permissions import MANAGER_ROLES, IsPlatformAdmin
from apps.core.scoping import ManageViewSet, UnitScopedMixin
from apps.notifications.models import Notification
from apps.notifications.service import notify, notify_community_staff

from . import occupancy
from .models import Community, EmergencyContact, Gate, Membership, StaffMember, Tower, Unit
from .serializers import (
    BulkUnitsSerializer,
    CommunityPublicSerializer,
    CommunitySerializer,
    ContactItemSerializer,
    DirectoryResidentSerializer,
    DirectoryStaffSerializer,
    EmergencyContactSerializer,
    GateSerializer,
    GenerateUnitsResponseSerializer,
    GenerateUnitsSerializer,
    ManagedCommunitySerializer,
    ApproveMembershipSerializer,
    HouseholdMemberSerializer,
    ManageMembershipSerializer,
    MembershipSerializer,
    MoveOutSerializer,
    PersonalContactSerializer,
    StaffMemberSerializer,
    TowerPublicSerializer,
    TowerSerializer,
    UnitPublicSerializer,
    UnitSerializer,
)


def get_or_create_user(phone, full_name=''):
    phone, country = normalize_phone(phone)
    user, _ = User.objects.get_or_create(
        phone=phone, defaults={'full_name': full_name, 'country': country, 'language': country.default_language}
    )
    return user


# ---------------------------------------------------------------------------
# Platform admin
# ---------------------------------------------------------------------------


class PlatformCommunityViewSet(viewsets.ModelViewSet):
    """Register communities under a city. Assign their first admin via /manage/staff/."""

    permission_classes = [IsPlatformAdmin]
    serializer_class = CommunitySerializer
    queryset = Community.objects.select_related('city__country')
    filterset_fields = ['city', 'city__country', 'is_active']
    search_fields = ['name', 'address']


# ---------------------------------------------------------------------------
# Community management
# ---------------------------------------------------------------------------


class ManageCommunityViewSet(ManageViewSet):
    serializer_class = ManagedCommunitySerializer
    queryset = Community.objects.select_related('city__country')
    community_lookup = 'pk'
    tower_lookup = 'towers'
    http_method_names = ['get', 'patch']

    def community_from(self, data, instance=None):
        return instance


class ManageTowerViewSet(ManageViewSet):
    serializer_class = TowerSerializer
    queryset = Tower.objects.annotate(units_count=Count('units'))
    tower_lookup = 'pk'

    def tower_from(self, data, instance=None):
        # Tower admins may edit their own tower's settings; creating towers needs a community admin.
        return instance
    filterset_fields = ['community']
    search_fields = ['name', 'code']

    @extend_schema(request=BulkUnitsSerializer, responses=GenerateUnitsResponseSerializer)
    @action(detail=True, methods=['post'], url_path='bulk-units')
    def bulk_units(self, request, pk=None):
        """Create exactly the given flats (from the building-plan preview). Existing numbers are skipped."""
        tower = self.get_object()
        s = BulkUnitsSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        existing = set(tower.units.values_list('number', flat=True))
        new = []
        for u in s.validated_data['units']:
            number = u['number'].strip()
            if number and number not in existing:
                existing.add(number)
                new.append(Unit(tower=tower, number=number, floor=u.get('floor'), unit_type=u.get('unit_type') or Unit.Type.APARTMENT,
                                bedrooms=u.get('bedrooms'), area_sqft=u.get('area_sqft'),
                                status=u.get('status') or Unit.Status.READY))
        Unit.objects.bulk_create(new)
        top = max([u.floor for u in new if u.floor is not None], default=0)
        if top > tower.floors:
            tower.floors = top
            tower.save(update_fields=['floors'])
        return Response({'created': len(new), 'skipped': len(s.validated_data['units']) - len(new)})

    @extend_schema(request=GenerateUnitsSerializer, responses=GenerateUnitsResponseSerializer)
    @action(detail=True, methods=['post'], url_path='generate-units')
    def generate_units(self, request, pk=None):
        """Bulk-create units, e.g. floors 1-20 with 4 units each -> 101..2004."""
        tower = self.get_object()
        s = GenerateUnitsSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        existing = set(tower.units.values_list('number', flat=True))
        new = []
        for floor in range(d['floor_from'], d['floor_to'] + 1):
            for index in range(1, d['units_per_floor'] + 1):
                number = d['number_format'].format(floor=floor, index=index)
                if number not in existing:
                    existing.add(number)
                    new.append(Unit(tower=tower, number=number, floor=floor, unit_type=d['unit_type']))
        Unit.objects.bulk_create(new)
        total = (d['floor_to'] - d['floor_from'] + 1) * d['units_per_floor']
        if d['floor_to'] > tower.floors:
            tower.floors = d['floor_to']
            tower.save(update_fields=['floors'])
        return Response({'created': len(new), 'skipped': total - len(new)})


class ManageUnitViewSet(ManageViewSet):
    serializer_class = UnitSerializer
    queryset = Unit.objects.select_related('tower')
    community_lookup = 'tower__community'
    tower_lookup = 'tower'
    filterset_fields = ['tower', 'unit_type', 'floor', 'status']
    search_fields = ['number']

    def community_from(self, data, instance=None):
        tower = data.get('tower') or getattr(instance, 'tower', None)
        return tower.community if tower else None


class ManageGateViewSet(ManageViewSet):
    serializer_class = GateSerializer
    queryset = Gate.objects.all()
    filterset_fields = ['community', 'is_active']


class ManageMembershipViewSet(ManageViewSet):
    """Approve join requests (with conflict checks), add residents directly, edit tenancy details, move people out."""

    serializer_class = ManageMembershipSerializer
    queryset = Membership.objects.select_related('user', 'unit__tower', 'primary__user')
    community_lookup = 'unit__tower__community'
    tower_lookup = 'unit__tower'
    filterset_fields = {'status': ['exact'], 'role': ['exact'], 'unit': ['exact'], 'unit__tower': ['exact'],
                        'is_resident': ['exact'], 'lease_end': ['lte', 'gte', 'isnull']}
    search_fields = ['user__full_name', 'user__phone', 'unit__number']
    http_method_names = ['get', 'post', 'patch', 'delete']

    def community_from(self, data, instance=None):
        unit = data.get('unit') or getattr(instance, 'unit', None)
        return unit.community if unit else None

    def perform_create(self, serializer):
        data = serializer.validated_data
        self.assert_can_manage(self.community_from(data), self.tower_from(data))
        phone = data.pop('user_phone', None)
        full_name = data.pop('full_name', '')
        replace = data.pop('replace', False)
        if not phone:
            raise ValidationError({'user_phone': 'This field is required.'})
        user = get_or_create_user(phone, full_name)
        if Membership.objects.filter(user=user, unit=data['unit'], status=Membership.Status.APPROVED).exists():
            raise ValidationError({'user_phone': 'This person already lives in / owns this flat.'})
        m = occupancy.request_join(user, data['unit'], data['role'], data.get('note', ''))
        for f in ('lease_start', 'lease_end', 'primary'):
            if f in data:
                setattr(m, f, data[f])
        occupancy.approve(m, self.request.user, replace=replace, lease_start=data.get('lease_start'),
                          lease_end=data.get('lease_end'))
        serializer.instance = m

    def perform_update(self, serializer):
        inst = serializer.instance
        self.assert_can_manage(inst.unit.community, inst.unit.tower)
        for f in ('unit', 'role', 'user_phone', 'full_name', 'replace'):
            serializer.validated_data.pop(f, None)  # editing changes details only; use the actions for the rest
        serializer.save()

    @extend_schema(request=ApproveMembershipSerializer, responses=ManageMembershipSerializer)
    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        """Approve. Send ``replace: true`` to transfer ownership / end the current tenancy (see ``conflicts``)."""
        m = self.get_object()
        if m.status != Membership.Status.PENDING:
            raise ValidationError({'detail': f'This request is already {m.get_status_display().lower()}.'})
        s = ApproveMembershipSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        replaced = occupancy.approve(m, request.user, **s.validated_data)
        data = ManageMembershipSerializer(m).data
        data['moved_out'] = [p.user.full_name or p.user.phone for p in replaced]
        return Response(data)

    @extend_schema(request=None, responses=ManageMembershipSerializer)
    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        m = self.get_object()
        if m.status != Membership.Status.PENDING:
            raise ValidationError({'detail': 'Only pending requests can be declined.'})
        m.status = Membership.Status.REJECTED
        m.approved_by = request.user
        m.save(update_fields=['status', 'approved_by', 'updated_at'])
        notify([m.user], 'Your unit request was declined', m.unit.label, Notification.Category.COMMUNITY,
               {'membership_id': m.id})
        return Response(ManageMembershipSerializer(m).data)

    @extend_schema(request=MoveOutSerializer, responses=ManageMembershipSerializer)
    @action(detail=True, methods=['post'], url_path='move-out')
    def move_out(self, request, pk=None):
        """Mark as moved out (keeps history). With ``household`` (default), their family moves out too."""
        m = self.get_object()
        s = MoveOutSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        if m.status != Membership.Status.APPROVED:
            raise ValidationError({'detail': 'Only current residents can be moved out.'})
        people = occupancy.move_out(m, request.user, on=s.validated_data.get('date'), reason=s.validated_data.get('reason', ''),
                                    household=s.validated_data['household'], notify_user=True)
        data = ManageMembershipSerializer(m).data
        data['moved_out'] = [p.user.full_name or p.user.phone for p in people]
        return Response(data)


class ManageStaffViewSet(ManageViewSet):
    """Staff and roles. Platform admins use this to assign a community's first admin."""

    serializer_class = StaffMemberSerializer
    queryset = StaffMember.objects.select_related('user').prefetch_related('towers')
    readable_by_tower_admins = True
    filterset_fields = ['community', 'role', 'is_active']
    search_fields = ['name', 'phone', 'designation']

    def _save(self, serializer, **kwargs):
        phone = serializer.validated_data.pop('user_phone', None)
        if phone:
            user = get_or_create_user(phone, serializer.validated_data.get('name', ''))
            kwargs['user'] = user
            serializer.validated_data.setdefault('phone', user.phone)
        try:
            serializer.save(**kwargs)
        except IntegrityError:
            raise ValidationError({'user_phone': 'This user already has that role in the community.'})

    def perform_create(self, serializer):
        self.assert_can_manage(self.community_from(serializer.validated_data))
        self._save(serializer)

    def perform_update(self, serializer):
        self.assert_can_manage(self.community_from(serializer.validated_data, serializer.instance))
        self._save(serializer)


class ManageEmergencyContactViewSet(ManageViewSet):
    serializer_class = EmergencyContactSerializer
    queryset = EmergencyContact.objects.filter(group=EmergencyContact.Group.COMMUNITY)
    filterset_fields = ['community']

    def get_create_kwargs(self):
        return {'group': EmergencyContact.Group.COMMUNITY}


# ---------------------------------------------------------------------------
# Residents
# ---------------------------------------------------------------------------


class CommunityBrowseViewSet(viewsets.ReadOnlyModelViewSet):
    """Find a community to join, then pick a tower and unit."""

    serializer_class = CommunityPublicSerializer
    queryset = Community.objects.filter(is_active=True).select_related('city__country')
    search_fields = ['name', 'address', 'city__name']
    filterset_fields = ['city', 'city__country']

    @extend_schema(responses=TowerPublicSerializer(many=True))
    @action(detail=True, methods=['get'], pagination_class=None)
    def towers(self, request, pk=None):
        return Response(TowerPublicSerializer(self.get_object().towers.all(), many=True).data)

    @extend_schema(
        parameters=[OpenApiParameter('tower', str, required=True), OpenApiParameter('search', str)],
        responses=UnitPublicSerializer(many=True),
    )
    @action(detail=True, methods=['get'], pagination_class=None, filter_backends=[])
    def units(self, request, pk=None):
        tower = request.query_params.get('tower')
        if not tower:
            raise ValidationError({'tower': 'This query parameter is required.'})
        # Residents can only pick flats that are ready (not under construction / unavailable).
        units = Unit.objects.filter(tower__community=self.get_object(), tower_id=tower, status=Unit.Status.READY)
        if request.query_params.get('search'):
            units = units.filter(number__icontains=request.query_params['search'])
        return Response(UnitPublicSerializer(units[:200], many=True).data)


class MyUnitsViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin,
                     viewsets.GenericViewSet):
    """My properties. POST = request to join a unit; DELETE = cancel request / leave."""

    serializer_class = MembershipSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return Membership.objects.none()
        return (Membership.objects.filter(user=self.request.user)
                .exclude(status=Membership.Status.MOVED_OUT)
                .select_related('unit__tower__community__city__country'))

    def perform_create(self, serializer):
        d = serializer.validated_data
        unit = d['unit']
        m = occupancy.request_join(self.request.user, unit, d['role'], d.get('note', ''))
        if d['role'] == Membership.Role.TENANT:
            m.lease_start, m.lease_end = d.get('lease_start'), d.get('lease_end')
            m.save(update_fields=['lease_start', 'lease_end'])
        serializer.instance = m
        # Auto-approve only when nothing needs a human decision (no existing owner / tenant to replace, etc.).
        auto = unit.tower.approval_mode == Tower.ApprovalMode.AUTO and not occupancy.conflicts(m)
        if auto:
            occupancy.approve(m, None, note='Auto-approved by tower setting')
        who = self.request.user.full_name or self.request.user.phone
        notify_community_staff(
            unit.community, MANAGER_ROLES, 'New resident joined' if auto else 'New resident request',
            f'{who} {"joined" if auto else "asked to join"} {unit.label} as {m.get_role_display().lower()}',
            Notification.Category.COMMUNITY, {'membership_id': m.id}, tower=unit.tower,
        )
        # The people already living there should know someone asked to join their flat.
        heads = [p.user for p in occupancy.primaries_of(unit)]
        if heads and not auto:
            body = ('Approve or decline it in the app under Profile → People in my flat.' if m.role == Membership.Role.FAMILY
                    else 'The community office will review it. Contact them if you did not expect this.')
            notify(heads, f'{who} asked to join {unit.label} as {m.get_role_display().lower()}', body,
                   Notification.Category.COMMUNITY,
                   {'membership_id': m.id, 'action': 'review_family' if m.role == Membership.Role.FAMILY else 'join_request'})

    def perform_destroy(self, instance):
        """Cancel a pending request, dismiss a declined one, or move out (history is kept; an owner / tenant takes
        their family along)."""
        if instance.status == Membership.Status.REJECTED:
            instance.delete()
            return
        occupancy.move_out(instance, self.request.user, reason='Left via the app')


class HouseholdViewSet(viewsets.ReadOnlyModelViewSet):
    """My household (owners / tenants): see who is in my flats, approve family requests, remove family members."""

    serializer_class = HouseholdMemberSerializer
    pagination_class = None

    def _my_units(self):
        return Membership.objects.filter(user=self.request.user, status=Membership.Status.APPROVED,
                                         role__in=occupancy.PRIMARY_ROLES).values('unit_id')

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return Membership.objects.none()
        return (Membership.objects.filter(unit_id__in=self._my_units(),
                                          status__in=[Membership.Status.PENDING, Membership.Status.APPROVED])
                .exclude(user=self.request.user).select_related('user', 'unit__tower'))

    def _family(self, pk, status):
        m = self.get_object()
        if m.role != Membership.Role.FAMILY or m.status != status:
            raise ValidationError({'detail': 'Owner and tenant requests are reviewed by the community office.'})
        return m

    @extend_schema(request=None, responses=HouseholdMemberSerializer)
    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        m = self._family(pk, Membership.Status.PENDING)
        mine = Membership.objects.filter(user=request.user, unit=m.unit, status=Membership.Status.APPROVED,
                                         role__in=occupancy.PRIMARY_ROLES).first()
        m.primary = mine
        occupancy.approve(m, request.user)
        return Response(HouseholdMemberSerializer(m).data)

    @extend_schema(request=None, responses=HouseholdMemberSerializer)
    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        m = self._family(pk, Membership.Status.PENDING)
        m.status = Membership.Status.REJECTED
        m.approved_by = request.user
        m.save(update_fields=['status', 'approved_by', 'updated_at'])
        notify([m.user], 'Your request to join was declined', m.unit.label, Notification.Category.COMMUNITY)
        return Response(HouseholdMemberSerializer(m).data)

    @extend_schema(request=None, responses=HouseholdMemberSerializer)
    @action(detail=True, methods=['post'], url_path='remove')
    def remove(self, request, pk=None):
        m = self._family(pk, Membership.Status.APPROVED)
        occupancy.move_out(m, request.user, reason=f'Removed by {request.user.full_name or request.user.phone}',
                           notify_user=True)
        return Response(HouseholdMemberSerializer(m).data)


class ResidentDirectoryView(UnitScopedMixin, GenericAPIView):
    serializer_class = DirectoryResidentSerializer
    queryset = Membership.objects.none()

    @extend_schema(parameters=[OpenApiParameter('search', str)], responses=DirectoryResidentSerializer(many=True))
    def get(self, request):
        q = request.query_params.get('search', '').strip()
        memberships = (Membership.objects.filter(unit__tower__community=self.community,
                                                 status=Membership.Status.APPROVED)
                       .select_related('user', 'unit__tower').order_by('user__full_name'))
        if q:
            memberships = memberships.filter(user__full_name__icontains=q) | memberships.filter(unit__number__icontains=q)
        prefs = {s.user_id: s.privacy_prefs for s in UserSettings.objects.filter(user__in=[m.user for m in memberships])}
        rows, seen = [], set()
        for m in memberships:
            p = prefs.get(m.user_id, {})
            if not p.get('show_in_directory', True) or (m.user_id, m.unit_id) in seen:
                continue
            seen.add((m.user_id, m.unit_id))
            rows.append({
                'user_id': m.user_id,
                'name': m.user.full_name or 'Resident',
                'unit': m.unit.label if p.get('show_unit', True) else None,
                'phone': m.user.phone if p.get('show_phone', False) else None,
                'role': m.role,
                'can_message': p.get('allow_messages', True) and m.user_id != request.user.pk,
            })
        page = self.paginate_queryset(rows)
        return self.get_paginated_response(DirectoryResidentSerializer(page, many=True).data)


class StaffDirectoryView(UnitScopedMixin, GenericAPIView):
    serializer_class = DirectoryStaffSerializer
    queryset = StaffMember.objects.none()

    @extend_schema(responses=DirectoryStaffSerializer(many=True))
    def get(self, request):
        staff = StaffMember.objects.filter(community=self.community, is_active=True, show_in_directory=True)
        page = self.paginate_queryset(staff)
        return self.get_paginated_response(DirectoryStaffSerializer(page, many=True).data)


class EmergencyContactsViewSet(UnitScopedMixin, viewsets.GenericViewSet):
    """Country emergency numbers + community contacts + your personal contacts."""

    serializer_class = PersonalContactSerializer
    pagination_class = None

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return EmergencyContact.objects.none()
        return EmergencyContact.objects.filter(user=self.request.user, group=EmergencyContact.Group.PERSONAL)

    @extend_schema(responses=ContactItemSerializer(many=True))
    def list(self, request):
        country = self.community.country
        items = [
            {'id': None, 'name': key.replace('_', ' ').title(), 'phone': number, 'group': 'public', 'icon': key}
            for key, number in (country.emergency_numbers or {}).items()
        ]
        for c in EmergencyContact.objects.filter(community=self.community, group=EmergencyContact.Group.COMMUNITY):
            items.append({'id': str(c.id), 'name': c.name, 'phone': c.phone, 'group': 'community', 'icon': c.icon})
        for c in self.get_queryset():
            items.append({'id': str(c.id), 'name': c.name, 'phone': c.phone, 'group': 'personal', 'icon': c.icon})
        return Response(ContactItemSerializer(items, many=True).data)

    @extend_schema(request=PersonalContactSerializer, responses=PersonalContactSerializer)
    def create(self, request):
        s = PersonalContactSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        s.save(user=request.user, group=EmergencyContact.Group.PERSONAL)
        return Response(s.data, status=201)

    def destroy(self, request, pk=None):
        self.get_object().delete()
        return Response(status=204)
