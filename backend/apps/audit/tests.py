"""Compliance features: audit log, 2FA, device sessions, roles, privacy (PDPL), retention, VAT invoices."""

from datetime import timedelta

import pyotp
from django.db import connection, transaction
from django.test import override_settings
from django.utils import timezone

from apps.accounts.models import ConsentRecord, DeviceSession, User
from apps.accounts.security import decrypt
from apps.audit.models import AuditLog
from apps.audit.services import verify_chain
from apps.communities.models import Membership, StaffMember
from apps.core.retention import REMOVED, run_retention
from apps.core.tests import API, RESIDENT, Base
from apps.engagement.models import Poll, PollOption
from apps.gate.models import Visitor

PLATFORM, MANAGER = '+971500000001', '+971500000002'


class AuditLogTests(Base):
    def test_every_change_is_logged_with_actor_role_and_ip(self):
        self.login_password(MANAGER, 'Manager@12345')
        n = self.post('/manage/notices/', {'community': str(self.palm.pk), 'title': 'Pool closed', 'body': 'Cleaning.'},
                      expect=201)
        entry = AuditLog.objects.filter(object_type='manage/notices', action='create').first()
        self.assertIsNotNone(entry)
        self.assertEqual(str(entry.object_id), str(n['id']))
        self.assertEqual(str(entry.community_id), str(self.palm.pk))
        self.assertIn('admin@Palm Vista', entry.actor_roles)
        self.assertTrue(entry.ip_address)

    def test_logins_and_failed_logins_are_logged_without_secrets(self):
        self.client.post(f'{API}/auth/login/', {'identifier': MANAGER, 'password': 'wrong'}, format='json')
        failed = AuditLog.objects.filter(action='login_failed').first()
        self.assertIsNotNone(failed)
        self.assertEqual(failed.details['request']['password'], '***')
        self.login_password(MANAGER, 'Manager@12345')
        self.assertTrue(AuditLog.objects.filter(action='login', actor_label__contains=MANAGER).exists())

    def test_entries_cannot_be_changed_and_chain_verifies(self):
        self.login_password(MANAGER, 'Manager@12345')
        self.post('/manage/notices/', {'community': str(self.palm.pk), 'title': 'A', 'body': 'B'}, expect=201)
        entry = AuditLog.objects.order_by('-id').first()
        with self.assertRaises(ValueError):
            entry.delete()
        with self.assertRaises(Exception), transaction.atomic():  # database trigger
            with connection.cursor() as c:
                c.execute('UPDATE audit_auditlog SET action = %s WHERE id = %s', ['tampered', entry.id])
        self.assertIsNone(verify_chain()[1])

    def test_auditor_reads_logs_and_exports_with_checksum(self):
        self.login_password(MANAGER, 'Manager@12345')
        self.post('/manage/notices/', {'community': str(self.palm.pk), 'title': 'A', 'body': 'B'}, expect=201)
        auditor = User.objects.create_user('+971500000099', 'Audit@12345', full_name='Ada Auditor')
        StaffMember.objects.create(community=self.palm, user=auditor, name='Ada', phone=auditor.phone, role='auditor')
        self.login_password(auditor.phone, 'Audit@12345')
        logs = self.get('/manage/audit-logs/')
        self.assertTrue(logs['count'] >= 1)
        r = self.client.get(f'{API}/manage/audit-logs/export/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r['X-Content-SHA256']), 64)
        # Read-only: an auditor can see notices but not create one.
        self.get('/manage/notices/')
        self.post('/manage/notices/', {'community': str(self.palm.pk), 'title': 'X', 'body': 'Y'}, expect=403)

    def test_residents_cannot_read_audit_logs(self):
        self.as_resident(self.dubai_unit)
        self.get('/manage/audit-logs/', expect=403)


class RoleTests(Base):
    def test_finance_admin_bills_but_cannot_post_notices(self):
        fin = User.objects.create_user('+971500000088', 'Finance@12345', full_name='Fiona Finance')
        StaffMember.objects.create(community=self.palm, user=fin, name='Fiona', phone=fin.phone, role='finance')
        self.login_password(fin.phone, 'Finance@12345')
        self.get('/manage/invoices/')
        self.post('/manage/charge-types/', {'community': str(self.palm.pk), 'name': 'Chiller', 'default_amount': '100',
                                            'frequency': 'monthly'}, expect=201)
        self.post('/manage/notices/', {'community': str(self.palm.pk), 'title': 'X', 'body': 'Y'}, expect=403)

    def test_owners_only_poll_blocks_tenants(self):
        poll = Poll.objects.create(community=self.palm, question='Approve the 2027 budget?', owners_only=True,
                                   closes_at=timezone.now() + timedelta(days=3))
        opt = PollOption.objects.create(poll=poll, label='Yes', order=0)
        tenant = User.objects.create_user('+971500000077', full_name='Tom Tenant')
        unit = self.dubai_unit.tower.units.exclude(pk=self.dubai_unit.pk).first()
        Membership.objects.create(user=tenant, unit=unit, role='tenant', status='approved')
        self.login_otp(tenant.phone)
        data = self.get(f'/polls/{poll.pk}/')
        self.assertFalse(data['can_vote'])
        self.post(f'/polls/{poll.pk}/vote/', {'option': opt.pk}, expect=400)


class SessionTests(Base):
    def test_signing_out_a_device_ends_its_access(self):
        first = self.login_otp(RESIDENT)
        self.get('/me/')
        sessions = self.get('/me/sessions/')
        self.assertEqual(sum(s['is_current'] for s in sessions), 1)
        self.post('/me/sessions/sign-out-others/')  # nothing else to sign out
        self.client.delete(f'{API}/me/sessions/{sessions[0]["id"]}/')
        self.get('/me/', expect=401)
        r = self.client.post(f'{API}/auth/token/refresh/', {'refresh': first['refresh']}, format='json')
        self.assertEqual(r.status_code, 401)

    def test_role_change_signs_the_person_out(self):
        self.login_password(MANAGER, 'Manager@12345')
        self.get('/me/')
        staff = StaffMember.objects.get(user__phone=MANAGER, community=self.palm)
        staff.role = 'guard'
        staff.save()
        self.get('/me/', expect=401)


class TwoFactorTests(Base):
    def test_enable_then_sign_in_needs_the_code(self):
        self.login_password(MANAGER, 'Manager@12345')
        setup = self.post('/me/2fa/setup/')
        self.assertTrue(setup['qr_svg'].startswith('data:image/svg+xml'))
        user = User.objects.get(phone=MANAGER)
        self.assertNotEqual(user.totp_secret, setup['secret'])  # stored encrypted
        self.assertEqual(decrypt(user.totp_secret), setup['secret'])
        self.post('/me/2fa/enable/', {'code': '000000'}, expect=400)
        tokens = self.post('/me/2fa/enable/', {'code': pyotp.TOTP(setup['secret']).now()})
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {tokens["access"]}')
        self.get('/manage/notices/')

        self.client.credentials()
        first = self.post('/auth/login/', {'identifier': MANAGER, 'password': 'Manager@12345'})
        self.assertTrue(first['two_factor_required'])
        self.assertNotIn('access', first)
        self.post('/auth/2fa/verify/', {'ticket': first['ticket'], 'code': '123456'}, expect=400)
        done = self.post('/auth/2fa/verify/', {'ticket': first['ticket'], 'code': pyotp.TOTP(setup['secret']).now()})
        self.assertIn('access', done)

    @override_settings(REQUIRE_ADMIN_2FA=True)
    def test_policy_requires_admins_to_set_up_2fa(self):
        self.login_password(MANAGER, 'Manager@12345')
        me = self.get('/me/')
        self.assertTrue(me['two_factor_setup_required'])
        r = self.client.get(f'{API}/manage/notices/')
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.data['code'], 'two_factor_setup_required')
        # Residents are not affected.
        self.as_resident(self.dubai_unit)
        self.get('/notices/')


