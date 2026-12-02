from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import permissions, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import IsPlatformAdmin

from . import geo
from .models import City, Country, Currency
from .serializers import CitySerializer, CountrySerializer, CurrencySerializer, PublicCountrySerializer


class PublicCountryViewSet(viewsets.ReadOnlyModelViewSet):
    """Active countries for the app's country picker (no login needed)."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    serializer_class = PublicCountrySerializer
    queryset = Country.objects.filter(is_active=True).select_related('currency')
    pagination_class = None


class CurrencyAdminViewSet(viewsets.ModelViewSet):
    permission_classes = [IsPlatformAdmin]
    serializer_class = CurrencySerializer
    queryset = Currency.objects.all()
    search_fields = ['code', 'name']


class CountryAdminViewSet(viewsets.ModelViewSet):
    permission_classes = [IsPlatformAdmin]
    serializer_class = CountrySerializer
    queryset = Country.objects.select_related('currency')
    search_fields = ['name', 'iso2']
    filterset_fields = ['is_active', 'currency']


class CityAdminViewSet(viewsets.ModelViewSet):
    permission_classes = [IsPlatformAdmin]
    serializer_class = CitySerializer
    queryset = City.objects.select_related('country')
    search_fields = ['name', 'state']
    filterset_fields = ['country', 'is_active']


@extend_schema(tags=['Platform'])
class GeoCountriesView(APIView):
    """Every country (for the "Add community" form). ``configured`` = already used by a community."""

    permission_classes = [IsPlatformAdmin]

    def get(self, request):
        used = set(Country.objects.values_list('iso2', flat=True))
        return Response([{**c, 'configured': c['iso2'] in used} for c in geo.countries()])


@extend_schema(tags=['Platform'], parameters=[
    OpenApiParameter('country', str, required=True, description='ISO-2 code, e.g. AE'),
    OpenApiParameter('search', str, description='Start of the city name'),
])
class GeoCitiesView(APIView):
    """Cities of a country, biggest first, matching what was typed (accents and case ignored)."""

    permission_classes = [IsPlatformAdmin]

    def get(self, request):
        p = request.query_params
        return Response(geo.search_cities(p.get('country', ''), p.get('search', ''), limit=20))
