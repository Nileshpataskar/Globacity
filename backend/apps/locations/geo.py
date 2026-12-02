"""Every country and city, from a bundled open-data file (see ``build_geo_data``).

Platform admins pick a country and type a city when adding a community; the matching ``Country`` / ``City`` rows are
created on first use, so nobody has to maintain a list of cities. Country settings that need a decision (tax rate,
payment gateway, emergency numbers) start empty and are edited per country later.
"""

import gzip
import json
import unicodedata
from functools import lru_cache
from pathlib import Path

from django.db import transaction
from rest_framework.exceptions import ValidationError

DATA_FILE = Path(__file__).parent / 'data' / 'geo.json.gz'

# ISO-4217 minor units that differ from 2.
_DECIMALS = {**dict.fromkeys(['BHD', 'IQD', 'JOD', 'KWD', 'LYD', 'OMR', 'TND'], 3),
             **dict.fromkeys(['BIF', 'CLP', 'DJF', 'GNF', 'ISK', 'JPY', 'KMF', 'KRW', 'PYG', 'RWF', 'UGX', 'VND',
                              'VUV', 'XAF', 'XOF', 'XPF'], 0)}
_SYMBOLS = {'AED': 'د.إ', 'INR': '₹', 'USD': '$', 'EUR': '€', 'GBP': '£', 'SAR': '﷼', 'JPY': '¥', 'CNY': '¥'}
_APP_LANGUAGES = ('en', 'ar')


def fold(text):
    """Lower-case without accents, so "tarif" finds "Ţarīf"."""
    return ''.join(ch for ch in unicodedata.normalize('NFKD', text.casefold()) if not unicodedata.combining(ch))


@lru_cache(maxsize=1)
def _data():
    with gzip.open(DATA_FILE, 'rt', encoding='utf-8') as f:
        data = json.load(f)
    # [name, iso2, population, timezone, folded name]
    data['cities'] = [(*row, fold(row[0])) for row in data['cities']]
    return data


def flag(iso2):
    return ''.join(chr(0x1F1E6 + ord(ch) - ord('A')) for ch in iso2.upper())


def countries():
    """[{iso2, name, flag, phone_code, currency}] sorted by name."""
    return sorted(({'iso2': iso, 'name': c['name'], 'flag': flag(iso), 'phone_code': c['phone'],
                    'currency': c['currency']} for iso, c in _data()['countries'].items()), key=lambda c: c['name'])


def country_info(iso2):
    return _data()['countries'].get((iso2 or '').upper())


def search_cities(iso2, query='', limit=20):
    """Cities of a country, biggest first; names starting with ``query`` before names containing it."""
    iso2, q = (iso2 or '').upper(), fold(query.strip())
    starts, contains = [], []
    for name, cc, population, tz, folded in _data()['cities']:
        if cc != iso2:
            continue
        if not q or folded.startswith(q):
            starts.append((name, population, tz))
        elif q in folded:
            contains.append((name, population, tz))
        if len(starts) >= limit:
            break
    return [{'name': n, 'population': p, 'timezone': tz} for n, p, tz in (starts + contains)[:limit]]


def city_timezone(iso2, name):
    target = fold(name.strip())
    for city_name, cc, _, tz, folded in _data()['cities']:
        if cc == iso2 and folded == target:
            return tz, city_name
    return None, None


@transaction.atomic
def ensure_country(iso2):
    """The ``Country`` row for ``iso2``, created from the bundled data the first time it is used."""
    from .models import Country, Currency

    iso2 = (iso2 or '').upper()
    existing = Country.objects.filter(iso2=iso2).first()
    if existing:
        return existing
    info = country_info(iso2)
    if info is None:
        raise ValidationError({'country_code': f'Unknown country code "{iso2}".'})
    currency, _ = Currency.objects.get_or_create(code=info['currency'], defaults={
        'name': info['currency_name'][:64], 'symbol': _SYMBOLS.get(info['currency'], info['currency']),
        'decimal_places': _DECIMALS.get(info['currency'], 2)})
    languages = [lang for lang in _APP_LANGUAGES if lang in info['languages']] or ['en']
    if 'en' not in languages:
        languages.append('en')
    return Country.objects.create(
        name=info['name'], iso2=iso2, phone_code=info['phone'], phone_number_length=info['length'], currency=currency,
        timezone=info['timezone'], default_language='en', supported_languages=languages)


@transaction.atomic
def ensure_city(country, name):
    """The ``City`` row for ``name`` in ``country`` (matched without case / accents), created on first use."""
    from .models import City

    name = ' '.join((name or '').split())
    if not name:
        raise ValidationError({'city_name': 'Enter a city.'})
    target = fold(name)
    for city in City.objects.filter(country=country):
        if fold(city.name) == target:
            if not city.is_active:
                city.is_active = True
                city.save(update_fields=['is_active'])
            return city
    tz, official = city_timezone(country.iso2, name)
    return City.objects.create(country=country, name=(official or name)[:100],
                               timezone='' if tz in (None, country.timezone) else tz)
