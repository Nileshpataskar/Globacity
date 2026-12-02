"""Rebuilds ``apps/locations/data/geo.json.gz``: every country and every city with 15,000+ people.

Sources (offline, open data): GeoNames via ``geonamescache``, phone formats via ``phonenumbers``. They are needed only
to rebuild the file, not to run the server:

    pip install geonamescache phonenumbers && python manage.py build_geo_data
"""

import gzip
import json
from collections import Counter

from django.core.management.base import BaseCommand, CommandError

from apps.locations.geo import DATA_FILE


class Command(BaseCommand):
    help = 'Rebuild the bundled country / city list (needs geonamescache and phonenumbers installed).'

    def handle(self, *args, **options):
        try:
            import geonamescache
            import phonenumbers
        except ImportError as e:
            raise CommandError('Install the sources first: pip install geonamescache phonenumbers') from e

        gc = geonamescache.GeonamesCache()
        cities = list(gc.get_cities().values())
        tz_votes = {}
        for c in cities:
            tz_votes.setdefault(c['countrycode'], Counter())[c['timezone']] += c['population']

        countries = {}
        for iso, c in gc.get_countries().items():
            if not c.get('phone') or not c.get('currencycode'):
                continue  # Antarctica and a few territories without a phone code or currency
            phone = '+' + c['phone'].split(' and ')[0].split(',')[0].lstrip('+').replace('-', '')
            length = 9
            example = phonenumbers.example_number_for_type(iso, phonenumbers.PhoneNumberType.MOBILE)
            if example is not None:
                length = len(str(example.national_number))
            capital_tz = next((x['timezone'] for x in cities if x['countrycode'] == iso and x['name'] == c['capital']), None)
            votes = tz_votes.get(iso)
            countries[iso] = {
                'name': c['name'],
                'phone': phone,
                'length': length,
                'currency': c['currencycode'],
                'currency_name': c.get('currencyname') or c['currencycode'],
                'timezone': capital_tz or (votes.most_common(1)[0][0] if votes else 'UTC'),
                'languages': [lang.split('-')[0] for lang in (c.get('languages') or '').split(',') if lang],
            }

        rows = sorted(([c['name'], c['countrycode'], c['population'], c['timezone']]
                       for c in cities if c['countrycode'] in countries), key=lambda r: -r[2])
        data = {'source': 'GeoNames (CC BY 4.0) via geonamescache; phone formats via phonenumbers',
                'countries': countries, 'cities': rows}
        with gzip.open(DATA_FILE, 'wt', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
        self.stdout.write(self.style.SUCCESS(f'{len(countries)} countries, {len(rows)} cities -> {DATA_FILE}'))
