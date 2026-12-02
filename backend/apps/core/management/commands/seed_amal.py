"""python manage.py seed_amal — a complete Dubai-style demo community, "Amal Community", for client demos and videos.

Creates the community (Dubai, AED, 5% VAT), three towers with flats, gates, staff, residents, service-charge and
district-cooling bills, notices, polls, events, visitors, help-desk tickets, daily help, vendors and forum posts.

Fixed demo logins (OTP code is shown in the app while OTP_SHOW_CODE / DEBUG is on):
  Resident  Sara Khan      +971500001001   Al Noor · 1204
  Guard     Rajan Thapa    +971500001002   Main Gate
  Manager   Layla Haddad   +971500001003   password Amal@2026 (admin dashboard)

  --remove   delete Amal Community and its sample people again
"""

import random
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.communities.models import Community, EmergencyContact, Gate, Membership, StaffMember, Tower, Unit
from apps.engagement.models import (
    Classified, Event, EventRSVP, ForumPost, ForumReply, MoveRequest, Notice, Poll, PollOption, PollVote, ServiceVendor,
)
from apps.finance.models import ChargeType, Payment, PaymentAllocation
from apps.finance.services import build_invoice, complete_payment, new_payment_reference
from apps.gate.models import Incident, Visitor
from apps.gate.services import new_pass_code
from apps.helpdesk.models import Ticket, TicketCategory, TicketUpdate
from apps.helpdesk.views import next_ticket_number
from apps.household.models import DailyHelp, DailyHelpAssignment, DailyHelpAttendance, FamilyMember, Vehicle
from apps.locations.models import City, Country

SLUG = 'amal-community'
SAMPLE_PREFIX = '+9715500'  # random sample residents: +9715500xxxxx
RESIDENT, GUARD, MANAGER, GUARD2 = '+971500001001', '+971500001002', '+971500001003', '+971500001004'
FIXED = [RESIDENT, GUARD, MANAGER, GUARD2]

FIRST = ['Omar', 'Ahmed', 'Khalid', 'Yousef', 'Hamdan', 'Rashid', 'Faisal', 'Tariq', 'Daniel', 'James', 'Arjun',
         'Rohan', 'Marco', 'Fatima', 'Mariam', 'Noura', 'Aisha', 'Hessa', 'Layla', 'Emma', 'Sophie', 'Priya', 'Anna',
         'Elena', 'Zainab', 'Huda']
LAST = ['Al Mansoori', 'Al Hashimi', 'Al Falasi', 'Al Suwaidi', 'Al Nuaimi', 'Haddad', 'Nasser', 'Rahman',
        'Williams', 'Thompson', 'Menon', 'Kapoor', 'Rossi', 'Petrova', 'Fernandes', 'Siddiqui', 'Khoury', 'Saleh']
CARS = [('Nissan Patrol', 'White'), ('Toyota Land Cruiser', 'Black'), ('Lexus LX 600', 'Pearl'), ('Tesla Model Y', 'Blue'),
        ('Mitsubishi Pajero', 'Silver'), ('Range Rover Sport', 'Grey'), ('Toyota Camry', 'White'), ('Kia Sportage', 'Red')]
TOWERS = [('Al Noor', 'AN'), ('Al Reem', 'AR'), ('Al Yasmin', 'AY')]
FLOORS, PER_FLOOR = 12, 4
SERVICE_RATE = Decimal('16')  # AED per sq ft per year, billed quarterly


