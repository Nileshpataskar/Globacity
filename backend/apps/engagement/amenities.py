"""Amenity booking rules: slots, availability, booking, approval, cancellation and fees."""

from datetime import date as Date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.finance.models import Invoice
from apps.finance.services import build_invoice

from .models import Amenity, AmenityBooking

B = AmenityBooking.Status


def local_now(community):
    return timezone.localtime(timezone=ZoneInfo(community.effective_timezone))


def slot_starts(amenity):
    """Start times of every slot in a day, from opening to the last slot that ends by closing time."""
    step = timedelta(minutes=amenity.slot_minutes)
    day = Date(2000, 1, 1)
    t = datetime.combine(day, amenity.open_time)
    close = datetime.combine(day, amenity.close_time)
    out = []
    while t + step <= close:
        out.append(t.time())
        t += step
    return out


def _end(amenity, start):
    return (datetime.combine(Date(2000, 1, 1), start) + timedelta(minutes=amenity.slot_minutes)).time()


def availability(amenity, day):
    """Every slot of ``day``: start, end, how many places are left, and whether it can still be booked."""
    now = local_now(amenity.community)
    taken = list(amenity.bookings.filter(date=day, status__in=AmenityBooking.ACTIVE).values_list('start_time', 'end_time'))
    out = []
    for start in slot_starts(amenity):
        end = _end(amenity, start)
        used = sum(1 for s, e in taken if s < end and e > start)
        left = max(0, amenity.bookings_per_slot - used)
        past = day < now.date() or (day == now.date() and start <= now.time())
        out.append({'start': start, 'end': end, 'remaining': left, 'available': left > 0 and not past})
    return out


def _check(amenity, day, start, end):
    now = local_now(amenity.community)
    if not amenity.is_active:
        raise ValidationError({'amenity': f'{amenity.name} is not open for booking.'})
    if day < now.date() or (day == now.date() and start <= now.time()):
        raise ValidationError({'start_time': 'This time has already passed.'})
    if day > now.date() + timedelta(days=amenity.advance_days):
        raise ValidationError({'date': f'{amenity.name} can be booked up to {amenity.advance_days} days ahead.'})
    starts = slot_starts(amenity)
    if start not in starts:
        raise ValidationError({'start_time': f'Choose a start time from the {amenity.name} slots.'})
    covered = [s for s in starts if s >= start and s < end]
    if not covered or _end(amenity, covered[-1]) != end or end <= start:
        raise ValidationError({'end_time': 'The end time must match the slots.'})
    if len(covered) > amenity.max_slots:
        raise ValidationError({'end_time': f'You can book at most {amenity.max_slots} slot(s) at a time.'})
    for slot in availability(amenity, day):
        if slot['start'] in covered and slot['remaining'] < 1:
            raise ValidationError({'start_time': f'{slot["start"]:%H:%M} is already fully booked.'})
    return len(covered)


def _bill(booking, by):
    """Bills a confirmed paid booking to the flat (once)."""
    if booking.fee <= 0 or booking.invoice_id:
        return
    a = booking.amenity
    inv = build_invoice(community=a.community, unit=booking.unit, amount=booking.fee, due_date=booking.date,
                        title=f'{a.name} booking', taxable=False, issued_by=by,
                        period_label=f'{booking.date:%d %b %Y} {booking.start_time:%H:%M}-{booking.end_time:%H:%M}')
    inv.save()
    booking.invoice = inv
    booking.save(update_fields=['invoice', 'updated_at'])


@transaction.atomic
def book(amenity, unit, user, day, start, end, guests=1, note=''):
    amenity = Amenity.objects.select_for_update().select_related('community').get(pk=amenity.pk)  # one booking at a time
    slots = _check(amenity, day, start, end)
    b = AmenityBooking.objects.create(
        amenity=amenity, unit=unit, user=user, date=day, start_time=start, end_time=end, guests=guests, note=note,
        fee=amenity.fee * slots, status=B.PENDING if amenity.requires_approval else B.CONFIRMED)
    if b.status == B.CONFIRMED:
        _bill(b, user)
    return b


@transaction.atomic
def approve(booking, by, note=''):
    if booking.status != B.PENDING:
        raise ValidationError({'detail': f'This booking is already {booking.get_status_display().lower()}.'})
    amenity = Amenity.objects.select_for_update().get(pk=booking.amenity_id)
    others = AmenityBooking.objects.filter(amenity=amenity, date=booking.date, status=B.CONFIRMED,
                                           start_time__lt=booking.end_time, end_time__gt=booking.start_time).count()
    if others >= amenity.bookings_per_slot:
        raise ValidationError({'detail': 'This time is already fully booked by confirmed bookings.'})
    booking.status, booking.reviewed_by, booking.review_note = B.CONFIRMED, by, note[:255]
    booking.save(update_fields=['status', 'reviewed_by', 'review_note', 'updated_at'])
    _bill(booking, by)
    return booking


@transaction.atomic
def close(booking, status, by=None, note=''):
    """Decline (management) or cancel (resident or management). An unpaid fee invoice is cancelled too."""
    if booking.status not in AmenityBooking.ACTIVE:
        raise ValidationError({'detail': f'This booking is already {booking.get_status_display().lower()}.'})
    booking.status, booking.review_note = status, note[:255]
    if by is not None:
        booking.reviewed_by = by
    booking.save(update_fields=['status', 'review_note', 'reviewed_by', 'updated_at'])
    inv = booking.invoice
    if inv and inv.paid_amount == 0 and inv.status == Invoice.Status.UNPAID:
        inv.status = Invoice.Status.CANCELLED
        inv.save(update_fields=['status', 'updated_at'])
    return booking
