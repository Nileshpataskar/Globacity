"""Amenity booking API: residents see amenities, free slots and their bookings; management sets up amenities and
approves bookings. Rules live in ``amenities.py``."""

from datetime import date as Date

from django.utils.dateparse import parse_date
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.core.permissions import MANAGER_ROLES
from apps.core.scoping import ManageReadOnlyViewSet, ManageViewSet, UnitScopedCreateListViewSet, UnitScopedReadOnlyViewSet
from apps.notifications.models import Notification
from apps.notifications.service import notify, notify_community_staff

from . import amenities as svc
from .models import Amenity, AmenityBooking

CAT = Notification.Category
B = AmenityBooking.Status


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------


class AmenitySerializer(serializers.ModelSerializer):
    currency = serializers.CharField(source='community.currency.code', read_only=True)
    kind_label = serializers.CharField(source='get_kind_display', read_only=True)

    class Meta:
        model = Amenity
        fields = ['id', 'name', 'kind', 'kind_label', 'description', 'rules', 'open_time', 'close_time', 'slot_minutes',
                  'max_slots', 'bookings_per_slot', 'advance_days', 'fee', 'currency', 'requires_approval']


class ManageAmenitySerializer(AmenitySerializer):
    class Meta(AmenitySerializer.Meta):
        fields = AmenitySerializer.Meta.fields + ['community', 'is_active', 'created_at']

    def validate(self, attrs):
        get = lambda k: attrs.get(k, getattr(self.instance, k, None))  # noqa: E731
        open_, close, minutes = get('open_time'), get('close_time'), get('slot_minutes')
        if open_ and close and close <= open_:
            raise serializers.ValidationError({'close_time': 'Closing time must be after opening time.'})
        if minutes is not None and not 15 <= minutes <= 720:
            raise serializers.ValidationError({'slot_minutes': 'Use 15 minutes to 12 hours.'})
        for k in ('max_slots', 'bookings_per_slot'):
            if get(k) is not None and get(k) < 1:
                raise serializers.ValidationError({k: 'Must be at least 1.'})
        return attrs


class AmenityBookingSerializer(serializers.ModelSerializer):
    amenity_name = serializers.CharField(source='amenity.name', read_only=True)
    amenity_kind = serializers.CharField(source='amenity.kind', read_only=True)
    currency = serializers.CharField(source='amenity.community.currency.code', read_only=True)
    unit_label = serializers.CharField(source='unit.label', read_only=True)
    booked_by = serializers.SerializerMethodField()
    status_label = serializers.CharField(source='get_status_display', read_only=True)
    invoice_number = serializers.CharField(source='invoice.number', read_only=True, default=None)

    class Meta:
        model = AmenityBooking
        fields = ['id', 'amenity', 'amenity_name', 'amenity_kind', 'date', 'start_time', 'end_time', 'guests', 'note',
                  'status', 'status_label', 'fee', 'currency', 'invoice_number', 'unit', 'unit_label', 'booked_by',
                  'review_note', 'created_at']
        read_only_fields = ['status', 'fee', 'unit', 'review_note']

    def get_booked_by(self, obj) -> str:
        return (obj.user.full_name or obj.user.phone) if obj.user else ''


class SlotSerializer(serializers.Serializer):
    start = serializers.TimeField()
    end = serializers.TimeField()
    remaining = serializers.IntegerField()
    available = serializers.BooleanField()


NOTE = inline_serializer('BookingNote', {'note': serializers.CharField(required=False, allow_blank=True)})


def _note(request):
    return str(request.data.get('note') or '')


# ---------------------------------------------------------------------------
# Residents
# ---------------------------------------------------------------------------