class PrivacyTests(Base):
    def test_signup_records_consent_and_directory_is_opt_in(self):
        r = self.client.post(f'{API}/auth/otp/request/', {'phone': '+971509998877', 'purpose': 'signup'}, format='json')
        self.post('/auth/otp/verify/', {'phone': '+971509998877', 'code': r.data['debug_code'], 'purpose': 'signup',
                                        'full_name': 'New Person', 'accept_terms': True})
        user = User.objects.get(phone='+971509998877')
        self.assertEqual(set(ConsentRecord.objects.filter(user=user).values_list('kind', flat=True)),
                         {'terms', 'privacy'})
        self.client.credentials()
        self.login_otp('+971509998877')
        self.assertFalse(self.get('/me/settings/')['privacy_prefs']['show_in_directory'])
        self.patch('/me/settings/', {'privacy_prefs': {'show_in_directory': True}})
        self.assertTrue(ConsentRecord.objects.filter(user=user, kind='directory', granted=True).exists())

    def test_export_and_delete_account(self):
        self.as_resident(self.dubai_unit)
        r = self.client.get(f'{API}/me/export/')
        self.assertEqual(r.status_code, 200)
        self.assertIn(b'"memberships"', r.content)
        self.post('/me/delete/', {'confirm': 'nope'}, expect=400)
        self.post('/me/delete/', {'confirm': 'DELETE'})
        user = User.objects.get(full_name='Deleted user')
        self.assertFalse(user.is_active)
        self.assertTrue(user.phone.startswith('deleted-'))
        self.assertFalse(Membership.objects.filter(user=user, status='approved').exists())
        self.assertFalse(DeviceSession.objects.filter(user=user, revoked_at__isnull=True).exists())
        self.get('/me/', expect=401)
        # The phone number is free to sign up again.
        r = self.client.post(f'{API}/auth/otp/request/', {'phone': RESIDENT, 'purpose': 'login'}, format='json')
        self.assertEqual(r.status_code, 404)


