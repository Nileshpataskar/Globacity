"""Amenity booking: slots, double-booking, approval, fees billed to the flat, cancelling."""

from datetime import timedelta

from apps.core.tests import Base
from apps.engagement import amenities as svc
from apps.engagement.models import Amenity, AmenityBooking
from apps.finance.models import Invoice

MANAGER = '+971500000002'


class AmenityTests(Base):
    def setUp(self):
        super().setUp()
        self.day = str(svc.local_now(self.palm).date() + timedelta(days=2))

    def as_manager(self):
        self.client.credentials()
        self.login_password(MANAGER, 'Manager@12345')

    def make(self, **extra):
        self.as_manager()
        data = {'community': str(self.palm.pk), 'name': 'Clubhouse', 'kind': 'clubhouse', 'open_time': '09:00',
                'close_time': '13:00', 'slot_minutes': 60, 'max_slots': 2, **extra}
        return self.post('/manage/amenities/', data, expect=201)

    def test_book_a_free_slot_and_no_double_booking(self):
        a = self.make()
        self.client.credentials()
        self.as_resident(self.dubai_unit)
        self.assertEqual([x['name'] for x in self.get('/amenities/')], ['Clubhouse'])
        slots = self.get(f'/amenities/{a["id"]}/slots/', date=self.day)
        self.assertEqual([s['start'] for s in slots], ['09:00:00', '10:00:00', '11:00:00', '12:00:00'])
        b = self.post('/amenity-bookings/', {'amenity': a['id'], 'date': self.day, 'start_time': '10:00',
                                             'end_time': '12:00', 'guests': 20}, expect=201)
        self.assertEqual(b['status'], 'confirmed')
        slots = {s['start']: s['available'] for s in self.get(f'/amenities/{a["id"]}/slots/', date=self.day)}
        self.assertEqual(slots, {'09:00:00': True, '10:00:00': False, '11:00:00': False, '12:00:00': True})
        # Overlapping, too long, and off-grid bookings are refused.
        self.post('/amenity-bookings/', {'amenity': a['id'], 'date': self.day, 'start_time': '11:00', 'end_time': '12:00'},
                  expect=400)
        self.post('/amenity-bookings/', {'amenity': a['id'], 'date': self.day, 'start_time': '09:00', 'end_time': '12:00'},
                  expect=400)
        self.post('/amenity-bookings/', {'amenity': a['id'], 'date': self.day, 'start_time': '09:30', 'end_time': '10:30'},
                  expect=400)
        # Cancelling frees the slot.
        self.post(f'/amenity-bookings/{b["id"]}/cancel/')
        slots = {s['start']: s['available'] for s in self.get(f'/amenities/{a["id"]}/slots/', date=self.day)}
        self.assertTrue(slots['10:00:00'])

    def test_approval_and_fee_billed_to_the_flat(self):
        a = self.make(requires_approval=True, fee='50')
        self.client.credentials()
        self.as_resident(self.dubai_unit)
        b = self.post('/amenity-bookings/', {'amenity': a['id'], 'date': self.day, 'start_time': '09:00',
                                             'end_time': '11:00'}, expect=201)
        self.assertEqual((b['status'], b['fee'], b['invoice_number']), ('pending', '100.000', None))
        self.as_manager()
        b = self.post(f'/manage/amenity-bookings/{b["id"]}/approve/', {'note': 'Enjoy'})
        self.assertEqual(b['status'], 'confirmed')
        inv = Invoice.objects.get(number=b['invoice_number'])
        self.assertEqual((inv.unit_id, str(inv.total)), (self.dubai_unit.pk, '100.000'))
        # Management cancels: the unpaid invoice is cancelled too.
        self.post(f'/manage/amenity-bookings/{b["id"]}/cancel/')
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.CANCELLED)

    def test_shared_amenity_allows_several_flats_per_slot(self):
        a = self.make(name='Gym', kind='gym', bookings_per_slot=2, max_slots=1)
        amenity = Amenity.objects.get(pk=a['id'])
        other = self.dubai_unit.tower.units.exclude(pk=self.dubai_unit.pk).first()
        day = svc.local_now(self.palm).date() + timedelta(days=2)
        t = lambda h: svc.slot_starts(amenity)[h]  # noqa: E731
        svc.book(amenity, self.dubai_unit, None, day, t(0), t(1))
        svc.book(amenity, other, None, day, t(0), t(1))
        self.assertEqual(AmenityBooking.objects.filter(amenity=amenity).count(), 2)
        with self.assertRaises(Exception):
            svc.book(amenity, other, None, day, t(0), t(1))
