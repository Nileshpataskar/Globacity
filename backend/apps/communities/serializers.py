from django.utils.text import slugify
from rest_framework import serializers

from apps.accounts.serializers import UserMiniSerializer

from .models import Community, EmergencyContact, Gate, Membership, StaffMember, Tower, Unit


def unique_slug(name, model=Community):
    base = slugify(name)[:150] or 'community'
    slug, i = base, 2
    while model.objects.filter(slug=slug).exists():
        slug, i = f'{base}-{i}', i + 1
    return slug


class CommunitySerializer(serializers.ModelSerializer):
    country = serializers.CharField(source='city.country.iso2', read_only=True)
    currency = serializers.CharField(source='city.country.currency_id', read_only=True)
    slug = serializers.SlugField(required=False)
    # Pick any country + city instead of a saved city: the rows are created on first use.
    country_code = serializers.CharField(write_only=True, required=False, max_length=2,
                                         help_text='ISO-2 country code, e.g. AE (use with city_name)')
    city_name = serializers.CharField(required=False, max_length=100,
                                      help_text='Any city of country_code, e.g. Dubai')

    class Meta:
        model = Community
        extra_kwargs = {'city': {'required': False}}
        fields = [
            'id', 'city', 'city_name', 'country_code', 'country', 'currency', 'name', 'slug', 'address', 'latitude', 'longitude',
            'contact_phone', 'contact_email', 'timezone', 'legal_name', 'tax_registration_number', 'logo',
            'primary_color', 'secondary_color', 'settings', 'is_active', 'created_at',
        ]

    def validate(self, attrs):
        from apps.locations import geo

        code, typed = attrs.pop('country_code', None), attrs.pop('city_name', '').strip()
        if code or typed:
            if not (code and typed):
                raise serializers.ValidationError({'city_name': 'Choose a country and a city.'})
            attrs['city'] = geo.ensure_city(geo.ensure_country(code), typed)
        if self.instance is None and not attrs.get('city'):
            raise serializers.ValidationError({'city_name': 'Choose a country and a city.'})
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['city_name'] = instance.city.name
        return data

    def create(self, validated_data):
        validated_data.setdefault('slug', unique_slug(validated_data['name']))
        return super().create(validated_data)


class ManagedCommunitySerializer(CommunitySerializer):
    """Community admins can edit branding and settings, not the city or slug."""

    country_code = None
    city_name = serializers.CharField(read_only=True)

    class Meta(CommunitySerializer.Meta):
        fields = [f for f in CommunitySerializer.Meta.fields if f != 'country_code']
        read_only_fields = ['city', 'slug', 'is_active']


class CommunityPublicSerializer(serializers.ModelSerializer):
    city = serializers.CharField(source='city.name')
    country = serializers.CharField(source='city.country.name')

    class Meta:
        model = Community
        fields = ['id', 'name', 'address', 'city', 'country', 'logo']


class TowerSerializer(serializers.ModelSerializer):
    units_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Tower
        fields = ['id', 'community', 'name', 'code', 'floors', 'units_count', 'approval_mode', 'maintenance_amount',
                  'lifts', 'parking_slots', 'contact_name', 'contact_phone', 'layout', 'created_at']

    CORE_KINDS = {'lift', 'stairs', 'duct', 'void'}

    def validate_layout(self, value):
        """Floor plan from the designer. Kept small and well-formed: up to 200 floors x 40 positions."""
        if value in (None, {}):
            return {}
        floors = value.get('floors') if isinstance(value, dict) else None
        if not isinstance(floors, list) or len(floors) > 200:
            raise serializers.ValidationError('Expected {"floors": [...]} with at most 200 floors.')
        clean = []
        for f in floors:
            if not isinstance(f, dict) or not isinstance(f.get('floor'), int) or not isinstance(f.get('cells'), list):
                raise serializers.ValidationError('Each floor needs "floor" (number) and "cells" (list).')
            cells = []
            for c in f['cells'][:40]:
                if isinstance(c, dict) and c.get('k') in self.CORE_KINDS:
                    cells.append({'k': c['k']})
                elif isinstance(c, dict) and isinstance(c.get('n'), str) and 0 < len(c['n']) <= 20:
                    cells.append({'n': c['n']})
            clean.append({'floor': f['floor'], 'cells': cells})
        return {'floors': sorted(clean, key=lambda x: -x['floor'])}



class TowerPublicSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tower
        fields = ['id', 'name', 'floors']


class BulkUnitSerializer(serializers.Serializer):
    number = serializers.CharField(max_length=20)
    floor = serializers.IntegerField(required=False, allow_null=True)
    unit_type = serializers.ChoiceField(choices=Unit.Type.choices, required=False)
    bedrooms = serializers.IntegerField(required=False, allow_null=True, min_value=0, max_value=20)
    area_sqft = serializers.IntegerField(required=False, allow_null=True, min_value=1, max_value=1_000_000)
    status = serializers.ChoiceField(choices=Unit.Status.choices, required=False)