class RetentionAndVatTests(Base):
    def test_old_visitor_details_are_removed(self):
        old = Visitor.objects.filter(community=self.palm).first()
        Visitor.objects.filter(pk=old.pk).update(status='exited', phone='+971501112222', vehicle_no='Dubai A 1',
                                                 created_at=timezone.now() - timedelta(days=120))
        report = run_retention()
        self.assertGreaterEqual(report['visitors_anonymised'], 1)
        old.refresh_from_db()
        self.assertEqual((old.name, old.phone, old.vehicle_no), (REMOVED, '', ''))

    def test_tax_invoice_shows_trn(self):
        self.palm.tax_registration_number = '100123456700003'
        self.palm.legal_name = 'Palm Vista Owners Association'
        self.palm.save()
        self.as_resident(self.dubai_unit)
        invoices = self.get('/finance/invoices/')['results']
        taxed = [i for i in invoices if float(i['tax_amount']) > 0]
        self.assertTrue(taxed, 'demo data should contain a VAT invoice')
        self.assertTrue(taxed[0]['is_tax_invoice'])
        self.assertEqual(taxed[0]['issuer']['trn'], '100123456700003')


class AdminAccessTests(Base):
    """Platform admins create admins for several communities / towers; each admin sees only what was granted."""

    def create_admin(self, grants, **extra):
        self.client.credentials()
        self.login_password(PLATFORM, 'Admin@12345')
        return self.post('/platform/admins/', {'full_name': 'Asha Admin', 'phone': '+971500000066',
                                               'password': 'Asha@12345', 'access': grants, **extra}, expect=201)

    def test_multi_community_admin_sees_only_granted_communities(self):
        tower = self.palm.towers.first()
        admin = self.create_admin([
            {'community': str(self.palm.pk), 'role': 'manager', 'towers': [str(tower.pk)]},
            {'community': str(self.sea.pk), 'role': 'admin'},
        ])
        self.assertEqual({g['community_name'] for g in admin['access']}, {self.palm.name, self.sea.name})
        self.assertTrue(admin['has_password'])
        self.client.credentials()
        self.login_password('+971500000066', 'Asha@12345')
        names = [c['name'] for c in self.get('/manage/communities/')['results']]
        self.assertEqual(sorted(names), sorted([self.palm.name, self.sea.name]))  # each exactly once
        # Tower-limited in Palm Vista: only flats of that tower.
        units = self.get('/manage/units/', community=str(self.palm.pk), page_size=500)['results']
        self.assertTrue(units)
        self.assertEqual({str(u['tower']) for u in units}, {str(tower.pk)})

    def test_editing_replaces_access_and_delete_removes_it(self):
        admin = self.create_admin([{'community': str(self.palm.pk), 'role': 'admin'}])
        updated = self.patch(f'/platform/admins/{admin["id"]}/',
                             {'access': [{'community': str(self.sea.pk), 'role': 'finance'}]})
        self.assertEqual([(g['community_name'], g['role']) for g in updated['access']], [(self.sea.name, 'finance')])
        self.assertFalse(StaffMember.objects.filter(user_id=admin['id'], community=self.palm).exists())
        r = self.client.delete(f'{API}/platform/admins/{admin["id"]}/')
        self.assertEqual(r.status_code, 204)
        self.assertFalse(StaffMember.objects.filter(user_id=admin['id']).exists())

    def test_validation_and_permissions(self):
        self.login_password(PLATFORM, 'Admin@12345')
        other = self.sea.towers.first()
        r = self.post('/platform/admins/', {'full_name': 'X', 'phone': '+971500000055', 'access': [
            {'community': str(self.palm.pk), 'role': 'admin', 'towers': [str(other.pk)]}]}, expect=400)
        self.assertIn('access', r)
        self.post('/platform/admins/', {'full_name': 'X', 'phone': '+971500000055', 'access': []}, expect=400)
        self.client.credentials()
        self.login_password(MANAGER, 'Manager@12345')  # community admin, not platform admin
        self.get('/platform/admins/', expect=403)


class UnitStatusTests(Base):
    def test_residents_cannot_join_flats_under_construction(self):
        unit = self.dubai_unit.tower.units.exclude(memberships__isnull=False).first()
        unit.status = 'under_construction'
        unit.save()
        user = User.objects.create_user('+971500000044', full_name='New Buyer')
        self.login_otp(user.phone)
        listed = self.get(f'/communities/{self.palm.pk}/units/', tower=str(unit.tower_id))
        self.assertNotIn(str(unit.pk), [str(u['id']) for u in listed])
        r = self.post('/me/units/', {'unit': str(unit.pk), 'role': 'owner'}, expect=400)
        self.assertIn('under construction', str(r).lower())
