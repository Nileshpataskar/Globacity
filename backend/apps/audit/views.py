import csv
import hashlib
import hmac
import io

from django.conf import settings
from django.db.models import Q
from django.http import HttpResponse
from django.utils.dateparse import parse_date
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from apps.accounts.security import client_ip, enforce_admin_2fa
from apps.core.permissions import community_ids_for, is_platform_admin
from apps.core.scoping import parse_uuid

from .models import AuditLog
from .services import record, verify_chain

AUDIT_ROLES = ('admin', 'auditor')


class CanReadAuditLog(BasePermission):
    message = 'Community admin or auditor access required.'

    def has_permission(self, request, view):
        ids = community_ids_for(request.user, AUDIT_ROLES)
        if not (ids is None or ids):
            return False
        enforce_admin_2fa(request)
        return True


class AuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = ['id', 'created_at', 'actor_id', 'actor_label', 'actor_roles', 'community_id', 'action', 'method',
                  'path', 'object_type', 'object_id', 'status_code', 'ip_address', 'user_agent', 'details', 'hash']


FILTERS = [OpenApiParameter(n, str, required=False) for n in
           ('community', 'action', 'actor', 'object_type', 'date_from', 'date_to', 'search')]


@extend_schema(tags=['Manage · Audit log'], parameters=FILTERS)
class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    """Who did what, in which role, from which IP address and when. Read-only; entries can't be changed."""

    serializer_class = AuditLogSerializer
    permission_classes = [IsAuthenticated, CanReadAuditLog]
    filter_backends = []
    #: ``?ordering=`` values the dashboard may sort by (prefix ``-`` for newest / highest first).
    ORDERING_FIELDS = ('created_at', 'actor_label', 'action', 'object_type', 'status_code', 'ip_address')

    def get_queryset(self):
        qs = AuditLog.objects.all()
        if getattr(self, 'swagger_fake_view', False):
            return qs.none()
        ids = community_ids_for(self.request.user, AUDIT_ROLES)
        if ids is not None:
            qs = qs.filter(community_id__in=ids)
        p = self.request.query_params
        if p.get('community'):
            qs = qs.filter(community_id=parse_uuid(p['community'], 'community'))
        if p.get('action'):
            qs = qs.filter(action=p['action'])
        if p.get('object_type'):
            qs = qs.filter(object_type__icontains=p['object_type'])
        if p.get('actor'):
            qs = qs.filter(actor_id=parse_uuid(p['actor'], 'actor'))
        if p.get('search'):
            term = p['search']
            qs = qs.filter(Q(actor_label__icontains=term) | Q(path__icontains=term) | Q(object_type__icontains=term))
        if p.get('date_from') and parse_date(p['date_from']):
            qs = qs.filter(created_at__date__gte=parse_date(p['date_from']))
        if p.get('date_to') and parse_date(p['date_to']):
            qs = qs.filter(created_at__date__lte=parse_date(p['date_to']))
        order = p.get('ordering', '')
        if order.lstrip('-') in self.ORDERING_FIELDS:
            qs = qs.order_by(order, '-id')
        return qs

    @extend_schema(responses={(200, 'text/csv'): bytes})
    @action(detail=False, methods=['get'])
    def export(self, request):
        """CSV export for auditors. Headers ``X-Content-SHA256`` (checksum) and ``X-Signature`` (HMAC-SHA256 with
        the server key) prove the file was not changed after it was produced."""
        qs = self.get_queryset().order_by('id')[:100000]
        buf = io.StringIO()
        w = csv.writer(buf)
        cols = ['id', 'created_at', 'actor_label', 'actor_roles', 'community_id', 'action', 'method', 'path',
                'object_type', 'object_id', 'status_code', 'ip_address', 'hash']
        w.writerow(cols)
        for row in qs:
            w.writerow([getattr(row, c) for c in cols])
        content = buf.getvalue().encode()
        digest = hashlib.sha256(content).hexdigest()
        signature = hmac.new(settings.SECRET_KEY.encode(), content, hashlib.sha256).hexdigest()
        record(action='export', user=request.user, object_type='manage/audit-logs', ip=client_ip(request),
               method='GET', path=request.path, status_code=200,
               details={'rows': qs.count(), 'sha256': digest, 'filters': dict(request.query_params)})
        resp = HttpResponse(content, content_type='text/csv')
        resp['Content-Disposition'] = 'attachment; filename="audit-log.csv"'
        resp['X-Content-SHA256'] = digest
        resp['X-Signature'] = signature
        resp['Access-Control-Expose-Headers'] = 'X-Content-SHA256, X-Signature, Content-Disposition'
        return resp

    @extend_schema(responses=inline_serializer('AuditVerify', {'ok': serializers.BooleanField(),
                                                               'checked': serializers.IntegerField(),
                                                               'broken_at': serializers.IntegerField(allow_null=True)}))
    @action(detail=False, methods=['get'])
    def verify(self, request):
        """Platform admins: recompute the hash chain to prove no entry was changed or removed."""
        if not is_platform_admin(request.user):
            raise PermissionDenied('Platform administrator access required.')
        checked, broken = verify_chain()
        return Response({'ok': broken is None, 'checked': checked, 'broken_at': broken})