class BulkUnitsSerializer(serializers.Serializer):
    units = BulkUnitSerializer(many=True, allow_empty=False, max_length=2000)


class GenerateUnitsSerializer(serializers.Serializer):
    floor_from = serializers.IntegerField(min_value=0)
    floor_to = serializers.IntegerField(min_value=0)
    units_per_floor = serializers.IntegerField(min_value=1, max_value=100)
    unit_type = serializers.ChoiceField(choices=Unit.Type.choices, default=Unit.Type.APARTMENT)
    number_format = serializers.CharField(
        default='{floor}{index:02d}', help_text='Python format with {floor} and {index}, e.g. "{floor}{index:02d}" -> 1204'
    )

    def validate(self, attrs):
        if attrs['floor_to'] < attrs['floor_from']:
            raise serializers.ValidationError({'floor_to': 'Must be >= floor_from.'})
        try:
            attrs['number_format'].format(floor=1, index=1)
        except (KeyError, ValueError, IndexError):
            raise serializers.ValidationError({'number_format': 'Invalid format.'})
        return attrs


class GenerateUnitsResponseSerializer(serializers.Serializer):
    created = serializers.IntegerField()
    skipped = serializers.IntegerField()


class UnitSerializer(serializers.ModelSerializer):
    tower_name = serializers.CharField(source='tower.name', read_only=True)
    community = serializers.UUIDField(source='tower.community_id', read_only=True)

    class Meta:
        model = Unit
        fields = ['id', 'tower', 'tower_name', 'community', 'number', 'floor', 'unit_type', 'bedrooms', 'area_sqft',
                  'status', 'label', 'created_at']


class UnitPublicSerializer(serializers.ModelSerializer):
    class Meta:
        model = Unit
        fields = ['id', 'number', 'floor', 'unit_type', 'tower']


class GateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Gate
        fields = ['id', 'community', 'name', 'is_active', 'iot_enabled', 'iot_device_id', 'created_at']


class UnitSummarySerializer(serializers.ModelSerializer):
    tower = serializers.CharField(source='tower.name')
    community = serializers.SerializerMethodField()

    class Meta:
        model = Unit
        fields = ['id', 'number', 'tower', 'label', 'community']

    def get_community(self, obj) -> dict:
        c = obj.tower.community
        country = c.city.country
        return {
            'id': str(c.id), 'name': c.name, 'city': c.city.name, 'country': country.name,
            'currency': country.currency_id,
        }


class MembershipSerializer(serializers.ModelSerializer):
    """The caller's own unit memberships ("My properties")."""

    unit_detail = UnitSummarySerializer(source='unit', read_only=True)
    lease_start = serializers.DateField(required=False, allow_null=True, help_text='Tenants: tenancy contract start')
    lease_end = serializers.DateField(required=False, allow_null=True, help_text='Tenants: tenancy contract end')

    class Meta:
        model = Membership
        fields = ['id', 'unit', 'unit_detail', 'role', 'status', 'note', 'is_resident', 'lease_start', 'lease_end',
                  'moved_in_at', 'approved_at', 'created_at']
        read_only_fields = ['status', 'approved_at', 'is_resident', 'moved_in_at']

    def validate_unit(self, unit):
        user = self.context['request'].user
        if Membership.objects.filter(user=user, unit=unit, status__in=['pending', 'approved']).exists():
            raise serializers.ValidationError('You already have a request or membership for this unit.')
        if unit.status != Unit.Status.READY:
            raise serializers.ValidationError(f'{unit.label} is {unit.get_status_display().lower()} and cannot be joined yet.')
        return unit

    def validate(self, attrs):
        if attrs.get('lease_start') and attrs.get('lease_end') and attrs['lease_end'] <= attrs['lease_start']:
            raise serializers.ValidationError({'lease_end': 'Must be after the start date.'})
        return attrs


class HouseholdMemberSerializer(serializers.ModelSerializer):
    """People of my flat (for owners / tenants): approve family requests, remove family members."""

    user = UserMiniSerializer(read_only=True)
    unit_label = serializers.CharField(source='unit.label', read_only=True)

    class Meta:
        model = Membership
        fields = ['id', 'user', 'unit', 'unit_label', 'role', 'status', 'note', 'is_resident', 'moved_in_at',
                  'created_at']
        read_only_fields = fields


