"""
bua/views_identity.py

Phase 6 Extension (Stage 1) API Views:
  - Dedicated Business Unit Group Renaming
  - Business Unit Name (BUN) & Business Unit Address Setup
  - Reusable Domain-scoped Address, Payment Terms Group & Payment Method Master Data
"""
from __future__ import annotations

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import (
    AddressDesignation,
    AddressRecord,
    BusinessUnit,
    BusinessUnitGroup,
    PaymentMethod,
    PaymentTermsGroup,
)
from .permissions import (
    CanAdministerBUA,
    CanViewBUADashboard,
    scope_business_units_for_user,
    scope_domains_for_user,
    scope_groups_for_user,
    user_capability_map,
)
from .serializers import (
    AddressRecordInputSerializer,
    AddressRecordSerializer,
    BusinessUnitGroupNodeSerializer,
    BusinessUnitGroupRenameSerializer,
    BusinessUnitNameAndAddressesPayloadSerializer,
    PaymentMethodInputSerializer,
    PaymentMethodSerializer,
    PaymentTermsGroupInputSerializer,
    PaymentTermsGroupSerializer,
    serialize_bu_name_and_addresses,
)
from .services import ConflictError
from .services_identity import (
    rename_business_unit_group,
    save_address_record,
    save_payment_method,
    save_payment_terms_group,
    update_business_unit_name_and_addresses,
)
from .views import _resolve_target_domain, _validation_error_payload


