from apps.accounts.models import User
from apps.communities.models import Community
from apps.core.tests import API, Base
from apps.locations import geo
from apps.locations.models import City, Country


class GeoTests(Base):
    """Any country / city can be used for a community; rows are created on first use."""

    def setUp(self):
        super().setUp()
        self.client.force_authenticate(User.objects.create_user(phone='+971500009999', password='x' * 12, is_staff=True))

    def test_search_ignores_case_and_accents(self):
        self.assertEqual(geo.search_cities('ae', 'DUB')[0]['name'], 'Dubai')
        self.assertIn('Ţarīf Kalbā', [c['name'] for c in geo.search_cities('AE', 'tarif')])
        self.assertEqual(geo.search_cities('ZZ', 'x'), [])

    def test_lists_need_platform_admin(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(f'{API}/platform/geo/countries/').status_code, 401)

    def test_new_country_and_city_created_once(self):
        self.assertFalse(Country.objects.filter(iso2='KE').exists())
        r = self.client.post(f'{API}/platform/communities/', {'name': 'Nairobi Heights', 'country_code': 'ke',
                                                              'city_name': ' nairobi '}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data['city_name'], r.data['country'], r.data['currency']), ('Nairobi', 'KE', 'KES'))
        kenya = Country.objects.get(iso2='KE')
        self.assertEqual((kenya.phone_code, kenya.timezone), ('+254', 'Africa/Nairobi'))
        r = self.client.post(f'{API}/platform/communities/', {'name': 'Nairobi Gardens', 'country_code': 'KE',
                                                              'city_name': 'NAIROBI'}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(City.objects.filter(country=kenya).count(), 1)

    def test_needs_both_and_a_real_country(self):
        r = self.client.post(f'{API}/platform/communities/', {'name': 'X', 'country_code': 'AE'}, format='json')
        self.assertEqual(r.status_code, 400)
        r = self.client.post(f'{API}/platform/communities/', {'name': 'X', 'country_code': 'ZZ', 'city_name': 'Y'},
                             format='json')
        self.assertIn('country_code', r.data)

    def test_existing_city_id_still_works(self):
        city = self.palm.city
        r = self.client.post(f'{API}/platform/communities/', {'name': 'By id', 'city': str(city.pk)}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(Community.objects.get(pk=r.data['id']).city, city)
