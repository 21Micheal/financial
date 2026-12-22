"""
bua/views_report.py

Phase 8 Business Unit Administration Report API endpoint supporting:
  - Preview / JSON (`?export=json`, default)
  - PDF export (`?export=pdf`)
  - Excel OOXML export (`?export=xlsx`)
"""
from __future__ import annotations

from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .permissions import CanViewBUADashboard
from .services_report import (
    build_bua_report_payload,
    render_bua_report_pdf,
    render_bua_report_xlsx,
)


class BusinessUnitReportView(APIView):
    """Generate authorized Business Unit Administration report (JSON Preview, PDF, or XLSX)."""

    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request):
        export_fmt = (request.query_params.get("export") or "json").strip().lower()
        if export_fmt not in {"json", "pdf", "xlsx"}:
            return Response({"detail": "Unsupported export format. Use json, pdf, or xlsx."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            payload = build_bua_report_payload(
                user=request.user,
                organization_id=request.query_params.get("organization_id"),
                scope_type=request.query_params.get("scope_type", "DOMAIN"),
                group_id=request.query_params.get("group_id"),
                business_unit_id=request.query_params.get("business_unit_id"),
                group_type=(request.query_params.get("group_type") or "").strip().upper(),
                status_filter=(request.query_params.get("status") or "").strip().upper(),
                request=request,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

        stamp = timezone.now().strftime("%Y%m%d-%H%M%S")
        org_code = payload["organization"]["code"].lower()

        if export_fmt == "pdf":
            pdf_bytes = render_bua_report_pdf(payload)
            resp = HttpResponse(pdf_bytes, content_type="application/pdf")
            resp["Content-Disposition"] = f'attachment; filename="bua-report-{org_code}-{stamp}.pdf"'
            return resp

        if export_fmt == "xlsx":
            xlsx_bytes = render_bua_report_xlsx(payload)
            resp = HttpResponse(
                xlsx_bytes,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            resp["Content-Disposition"] = f'attachment; filename="bua-report-{org_code}-{stamp}.xlsx"'
            return resp

        return Response(payload)