class BusinessUnitGroupRenameView(APIView):
    """Dedicated Amend Business Unit Group Name endpoint preserving PK and relationships."""

    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, group_id):
        group = scope_groups_for_user(request.user).filter(id=group_id).first()
        if group is None:
            if BusinessUnitGroup.objects.filter(id=group_id).exists():
                return Response(
                    {"detail": "Cannot rename Business Unit Groups outside your organization."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            return Response({"detail": "Business unit group not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = BusinessUnitGroupRenameSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            renamed = rename_business_unit_group(
                group=group,
                new_name=data["new_name"],
                actor=request.user,
                comment=data.get("comment", ""),
                request=request,
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        count = BusinessUnit.objects.filter(group=renamed).count()
        ctx = {
            "group_bu_totals": {renamed.id: count},
            "units_by_group": {},
            "capabilities": user_capability_map(request.user),
        }
        return Response(BusinessUnitGroupNodeSerializer(renamed, context=ctx).data)


class BusinessUnitNameAndAddressesView(APIView):
    """Retrieve or update Business Unit Name (BUN) and Address Designations."""

    def get_permissions(self):
        return [IsAuthenticated(), CanViewBUADashboard() if self.request.method == "GET" else CanAdministerBUA()]

    def _identity_payload(self, bu: BusinessUnit) -> dict:
        addresses = AddressRecord.objects.filter(domain=bu.domain, is_active=True).order_by("address_code")
        pay_terms = PaymentTermsGroup.objects.filter(domain=bu.domain, is_active=True).order_by("code")
        pay_methods = PaymentMethod.objects.filter(domain=bu.domain, is_active=True).order_by("code")
        return {
            **serialize_bu_name_and_addresses(bu),
            "reference_options": {
                "addresses": AddressRecordSerializer(addresses, many=True).data,
                "payment_terms_groups": PaymentTermsGroupSerializer(pay_terms, many=True).data,
                "payment_methods": PaymentMethodSerializer(pay_methods, many=True).data,
                "address_designations": [{"value": k, "label": v} for k, v in AddressDesignation.choices],
            },
        }

    def get(self, request, bu_id):
        bu = scope_business_units_for_user(request.user).filter(id=bu_id).first()
        if bu is None:
            if BusinessUnit.objects.filter(id=bu_id).exists():
                return Response({"detail": "Not authorized to access this business unit."}, status=status.HTTP_403_FORBIDDEN)
            return Response({"detail": "Business unit not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(self._identity_payload(bu))

    def patch(self, request, bu_id):
        bu = scope_business_units_for_user(request.user).filter(id=bu_id).first()
        if bu is None:
            if BusinessUnit.objects.filter(id=bu_id).exists():
                return Response({"detail": "Not authorized to configure this business unit."}, status=status.HTTP_403_FORBIDDEN)
            return Response({"detail": "Business unit not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = BusinessUnitNameAndAddressesPayloadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            updated_bu, _ = update_business_unit_name_and_addresses(
                bu=bu,
                actor=request.user,
                bun_data=data.get("bun"),
                address_links=data.get("address_links"),
                comment=data.get("comment", ""),
                request=request,
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        return Response(self._identity_payload(updated_bu))

    def put(self, request, bu_id):
        return self.patch(request, bu_id)


class AddressRecordListCreateView(APIView):
    """Domain-scoped reusable Master Address administration."""

    def get_permissions(self):
        return [IsAuthenticated(), CanViewBUADashboard() if self.request.method == "GET" else CanAdministerBUA()]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"results": []})

        qs = AddressRecord.objects.filter(domain=domain)
        if request.query_params.get("include_inactive") not in ("1", "true"):
            qs = qs.filter(is_active=True)
        search = (request.query_params.get("search") or "").strip()
        if search:
            qs = qs.filter(
                Q(address_code__icontains=search)
                | Q(description__icontains=search)
                | Q(city__icontains=search)
                | Q(contact_name__icontains=search)
            )
        return Response({"results": AddressRecordSerializer(qs.order_by("address_code"), many=True).data})

    def post(self, request):
        serializer = AddressRecordInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        org_id = data.pop("organization_id", None)
        comment = data.pop("comment", "")

        try:
            domain = _resolve_target_domain(request, explicit_org_id=org_id)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"detail": "Organization Domain not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            addr = save_address_record(
                domain=domain,
                actor=request.user,
                data=data,
                comment=comment,
                request=request,
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        return Response(AddressRecordSerializer(addr).data, status=status.HTTP_201_CREATED)


class AddressRecordDetailView(APIView):
    """Retrieve or amend an AddressRecord inside the administrator's authorized Domain."""

    def get_permissions(self):
        return [IsAuthenticated(), CanViewBUADashboard() if self.request.method == "GET" else CanAdministerBUA()]

    def _get_scoped_address(self, request, addr_id):
        addr = AddressRecord.objects.select_related("domain", "domain__organization").filter(id=addr_id).first()
        if addr is None:
            return None, Response({"detail": "Address record not found."}, status=status.HTTP_404_NOT_FOUND)
        if not scope_domains_for_user(request.user).filter(id=addr.domain_id).exists():
            return None, Response(
                {"detail": "Cannot access address records outside your organization."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return addr, None

    def get(self, request, addr_id):
        addr, err = self._get_scoped_address(request, addr_id)
        if err is not None:
            return err
        return Response(AddressRecordSerializer(addr).data)

    def patch(self, request, addr_id):
        addr, err = self._get_scoped_address(request, addr_id)
        if err is not None:
            return err

        serializer = AddressRecordInputSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        data.pop("organization_id", None)
        comment = data.pop("comment", "")

        try:
            updated = save_address_record(
                domain=addr.domain,
                actor=request.user,
                instance=addr,
                data=data,
                comment=comment,
                request=request,
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        return Response(AddressRecordSerializer(updated).data)


class PaymentTermsGroupListCreateView(APIView):
    """List or create Domain-scoped Payment Terms Groups."""

    def get_permissions(self):
        return [IsAuthenticated(), CanViewBUADashboard() if self.request.method == "GET" else CanAdministerBUA()]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"results": []})
        qs = PaymentTermsGroup.objects.filter(domain=domain)
        if request.query_params.get("include_inactive") not in ("1", "true"):
            qs = qs.filter(is_active=True)
        return Response({"results": PaymentTermsGroupSerializer(qs.order_by("code"), many=True).data})

    def post(self, request):
        serializer = PaymentTermsGroupInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        org_id = data.pop("organization_id", None)
        comment = data.pop("comment", "")

        try:
            domain = _resolve_target_domain(request, explicit_org_id=org_id)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"detail": "Organization Domain not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            ptg = save_payment_terms_group(
                domain=domain, actor=request.user, data=data, comment=comment, request=request
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        return Response(PaymentTermsGroupSerializer(ptg).data, status=status.HTTP_201_CREATED)


class PaymentTermsGroupDetailView(APIView):
    """Retrieve or amend a Domain-scoped Payment Terms Group."""

    def get_permissions(self):
        return [IsAuthenticated(), CanViewBUADashboard() if self.request.method == "GET" else CanAdministerBUA()]

    def patch(self, request, ptg_id):
        ptg = PaymentTermsGroup.objects.select_related("domain").filter(id=ptg_id).first()
        if ptg is None:
            return Response({"detail": "Payment Terms Group not found."}, status=status.HTTP_404_NOT_FOUND)
        if not scope_domains_for_user(request.user).filter(id=ptg.domain_id).exists():
            return Response(
                {"detail": "Cannot access master data outside your organization."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = PaymentTermsGroupInputSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        data.pop("organization_id", None)
        comment = data.pop("comment", "")

        try:
            updated = save_payment_terms_group(
                domain=ptg.domain, actor=request.user, instance=ptg, data=data, comment=comment, request=request
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        return Response(PaymentTermsGroupSerializer(updated).data)


class PaymentMethodListCreateView(APIView):
    """List or create Domain-scoped Payment / Receipt Methods."""

    def get_permissions(self):
        return [IsAuthenticated(), CanViewBUADashboard() if self.request.method == "GET" else CanAdministerBUA()]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"results": []})
        qs = PaymentMethod.objects.filter(domain=domain)
        if request.query_params.get("include_inactive") not in ("1", "true"):
            qs = qs.filter(is_active=True)
        return Response({"results": PaymentMethodSerializer(qs.order_by("code"), many=True).data})

    def post(self, request):
        serializer = PaymentMethodInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        org_id = data.pop("organization_id", None)
        comment = data.pop("comment", "")

        try:
            domain = _resolve_target_domain(request, explicit_org_id=org_id)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"detail": "Organization Domain not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            pm = save_payment_method(
                domain=domain, actor=request.user, data=data, comment=comment, request=request
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        return Response(PaymentMethodSerializer(pm).data, status=status.HTTP_201_CREATED)


class PaymentMethodDetailView(APIView):
    """Retrieve or amend a Domain-scoped Payment / Receipt Method."""

    def get_permissions(self):
        return [IsAuthenticated(), CanViewBUADashboard() if self.request.method == "GET" else CanAdministerBUA()]

    def patch(self, request, pm_id):
        pm = PaymentMethod.objects.select_related("domain").filter(id=pm_id).first()
        if pm is None:
            return Response({"detail": "Payment Method not found."}, status=status.HTTP_404_NOT_FOUND)
        if not scope_domains_for_user(request.user).filter(id=pm.domain_id).exists():
            return Response(
                {"detail": "Cannot access master data outside your organization."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = PaymentMethodInputSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        data.pop("organization_id", None)
        comment = data.pop("comment", "")

        try:
            updated = save_payment_method(
                domain=pm.domain, actor=request.user, instance=pm, data=data, comment=comment, request=request
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        return Response(PaymentMethodSerializer(updated).data)