class ManageMembershipSerializer(serializers.ModelSerializer):
    user = UserMiniSerializer(read_only=True)
    unit_label = serializers.CharField(source='unit.label', read_only=True)
    user_phone = serializers.CharField(write_only=True, required=False, help_text='Add a resident directly by phone')
    full_name = serializers.CharField(write_only=True, required=False, allow_blank=True)
    replace = serializers.BooleanField(write_only=True, required=False, default=False,
                                       help_text='Adding directly: transfer ownership / end the current tenancy')
    primary_name = serializers.SerializerMethodField()
    conflicts = serializers.SerializerMethodField()
    household = serializers.SerializerMethodField()
    dues_outstanding = serializers.SerializerMethodField()

    class Meta:
        model = Membership
        fields = ['id', 'user', 'unit', 'unit_label', 'role', 'status', 'note', 'is_resident', 'primary', 'primary_name',
                  'lease_start', 'lease_end', 'moved_in_at', 'moved_out_at', 'move_out_reason', 'approved_at',
                  'created_at', 'user_phone', 'full_name', 'replace', 'conflicts', 'household', 'dues_outstanding']
        read_only_fields = ['status', 'approved_at', 'moved_in_at', 'moved_out_at', 'move_out_reason']

    def get_primary_name(self, obj):
        return (obj.primary.user.full_name or obj.primary.user.phone) if obj.primary_id else None

    def get_conflicts(self, obj) -> list:
        from .occupancy import conflicts

        return conflicts(obj)

    def get_household(self, obj) -> list:
        """Who currently lives in / owns the flat (other than this person)."""
        from .occupancy import current

        return [{'id': str(m.id), 'name': m.user.full_name or m.user.phone, 'role': m.role, 'is_resident': m.is_resident,
                 'lease_end': m.lease_end} for m in current(obj.unit).exclude(pk=obj.pk)]

    def get_dues_outstanding(self, obj):
        from .occupancy import outstanding_dues

        amount, currency = outstanding_dues(obj.unit)
        return {'amount': str(amount), 'currency': currency} if amount else None

    def validate(self, attrs):
        start = attrs.get('lease_start', getattr(self.instance, 'lease_start', None))
        end = attrs.get('lease_end', getattr(self.instance, 'lease_end', None))
        if start and end and end <= start:
            raise serializers.ValidationError({'lease_end': 'Must be after the start date.'})
        primary = attrs.get('primary')
        unit = attrs.get('unit', getattr(self.instance, 'unit', None))
        if primary and (primary.unit_id != getattr(unit, 'pk', None) or not primary.is_primary):
            raise serializers.ValidationError({'primary': 'Pick an owner or tenant of the same flat.'})
        return attrs


class ApproveMembershipSerializer(serializers.Serializer):
    replace = serializers.BooleanField(default=False, help_text='Owner: transfer ownership. Tenant: end current tenancy.')
    lease_start = serializers.DateField(required=False, allow_null=True)
    lease_end = serializers.DateField(required=False, allow_null=True)
    moved_in_at = serializers.DateField(required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, max_length=255)

    def validate(self, attrs):
        if attrs.get('lease_start') and attrs.get('lease_end') and attrs['lease_end'] <= attrs['lease_start']:
            raise serializers.ValidationError({'lease_end': 'Must be after the start date.'})
        return attrs


class MoveOutSerializer(serializers.Serializer):
    date = serializers.DateField(required=False, allow_null=True, help_text='Default: today')
    reason = serializers.CharField(required=False, allow_blank=True, max_length=255)
    household = serializers.BooleanField(default=True, help_text='Also move out their family members')


class StaffMemberSerializer(serializers.ModelSerializer):
    user_phone = serializers.CharField(
        write_only=True, required=False, help_text='Give this person an app login (admins, managers, guards)'
    )

    class Meta:
        model = StaffMember
        fields = ['id', 'community', 'user', 'user_phone', 'name', 'phone', 'role', 'designation', 'shift',
                  'show_in_directory', 'is_active', 'towers', 'tower_names', 'created_at']
        read_only_fields = ['user']

    tower_names = serializers.SerializerMethodField()

    def get_tower_names(self, obj):
        return [t.name for t in obj.towers.all()]

    def validate(self, attrs):
        community = attrs.get('community') or getattr(self.instance, 'community', None)
        if any(t.community_id != getattr(community, 'pk', None) for t in attrs.get('towers', [])):
            raise serializers.ValidationError({'towers': 'Towers must belong to the same community.'})
        return attrs


class EmergencyContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmergencyContact
        fields = ['id', 'community', 'name', 'phone', 'group', 'icon', 'order']
        read_only_fields = ['group']


class PersonalContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmergencyContact
        fields = ['id', 'name', 'phone', 'icon']


class ContactItemSerializer(serializers.Serializer):
    id = serializers.CharField(allow_null=True)
    name = serializers.CharField()
    phone = serializers.CharField()
    group = serializers.ChoiceField(choices=['public', 'community', 'personal'])
    icon = serializers.CharField(allow_blank=True)


class DirectoryResidentSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()
    name = serializers.CharField()
    unit = serializers.CharField(allow_null=True)
    phone = serializers.CharField(allow_null=True)
    role = serializers.CharField()
    can_message = serializers.BooleanField()


class DirectoryStaffSerializer(serializers.ModelSerializer):
    role_label = serializers.CharField(source='get_role_display')

    class Meta:
        model = StaffMember
        fields = ['id', 'user', 'name', 'phone', 'role', 'role_label', 'designation', 'shift']