class Command(BaseCommand):
    help = 'Create the Dubai-style "Amal Community" demo.'

    def add_arguments(self, parser):
        parser.add_argument('--remove', action='store_true', help='Delete Amal Community and its sample people')

    def handle(self, *args, **opts):
        if opts['remove']:
            with transaction.atomic():
                Community.objects.filter(slug=SLUG).delete()
                User.objects.filter(phone__startswith=SAMPLE_PREFIX).delete()
                User.objects.filter(phone__in=FIXED).delete()
            self.stdout.write(self.style.SUCCESS('Removed Amal Community.'))
            return
        if Community.objects.filter(slug=SLUG).exists():
            self.stdout.write(self.style.WARNING('Amal Community already exists. Run with --remove first to recreate it.'))
            return
        if not City.objects.filter(name='Dubai', country__iso2='AE').exists():
            self.stdout.write(self.style.ERROR('Dubai / UAE master data is missing. Run seed_demo or bootstrap first.'))
            return
        with transaction.atomic():
            self.seed()
        self.stdout.write(self.style.SUCCESS('Amal Community is ready.'))
        self.stdout.write(f'  Resident  Sara Khan     {RESIDENT}  (Al Noor · 1204, OTP)\n'
                          f'  Guard     Rajan Thapa   {GUARD}  (OTP)\n'
                          f'  Manager   Layla Haddad  {MANAGER}  password Amal@2026')

    # ------------------------------------------------------------------ helpers

    def fixed(self, phone, name, password=None):
        u, _ = User.objects.get_or_create(phone=phone, defaults={'full_name': name, 'country': self.country})
        if password:
            u.set_password(password)
            u.save()
        return u

    def person(self, name):
        while True:
            phone = f'{SAMPLE_PREFIX}{self.rng.randint(0, 99999):05d}'
            if not User.objects.filter(phone=phone).exists():
                return User.objects.create(phone=phone, full_name=name, country=self.country)

    def phone(self):
        return f'{SAMPLE_PREFIX}{self.rng.randint(0, 99999):05d}'

    def name(self):
        return f'{self.rng.choice(FIRST)} {self.rng.choice(LAST)}'

    def plate(self):
        return f'Dubai {self.rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ")} {self.rng.randint(10000, 99999)}'

    def at(self, days=0, hours=0, minutes=0):
        return self.now + timedelta(days=days, hours=hours, minutes=minutes)

    # ------------------------------------------------------------------ seed

    def seed(self):
        self.rng = random.Random('amal')
        self.now = timezone.now()
        self.country = Country.objects.get(iso2='AE')
        today = timezone.localdate()
        city = City.objects.get(name='Dubai', country=self.country)

        c = Community.objects.create(
            city=city, name='Amal Community', slug=SLUG, address='Al Barsha South, Dubai, United Arab Emirates',
            contact_phone='+97145501000', contact_email='community@amal.example', primary_color='#0F766E',
            legal_name='Amal Community Owners Association', tax_registration_number='100000000000003',
            secondary_color='#C8A24A',
        )
        cur = c.currency
        main_gate = Gate.objects.create(community=c, name='Main Gate')
        Gate.objects.create(community=c, name='Parking Gate (B1)')

        # Towers and flats ----------------------------------------------------------------------------
        towers = []
        for name, code in TOWERS:
            t = Tower.objects.create(community=c, name=name, code=code, floors=FLOORS, lifts=3, parking_slots=60,
                                     maintenance_amount=Decimal('4200'))
            units = []
            for floor in range(1, FLOORS + 1):
                for n in range(1, PER_FLOOR + 1):
                    beds = [1, 2, 2, 3][n - 1]
                    units.append(Unit(tower=t, number=f'{floor}{n:02d}', floor=floor, bedrooms=beds,
                                      area_sqft={1: 780, 2: 1250, 3: 1780}[beds]))
            Unit.objects.bulk_create(units)
            towers.append(t)

        # Staff ---------------------------------------------------------------------------------------
        manager = self.fixed(MANAGER, 'Layla Haddad', password='Amal@2026')
        StaffMember.objects.create(community=c, user=manager, name=manager.full_name, phone=manager.phone,
                                   role='admin', designation='Community Manager')
        guard = self.fixed(GUARD, 'Rajan Thapa')
        guard2 = self.fixed(GUARD2, 'Joseph Mensah')
        StaffMember.objects.create(community=c, user=guard, name=guard.full_name, phone=guard.phone, role='guard',
                                   designation='Security Supervisor', shift='Day shift (7 AM – 7 PM)')
        StaffMember.objects.create(community=c, user=guard2, name=guard2.full_name, phone=guard2.phone, role='guard',
                                   designation='Security Guard', shift='Night shift (7 PM – 7 AM)')
        facility = {}
        for designation, nm in [('MEP Technician', 'Arun Pillai'), ('Plumber', 'Bilal Ahmed'),
                                ('Housekeeping Supervisor', 'Maricel Santos'), ('Lift Technician', 'Kamal Perera'),
                                ('AC Technician', 'Sameer Qureshi')]:
            facility[designation] = StaffMember.objects.create(community=c, name=nm, phone=self.phone(), role='facility',
                                                               designation=designation, shift='On call')

        EmergencyContact.objects.bulk_create([
            EmergencyContact(community=c, name='Police', phone='999', icon='local_police', order=0),
            EmergencyContact(community=c, name='Ambulance', phone='998', icon='emergency', order=1),
            EmergencyContact(community=c, name='Civil Defence (Fire)', phone='997', icon='local_fire_department', order=2),
            EmergencyContact(community=c, name='DEWA Emergency', phone='991', icon='bolt', order=3),
            EmergencyContact(community=c, name='Community Management Office', phone='+97145501000', icon='apartment', order=4),
            EmergencyContact(community=c, name='Security Control Room', phone=guard.phone, icon='shield', order=5),
        ])

        # Residents -----------------------------------------------------------------------------------
        residents = []  # (user, unit)
        sara = self.fixed(RESIDENT, 'Sara Khan')
        sara_unit = Unit.objects.get(tower=towers[0], number='1204')
        Membership.objects.create(user=sara, unit=sara_unit, role='owner', status='approved',
                                  approved_at=self.at(days=-210), approved_by=manager)
        FamilyMember.objects.create(unit=sara_unit, name='Imran Khan', relation='Spouse', phone=self.phone())
        FamilyMember.objects.create(unit=sara_unit, name='Aisha Khan', relation='Daughter', is_minor=True)
        Vehicle.objects.create(unit=sara_unit, number='Dubai K 48213', make_model='Toyota Land Cruiser', color='White',
                               parking_slot='B1-112')
        residents.append((sara, sara_unit))

        for tower in towers:
            units = list(tower.units.exclude(pk=sara_unit.pk).order_by('floor', 'number'))
            picks = units[3::5][:9]
            for i, unit in enumerate(picks):
                user = self.person(self.name())
                if i == len(picks) - 1:
                    Membership.objects.create(user=user, unit=unit, role='tenant', note='Ejari attached, moving in next week')
                    continue  # pending approval for the dashboard demo
                role = 'tenant' if i % 3 == 2 else 'owner'
                since = today - timedelta(days=self.rng.randint(20, 400))
                tenancy = {}
                if role == 'tenant':
                    # Yearly tenancy contracts; one per tower ends within the month to show renewal alerts.
                    start = since if i != 2 or tower != towers[0] else today - timedelta(days=345)
                    tenancy = dict(lease_start=start, lease_end=start + timedelta(days=365))
                Membership.objects.create(user=user, unit=unit, role=role, status='approved', moved_in_at=since,
                                          approved_at=self.at(days=-(today - since).days), approved_by=manager, **tenancy)
                residents.append((user, unit))
                surname = user.full_name.split(' ', 1)[-1]
                if i % 2 == 0:
                    FamilyMember.objects.create(unit=unit, name=f'{self.rng.choice(["Mariam", "Noura", "Emma", "Priya"])} {surname}',
                                                relation='Spouse', phone=self.phone())
                    FamilyMember.objects.create(unit=unit, name=f'{self.rng.choice(["Zayed", "Lina", "Adam", "Sofia"])} {surname}',
                                                relation=self.rng.choice(['Son', 'Daughter']), is_minor=True)
                if i % 3 != 1:
                    car, color = self.rng.choice(CARS)
                    Vehicle.objects.create(unit=unit, number=self.plate(), make_model=car, color=color,
                                           parking_slot=f'B{self.rng.randint(1, 2)}-{self.rng.randint(1, 180)}')

        # Finance: quarterly service charges + monthly district cooling ------------------------------------
        service = ChargeType.objects.create(community=c, name='Service charges', frequency='quarterly',
                                            default_amount=Decimal('5000'), is_taxable=False)
        cooling = ChargeType.objects.create(community=c, name='District cooling (Empower)', frequency='monthly',
                                            default_amount=Decimal('420'))
        ChargeType.objects.create(community=c, name='Additional parking bay', frequency='yearly', default_amount=Decimal('3000'))
        ChargeType.objects.create(community=c, name='Party hall booking', frequency='one_time', default_amount=Decimal('750'))
        ChargeType.objects.create(community=c, name='Move-in / move-out fee', frequency='one_time', default_amount=Decimal('1000'),
                                  is_taxable=False)

        this_month = today.replace(day=1)
        months = [(this_month - timedelta(days=1)).replace(day=1)]
        months.insert(0, (months[0] - timedelta(days=1)).replace(day=1))
        q = (this_month.month - 1) // 3
        q_start = this_month.replace(month=q * 3 + 1)
        prev_q = (q_start - timedelta(days=1)).replace(day=1)
        prev_q = prev_q.replace(month=((prev_q.month - 1) // 3) * 3 + 1)
        bills = []  # (unit, user, charge, amount, label, due, paid?)
        for idx, (user, unit) in enumerate(residents):
            quarterly = (Decimal(unit.area_sqft) * SERVICE_RATE / 4).quantize(Decimal('1'))
            bills.append((unit, user, service, quarterly, f'Q{(prev_q.month - 1) // 3 + 1} {prev_q.year}', prev_q + timedelta(days=14), True))
            bills.append((unit, user, service, quarterly, f'Q{q + 1} {q_start.year}', q_start + timedelta(days=14),
                          user != sara and idx % 4 != 3))
            for m in months + [this_month]:
                amount = Decimal({1: 260, 2: 420, 3: 590}[unit.bedrooms]) + self.rng.randint(-40, 60)
                paid = m != this_month and (user != sara or m != months[-1]) and idx % 5 != 4
                bills.append((unit, user, cooling, amount, m.strftime('%B %Y'), m + timedelta(days=24), paid))
        numbers = set()
        for unit, user, ct, amount, label, due, paid in bills:
            inv = build_invoice(community=c, unit=unit, title=ct.name, amount=amount, due_date=due, period_label=label,
                                charge_type=ct, issued_by=manager, exclude_numbers=numbers)
            inv.save()
            numbers.add(inv.number)
            if not paid:
                continue
            method = self.rng.choice(['card', 'card', 'apple_pay', 'bank_transfer', 'cheque'])
            p = Payment.objects.create(community=c, unit=unit, user=user, reference=new_payment_reference(), currency=inv.currency,
                                       amount=inv.total, method=method,
                                       gateway='mock' if method in ('card', 'apple_pay') else 'offline')
            PaymentAllocation.objects.create(payment=p, invoice=inv, amount=inv.total)
            complete_payment(p, True, 'SEED')
            paid_on = min(due - timedelta(days=self.rng.randint(1, 10)), today)
            Payment.objects.filter(pk=p.pk).update(paid_at=timezone.make_aware(
                timezone.datetime.combine(paid_on, timezone.datetime.min.time()) + timedelta(hours=self.rng.randint(8, 21))))

        # Notices -------------------------------------------------------------------------------------
        for i, (title, body, cat, pinned, target) in enumerate([
            ('UAE National Day celebrations 🇦🇪', 'Join your neighbours on the podium on 2 December from 5 PM: heritage '
             'activities, henna, Arabic coffee, kids\' face painting and fireworks viewing.', 'Event', True, []),
            ('Q1 2027 service charges', 'Service charges for Q1 2027 will be issued on 1 January as per the budget approved '
             'by the Owners Association. Pay by card or Apple Pay in the app.', 'Finance', True, []),
            ('Chiller maintenance in Al Reem', 'District cooling will be paused in Al Reem on Saturday 9 AM – 1 PM for chiller '
             'maintenance. Please keep windows closed to retain cooling.', 'Maintenance', False, towers[1:2]),
            ('Fire drill this Thursday', 'Dubai Civil Defence approved fire drill on Thursday at 11 AM. Alarms will sound for '
             'about 10 minutes. Please follow the marshals to the assembly point near the Main Gate.', 'Safety', False, []),
            ('Winter pool timings', 'From 1 December the swimming pool is open 7 AM – 9 PM. Children under 12 must be '
             'accompanied by an adult. Lifeguard on duty 9 AM – 7 PM.', 'Amenities', False, []),
            ('Lift upgrade in Al Yasmin', 'Lift 2 in Al Yasmin is being modernised from Monday for two weeks. Lifts 1 and 3 '
             'remain in service.', 'Maintenance', False, towers[2:]),
            ('Parking access cards renewal', 'Collect your 2027 parking access cards from the management office (Ground '
             'floor, Al Noor) with your Ejari or title deed copy.', 'Security', False, []),
        ]):
            n = Notice.objects.create(community=c, title=title, body=body, category=cat, is_pinned=pinned,
                                      published_at=self.at(days=-i * 2, hours=-2), posted_by=manager,
                                      author_label='Amal Community Management')
            if target:
                n.target_towers.set(target)

        # Polls ---------------------------------------------------------------------------------------
        for question, options, days, desc in [
            ('Should we add EV chargers in B1 parking?', ['Yes, 10 chargers', 'Start with 4 chargers', 'Not now'], 6,
             'Estimated cost AED 85,000 from the reserve fund. DEWA Green Charger tariff applies to users.'),
            ('Convert the old tennis court into two padel courts?', ['Yes', 'No, keep tennis'], 9, ''),
            ('Preferred time for the community iftar during Ramadan', ['Weekday evenings', 'Fridays', 'Saturdays'], 14, ''),
            ('Approve the 2027 service-charge budget?', ['Approve', 'Reject', 'Abstain'], 12,
             "Owners' association vote. Budget AED 4.1 million (+3% vs 2026), to be submitted to RERA after approval."),
        ]:
            poll = Poll.objects.create(community=c, question=question, description=desc, closes_at=self.at(days=days),
                                       created_by=manager, owners_only=question.startswith('Approve the'))
            opts = [PollOption.objects.create(poll=poll, label=label, order=i) for i, label in enumerate(options)]
            for user, unit in residents[1:]:
                if poll.owners_only and not Membership.objects.filter(user=user, unit=unit, role='owner').exists():
                    continue
                if self.rng.random() < 0.75:
                    PollVote.objects.create(poll=poll, option=self.rng.choice(opts), user=user, unit=unit)

        # Events --------------------------------------------------------------------------------------
        national_day = today.replace(month=12, day=2)
        days_to_nd = (national_day - today).days if national_day >= today else 5
        for title, desc, days, hour, venue, cat, cap in [
            ('UAE National Day celebration', 'Heritage village, henna, Arabic coffee and dates, kids\' activities and a '
             'live oud performance.', days_to_nd, 17, 'Podium & Pool Deck', 'Festival', 250),
            ('Family BBQ by the pool', 'Grills, music and games for all ages. Bring a dish to share.', 9, 18, 'Pool Deck',
             'Social', 120),
            ('Padel tournament', 'Doubles, tower vs tower. Rackets available at the gym reception.', 16, 8, 'Padel Courts',
             'Sports', 32),
            ('Kite Beach clean-up', 'Join the community clean-up with Dubai Municipality. Transport from the Main Gate at 7 AM.',
             23, 7, 'Kite Beach, Umm Suqeim', 'Community', 60),
            ('Kids\' Arabic calligraphy workshop', 'For ages 6–12. All materials provided.', 12, 16, 'Community Hall', 'Kids', 25),
        ]:
            e = Event.objects.create(community=c, title=title, description=desc, venue=venue, category=cat, capacity=cap,
                                     starts_at=self.at(days=days, hours=hour - self.now.hour, minutes=-self.now.minute),
                                     created_by=manager)
            for user, unit in residents[1:]:
                if self.rng.random() < 0.55:
                    EventRSVP.objects.create(event=e, user=user, unit=unit, guests=self.rng.randint(1, 4))

        # Help desk -----------------------------------------------------------------------------------
        cats = {t.name: t for t in TicketCategory.objects.filter(community=None)}
        assignee = {'Plumbing': facility['Plumber'], 'Electrical': facility['MEP Technician'],
                    'Lift': facility['Lift Technician'], 'Housekeeping': facility['Housekeeping Supervisor'],
                    'AC / Cooling': facility['AC Technician']}
        for i, (cat, title, desc, prio, status) in enumerate([
            ('AC / Cooling', 'AC not cooling in master bedroom', 'Fan runs but the air is warm since last night.', 'high', 'in_progress'),
            ('Plumbing', 'Water heater leaking', 'Small leak under the water heater in the kitchen.', 'medium', 'open'),
            ('Lift', 'Lift 2 making noise', 'Grinding noise between floors 6 and 8.', 'medium', 'in_progress'),
            ('Housekeeping', 'Corridor carpet stain', 'Coffee stain near the lift lobby on floor 9.', 'low', 'resolved'),
            ('Parking', 'Car parked in my bay', 'A grey SUV is parked in bay B1-112 since this morning.', 'high', 'open'),
            ('Electrical', 'Balcony light not working', 'Balcony light fitting does not switch on.', 'low', 'resolved'),
        ]):
            user, unit = residents[(i * 4) % len(residents)]
            t = Ticket.objects.create(community=c, unit=unit, raised_by=user, category=cats.get(cat) or next(iter(cats.values())),
                                      number=next_ticket_number(c), title=title, description=desc, priority=prio,
                                      status=status, assigned_to=assignee.get(cat) if status != 'open' else None,
                                      resolved_at=self.at(days=-1) if status == 'resolved' else None)
            Ticket.objects.filter(pk=t.pk).update(created_at=self.at(days=-(i + 1), hours=-i))
            TicketUpdate.objects.create(ticket=t, author=user, message='Request raised', status_change='open')
            if status != 'open' and assignee.get(cat):
                TicketUpdate.objects.create(ticket=t, author=manager, message=f'Assigned to {assignee[cat].name}',
                                            status_change=status)
            if status == 'resolved':
                Ticket.objects.filter(pk=t.pk).update(rating=5, rating_comment='Fixed the same day, thank you!')

        # Visitors ------------------------------------------------------------------------------------
        others = residents[1:] or residents
        for i, (name, vtype, company, status, offset_h, unit_user) in enumerate([
            ('Talabat rider', 'delivery', 'Talabat', 'exited', -26, None),
            ('Noon delivery', 'delivery', 'Noon', 'exited', -20, residents[0]),
            ('Amazon.ae delivery', 'delivery', 'Amazon', 'exited', -5, None),
            ('Deliveroo rider', 'delivery', 'Deliveroo', 'inside', -0.2, None),
            ('Careem taxi', 'cab', 'Careem', 'exited', -30, residents[0]),
            ('Dubai Taxi', 'cab', 'RTA', 'expected', 3, None),
            ('Hassan (brother)', 'guest', '', 'expected', 4, residents[0]),
            ('DEWA meter inspection', 'service', 'DEWA', 'inside', -1, None),
            ('Aramex courier', 'delivery', 'Aramex', 'exited', -48, residents[0]),
            ('Friends from Jumeirah', 'guest', '', 'exited', -50, None),
        ]):
            user, unit = unit_user or others[i % len(others)]
            when = self.at(hours=offset_h)
            kw = dict(community=c, unit=unit, name=name, visitor_type=vtype, company=company, status=status, gate=main_gate,
                      phone=self.phone() if vtype == 'guest' else '',
                      pass_code=new_pass_code(c) if status == 'expected' else '',
                      created_by=user if status == 'expected' else guard,
                      is_walk_in=status == 'inside' and vtype == 'delivery')
            if vtype == 'cab':
                kw['vehicle_no'] = self.plate()
            if status == 'expected':
                kw.update(expected_at=when, valid_until=when + timedelta(hours=8))
            elif status in ('inside', 'exited'):
                kw['checked_in_at'] = when
                if status == 'exited':
                    kw['checked_out_at'] = when + timedelta(minutes=self.rng.randint(5, 180))
            Visitor.objects.create(**kw)

        # Daily help ----------------------------------------------------------------------------------
        for i, (name, role, timing) in enumerate([('Josephine Reyes', 'Housemaid', '8:00 AM – 12:00 PM'),
                                                  ('Lakshmi Nair', 'Cook', '5:00 PM – 8:00 PM'),
                                                  ('Anwar Hossain', 'Driver', '7:00 AM – 7:00 PM'),
                                                  ('Grace Mwangi', 'Nanny', '9:00 AM – 6:00 PM')]):
            h = DailyHelp.objects.create(community=c, name=name, role=role, phone=self.phone(), id_verified=True,
                                         pass_code=new_pass_code(c))
            homes = [residents[0]] if i == 0 else []
            homes += self.rng.sample(others, min(2 - len(homes), len(others)))
            for user, unit in homes:
                DailyHelpAssignment.objects.create(helper=h, unit=unit, timing=timing, added_by=user)
            for d in range(1, 6):
                day = today - timedelta(days=d)
                start = timezone.make_aware(timezone.datetime(day.year, day.month, day.day, 8, 0))
                DailyHelpAttendance.objects.create(helper=h, date=day, gate=main_gate, check_in=start,
                                                   check_out=start + timedelta(hours=4))

        # Vendors, forum, classifieds ------------------------------------------------------------------
        for i, (name, cat, price, eta) in enumerate([
            ('CoolBreeze AC Services', 'AC Repair', 149, 'Within 3 hours'),
            ('Sparkle Home Cleaning', 'Cleaning', 35, 'Same day (per hour)'),
            ('FixIt Handyman', 'Handyman', 99, 'Within 4 hours'),
            ('Al Barsha Pest Control', 'Pest Control', 250, 'Next day'),
            ('Fresh Fold Laundry', 'Laundry', 15, 'Pickup in 2 hours'),
            ('Desert Bloom Florist', 'Florist', 120, 'Same day'),
        ]):
            ServiceVendor.objects.create(community=c, name=name, category=cat, price_from=price, eta_text=eta,
                                         phone=f'+9714550{2000 + i}', currency=cur, description=f'{cat} for Amal residents.')
        a, b = others[0], others[min(1, len(others) - 1)]
        post = ForumPost.objects.create(community=c, unit=a[1], author=a[0], tag='Recommendations',
                                        title='Good nursery near Al Barsha South?',
                                        body='Looking for a nursery for our 3-year-old within 10 minutes. Any recommendations?')
        ForumReply.objects.create(post=post, author=sara, body='Our daughter went to one on Hessa Street. Very happy with it, happy to share details.')
        ForumPost.objects.create(community=c, unit=b[1], author=b[0], tag='Carpool', title='Carpool to DIFC',
                                 body='Leaving at 7:45 AM on weekdays, two seats available. Sharing Salik and fuel.')
        ForumPost.objects.create(community=c, unit=sara_unit, author=sara, tag='Lost & found',
                                 title='Found a kid\'s scooter at the pool deck',
                                 body='Pink scooter left near the kids\' pool on Friday. Handed to security at the Main Gate.')
        for (user, unit), (title, price, cat) in zip(others, [('IKEA 3-seater sofa', 900, 'Furniture'),
                                                              ('Peloton bike (1 year old)', 3800, 'Fitness'),
                                                              ('Kids\' bicycle 20 inch', 250, 'Kids'),
                                                              ('Dyson V11 vacuum', 1100, 'Appliances')]):
            Classified.objects.create(community=c, unit=unit, seller=user, title=title, price=price, currency=cur,
                                      category=cat, description=f'{title}. Pickup from {unit.label}.')

        mover = others[-1]
        MoveRequest.objects.create(unit=mover[1], user=mover[0], move_type='move_in', move_date=today + timedelta(days=6),
                                   moving_company='Dubai Movers LLC', service_lift=True,
                                   notes='Saturday morning, one truck. Ejari attached.')
        Incident.objects.create(community=c, reported_by=guard2, title='Unregistered vehicle in visitor parking',
                                description='Vehicle without visitor pass parked overnight in visitor bay V-04. Owner contacted.',
                                category='Security', severity='low', location='Visitor parking', status='investigating')