class AmenityViewSet(UnitScopedReadOnlyViewSet):
    """Amenities of the caller's community, and their free slots per day."""

    serializer_class = AmenitySerializer
    queryset = Amenity.objects.filter(is_active=True).select_related('community__city__country__currency')
    scope = 'community'
    pagination_class = None

    @extend_schema(parameters=[OpenApiParameter('date', str, required=True, description='YYYY-MM-DD')],
                   responses=SlotSerializer(many=True))
    @action(detail=True, methods=['get'])
    def slots(self, request, pk=None):
        day = parse_date(request.query_params.get('date') or '')
        if not isinstance(day, Date):
            raise ValidationError({'date': 'Send a date as YYYY-MM-DD.'})
        return Response(SlotSerializer(svc.availability(self.get_object(), day), many=True).data)


class AmenityBookingViewSet(UnitScopedCreateListViewSet):
    """The caller's flat's bookings. Book with amenity, date, start_time and end_time (matching the slots)."""

    serializer_class = AmenityBookingSerializer
    queryset = AmenityBooking.objects.select_related('amenity__community__city__country__currency', 'unit__tower',
                                                     'user', 'invoice').order_by('-date', '-start_time')
    filterset_fields = ['status', 'amenity']

    def perform_create(self, serializer):
        d = serializer.validated_data
        amenity = d['amenity']
        if amenity.community_id != self.community.pk:
            raise ValidationError({'amenity': 'Not an amenity of your community.'})
        b = svc.book(amenity, self.unit, self.request.user, d['date'], d['start_time'], d['end_time'],
                     d.get('guests') or 1, d.get('note', ''))
        serializer.instance = b
        if b.status == B.PENDING:
            notify_community_staff(self.community, MANAGER_ROLES, f'{amenity.name} booking to approve',
                                   f'{self.unit.label} · {b.date:%d %b} {b.start_time:%H:%M}-{b.end_time:%H:%M}',
                                   CAT.COMMUNITY, {'amenity_booking_id': b.id})

    @extend_schema(request=None, responses=AmenityBookingSerializer)
    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        b = self.get_object()
        now = svc.local_now(b.amenity.community)
        if (b.date, b.start_time) <= (now.date(), now.time()):
            raise ValidationError({'detail': 'This booking has already started.'})
        return Response(AmenityBookingSerializer(svc.close(b, B.CANCELLED)).data)


# ---------------------------------------------------------------------------
# Management
# ---------------------------------------------------------------------------


class ManageAmenityViewSet(ManageViewSet):
    serializer_class = ManageAmenitySerializer
    queryset = Amenity.objects.select_related('community__city__country__currency')
    filterset_fields = ['community', 'kind', 'is_active']
    search_fields = ['name']


class ManageAmenityBookingViewSet(ManageReadOnlyViewSet):
    serializer_class = AmenityBookingSerializer
    queryset = AmenityBooking.objects.select_related('amenity__community__city__country__currency', 'unit__tower',
                                                     'user', 'invoice').order_by('-date', '-start_time')
    community_lookup = 'amenity__community'
    tower_lookup = 'unit__tower'
    filterset_fields = {'status': ['exact'], 'amenity': ['exact'], 'date': ['exact', 'gte', 'lte']}
    search_fields = ['unit__number', 'user__full_name', 'amenity__name']

    def _done(self, b, title):
        if b.user:
            notify([b.user], title, f'{b.amenity.name} · {b.date:%d %b} {b.start_time:%H:%M}-{b.end_time:%H:%M}',
                   CAT.COMMUNITY, {'amenity_booking_id': b.id})
        return Response(AmenityBookingSerializer(b).data)

    @extend_schema(request=NOTE, responses=AmenityBookingSerializer)
    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        return self._done(svc.approve(self.get_object(), request.user, _note(request)), 'Booking confirmed')

    @extend_schema(request=NOTE, responses=AmenityBookingSerializer)
    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        return self._done(svc.close(self.get_object(), B.REJECTED, request.user, _note(request)), 'Booking declined')

    @extend_schema(request=NOTE, responses=AmenityBookingSerializer)
    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        return self._done(svc.close(self.get_object(), B.CANCELLED, request.user, _note(request)),
                          'Booking cancelled by management')
