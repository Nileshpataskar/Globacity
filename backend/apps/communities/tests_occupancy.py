"""Flat occupancy: owners, tenants, family, sales, tenancies, moving in and out."""

from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import User
from apps.communities import occupancy
from apps.communities.models import Membership
from apps.core.tests import API, Base
from apps.engagement.models import MoveRequest
from apps.finance.services import build_invoice
from apps.notifications.models import Notification
from apps.notifications.service import notify_unit

MANAGER = '+971500000002'


class OccupancyTests(Base):
    def setUp(self):
        super().setUp()
        self.unit = self.dubai_unit.tower.units.filter(memberships__isnull=True).first()
        self.manager = User.objects.get(phone=MANAGER)

    def person(self, phone, name):
        return User.objects.create_user(phone, full_name=name)

    def join(self, user, role, **extra):
        self.client.credentials()
        self.login_otp(user.phone)
        return self.post('/me/units/', {'unit': str(self.unit.pk), 'role': role, **extra}, expect=201)

    def as_manager(self):
        self.client.credentials()
        self.login_password(MANAGER, 'Manager@12345')

    def approve(self, membership_id, expect=200, **body):
        self.as_manager()
        return self.post(f'/manage/memberships/{membership_id}/approve/', body, expect=expect)

    # -------------------------------------------------------------- tenancy

    def test_new_tenant_can_end_the_current_tenancy(self):
        owner = self.person('+971500100001', 'Omar Owner')
        t1 = self.person('+971500100002', 'Tina Tenant')
        fam = self.person('+971500100003', 'Tara Family')
        t2 = self.person('+971500100004', 'Nabil NewTenant')
        self.approve(self.join(owner, 'owner')['id'])
        r = self.join(t1, 'tenant', lease_start=str(timezone.localdate()),
                      lease_end=str(timezone.localdate() + timedelta(days=365)))
        self.approve(r['id'])
        # Renting out: the owner now lives elsewhere and stops getting gate calls.
        self.assertFalse(Membership.objects.get(user=owner, unit=self.unit).is_resident)
        self.approve(self.join(fam, 'family')['id'])
        self.assertEqual(Membership.objects.get(user=fam).primary.user, t1)

        r = self.join(t2, 'tenant')
        self.as_manager()
        pending = self.get(f'/manage/memberships/{r["id"]}/')
        self.assertIn('tenant_exists', [c['code'] for c in pending['conflicts']])
        done = self.approve(r['id'], replace=True)
        self.assertEqual(set(done['moved_out']), {'Tina Tenant', 'Tara Family'})
        self.assertEqual(Membership.objects.get(user=t1).status, 'moved_out')
        self.assertEqual(Membership.objects.get(user=fam).status, 'moved_out')
        self.assertEqual(Membership.objects.get(user=owner).status, 'approved')  # still the owner

    def test_gate_calls_go_to_residents_not_owner_living_elsewhere(self):
        owner = self.person('+971500100011', 'Away Owner')
        tenant = self.person('+971500100012', 'Home Tenant')
        self.approve(self.join(owner, 'owner')['id'])
        self.approve(self.join(tenant, 'tenant')['id'])
        notify_unit(self.unit, 'Rider is at the gate')
        self.assertTrue(Notification.objects.filter(user=tenant, title='Rider is at the gate').exists())
        self.assertFalse(Notification.objects.filter(user=owner, title='Rider is at the gate').exists())

    # -------------------------------------------------------------- ownership

    def test_sale_transfers_ownership_or_adds_co_owner(self):
        a = self.person('+971500100021', 'Seller One')
        b = self.person('+971500100022', 'Co Owner')
        c = self.person('+971500100023', 'Buyer Three')
        self.approve(self.join(a, 'owner')['id'])
        r = self.join(b, 'owner')
        self.as_manager()
        self.assertIn('owner_exists', [x['code'] for x in self.get(f'/manage/memberships/{r["id"]}/')['conflicts']])
        self.approve(r['id'])  # co-owner
        self.assertEqual(Membership.objects.filter(unit=self.unit, role='owner', status='approved').count(), 2)
        self.approve(self.join(c, 'owner')['id'], replace=True)  # sale
        owners = Membership.objects.filter(unit=self.unit, role='owner', status='approved')
        self.assertEqual([m.user for m in owners], [c])

    def test_competing_requests_are_flagged(self):
        x = self.person('+971500100031', 'First Asker')
        y = self.person('+971500100032', 'Second Asker')
        self.join(x, 'owner')
        r = self.join(y, 'owner')
        self.as_manager()
        self.assertIn('competing_requests', [c['code'] for c in self.get(f'/manage/memberships/{r["id"]}/')['conflicts']])

    # -------------------------------------------------------------- household

    def test_household_head_approves_family_and_family_leaves_with_them(self):
        head = self.person('+971500100041', 'Hana Head')
        kid = self.person('+971500100042', 'Kid Member')
        self.approve(self.join(head, 'owner')['id'])
        r = self.join(kid, 'family')
        self.assertTrue(Notification.objects.filter(user=head, title__contains='asked to join').exists())
        self.client.credentials()
        self.login_otp(head.phone)
        listed = self.get('/me/household/')
        self.assertEqual([m['id'] for m in listed], [r['id']])
        self.post(f'/me/household/{r["id"]}/approve/')
        self.assertEqual(Membership.objects.get(user=kid).status, 'approved')
        # Owner leaves: the family goes too, and history is kept.
        mine = Membership.objects.get(user=head)
        self.assertEqual(self.client.delete(f'{API}/me/units/{mine.pk}/').status_code, 204)
        self.assertEqual(Membership.objects.get(user=head).status, 'moved_out')
        self.assertEqual(Membership.objects.get(user=kid).status, 'moved_out')
        self.assertIsNotNone(Membership.objects.get(user=kid).moved_out_at)

    def test_can_ask_again_after_moving_out(self):
        p = self.person('+971500100051', 'Returning Resident')
        first = self.approve(self.join(p, 'tenant')['id'])
        occupancy.move_out(Membership.objects.get(pk=first['id']), self.manager)
        again = self.join(p, 'tenant')
        self.assertEqual(again['id'], first['id'])  # same record reopened
        self.assertEqual(again['status'], 'pending')

    # -------------------------------------------------------------- move-out clearance

    def test_move_out_needs_dues_cleared_or_override_and_completion_moves_out(self):
        p = self.person('+971500100061', 'Mover Out')
        self.approve(self.join(p, 'tenant')['id'])
        build_invoice(community=self.palm, unit=self.unit, title='Service charges', amount=1000,
                      due_date=timezone.localdate()).save()
        self.client.credentials()
        self.login_otp(p.phone)
        self.client.credentials(HTTP_AUTHORIZATION=self.client._credentials['HTTP_AUTHORIZATION'],
                                HTTP_X_UNIT_ID=str(self.unit.pk))
        req = self.post('/move-requests/', {'move_type': 'move_out', 'move_date': str(timezone.localdate())}, expect=201)
        self.as_manager()
        r = self.post(f'/manage/move-requests/{req["id"]}/approve/', {}, expect=400)
        self.assertEqual(r['code'], 'dues_outstanding')
        self.post(f'/manage/move-requests/{req["id"]}/approve/', {'override_dues': True})
        done = self.post(f'/manage/move-requests/{req["id"]}/complete/', {'override_dues': True})
        self.assertEqual(done['moved_out'], ['Mover Out'])
        self.assertEqual(MoveRequest.objects.get(pk=req['id']).status, 'completed')
        self.assertEqual(Membership.objects.get(user=p).status, 'moved_out')

    # -------------------------------------------------------------- lease reminders

    def test_lease_reminders_are_sent_once_before_and_once_after(self):
        p = self.person('+971500100071', 'Lease Ender')
        m = Membership.objects.get(pk=self.approve(self.join(p, 'tenant')['id'])['id'])
        m.lease_end = timezone.localdate() + timedelta(days=10)
        m.save()
        self.assertEqual(occupancy.send_lease_reminders(), 1)
        self.assertEqual(occupancy.send_lease_reminders(), 0)
        # Ten days later the lease has ended (the first reminder went out before the end date).
        Membership.objects.filter(pk=m.pk).update(lease_end=timezone.localdate() - timedelta(days=1),
                                                  lease_reminder_sent=timezone.localdate() - timedelta(days=11))
        self.assertEqual(occupancy.send_lease_reminders(), 1)
        self.assertTrue(Notification.objects.filter(user=p, title__contains='ended').exists())
