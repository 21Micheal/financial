"""
ledger/views.py & Central ERP Function Registry API Views

Endpoints:
  - GET /api/v1/erp/functions/                    -> Central ERP Function Registry (permission-filtered + searchable)
  - GET /api/v1/ledger/books/                     -> List Ledger Books (A-K) for selected Business Unit
  - POST /api/v1/ledger/books/create-budget/      -> Guided 5-step Budget Ledger B-K creation
  - GET / PATCH /api/v1/ledger/books/<book_id>/   -> Ledger details, amend name/desc, Active/Inactive transition
  - GET / POST /api/v1/ledger/budget-labels/      -> List or Create Budget Labels
  - PATCH /api/v1/ledger/budget-labels/<label_id>/ -> Amend Budget Label
  - GET / PUT / PATCH /api/v1/ledger/setup/       -> BU-wide & per-ledger Ledger Setup configuration
  - GET / PUT /api/v1/ledger/assignments/<bu_id>/ -> Business Unit Budget Ledger Assignments
  - GET / POST /api/v1/ledger/report-models/      -> Domain Report Models
  - PATCH /api/v1/ledger/report-models/<id>/      -> Amend Report Model
  - POST /api/v1/ledger/business-units/<bu_id>/report-models/ -> Attach/Enable/Disable/Default Report Model on BU
  - GET / POST /api/v1/ledger/filter-dictionary/<bu_id>/regenerate/ -> Conditional PK1 Regeneration
  - GET /api/v1/ledger/audit-logs/                -> Immutable Ledger Administration Audit History
"""
from __future__ import annotations

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from bua.models import AuditEntityType, BUAAuditLog
from bua.permissions import CanAdministerBUA, CanViewBUAAudit, CanViewBUADashboard, scope_business_units_for_user
from bua.serializers import BUAAuditLogSerializer
from bua.services import ConflictError
from financial_system.function_registry import list_authorized_functions, resolve_function_lookup

from .models import (
    BUDGET_ONLY_CODES,
    BudgetLabel,
    LedgerBook,
    LedgerBookStatus,
    PeriodRestrictionMode,
    PostingControlMode,
    ReportModel,
    ReportModelCategory,
    ReportingVisibility,
)
from .readiness import compute_bu_setup_readiness
from .services import (
    amend_ledger_book,
    create_budget_ledger_guided,
    get_bu_ledger_assignments,
    get_filter_dictionary_state,
    get_ledger_book_detail,
    get_ledger_setup_bundle,
    list_budget_labels,
    list_ledger_books,
    list_report_models_context,
    regenerate_filter_dictionary,
    resolve_authorized_bu,
    resolve_authorized_domain,
    save_budget_label,
    save_ledger_setup,
    save_report_model,
    set_bu_report_model_attachment,
    update_bu_ledger_assignments,
)


def _err_payload(exc: ValidationError) -> dict:
    if hasattr(exc, "message_dict"):
        first = next(iter(exc.message_dict.values()))
        detail = first[0] if isinstance(first, list) and first else str(exc)
        return {"detail": detail, "errors": exc.message_dict}
    if hasattr(exc, "messages"):
        return {"detail": " ".join(str(m) for m in exc.messages)}
    return {"detail": str(exc)}


# ── Serializers ──────────────────────────────────────────────────────────────


class GuidedBudgetLedgerCreateSerializer(serializers.Serializer):
    business_unit_id = serializers.UUIDField()
    ledger_code = serializers.CharField(max_length=1)
    ledger_name = serializers.CharField(max_length=120)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    label_code = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    label_name = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    label_description = serializers.CharField(required=False, allow_blank=True, default="")
    setup_overrides = serializers.DictField(required=False, allow_null=True)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class LedgerBookAmendSerializer(serializers.Serializer):
    ledger_code = serializers.CharField(max_length=1, required=False)
    ledger_name = serializers.CharField(max_length=120, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    status = serializers.ChoiceField(choices=LedgerBookStatus.choices, required=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class BudgetLabelSaveSerializer(serializers.Serializer):
    business_unit_id = serializers.UUIDField(required=False)
    ledger_book_id = serializers.UUIDField()
    label_code = serializers.CharField(max_length=20)
    label_name = serializers.CharField(max_length=100)
    description = serializers.CharField(required=False, allow_blank=True, default="")


class LedgerSetupSaveSerializer(serializers.Serializer):
    business_unit_id = serializers.UUIDField()
    ledger_book_id = serializers.UUIDField(required=False, allow_null=True)
    clear_override = serializers.BooleanField(default=False)
    posting_control = serializers.ChoiceField(choices=PostingControlMode.choices, required=False)
    journal_numbering_prefix = serializers.CharField(max_length=16, required=False, allow_blank=True)
    allow_provisional_postings = serializers.BooleanField(required=False)
    require_balanced_journals = serializers.BooleanField(required=False)
    period_restriction_mode = serializers.ChoiceField(choices=PeriodRestrictionMode.choices, required=False)
    min_open_period = serializers.IntegerField(min_value=1, max_value=999, required=False, allow_null=True)
    max_open_period = serializers.IntegerField(min_value=1, max_value=999, required=False, allow_null=True)
    enforce_budget_check = serializers.BooleanField(required=False)
    allow_manual_journals = serializers.BooleanField(required=False)
    allow_import_postings = serializers.BooleanField(required=False)
    require_reference = serializers.BooleanField(required=False)
    require_description = serializers.BooleanField(required=False)
    reporting_visibility = serializers.ChoiceField(choices=ReportingVisibility.choices, required=False)
    custom_rules_json = serializers.DictField(required=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class LedgerAssignmentsSaveSerializer(serializers.Serializer):
    primary_budget_ledger = serializers.CharField(max_length=36, required=False, allow_blank=True, default="")
    purchase_commitment_ledger = serializers.CharField(max_length=36, required=False, allow_blank=True, default="")
    expected_revenue_ledger = serializers.CharField(max_length=36, required=False, allow_blank=True, default="")
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class ReportModelSaveSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    code = serializers.CharField(max_length=24, required=False)
    name = serializers.CharField(max_length=120, required=False)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    report_category = serializers.ChoiceField(choices=ReportModelCategory.choices, required=False)
    definition_json = serializers.DictField(required=False)
    is_active = serializers.BooleanField(required=False)


class BUReportModelAttachmentSerializer(serializers.Serializer):
    report_model_id = serializers.UUIDField()
    attach = serializers.BooleanField(default=True)
    is_enabled = serializers.BooleanField(default=True)
    is_default = serializers.BooleanField(default=False)


# ── Views ────────────────────────────────────────────────────────────────────


class ERPFunctionRegistryView(APIView):
    """Central ERP Function Registry endpoint supporting permission-filtered lookup & future search."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        q = request.query_params.get("q", "")
        module = request.query_params.get("module", "")
        lookup = request.query_params.get("lookup", "")
        if lookup:
            matched = resolve_function_lookup(request.user, lookup)
            if matched is None:
                return Response({"detail": f"No accessible ERP function matched '{lookup}'."}, status=status.HTTP_404_NOT_FOUND)
            return Response(matched)
        return Response({"results": list_authorized_functions(request.user, query=q, module=module)})


class LedgerBookListView(APIView):
    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request):
        bu_id = request.query_params.get("business_unit_id")
        if not bu_id:
            # Return accessible BUs summary to help UI business unit selector
            bus = list(scope_business_units_for_user(request.user).order_by("code"))
            return Response(
                {
                    "business_units": [
                        {
                            "id": str(u.id),
                            "code": u.code,
                            "name": u.name,
                            "group_code": u.group.code,
                            "group_type": u.group.group_type,
                            "status": u.connection_status,
                        }
                        for u in bus
                    ],
                    "results": [],
                    "available_budget_codes": list(BUDGET_ONLY_CODES),
                }
            )
        try:
            bu = resolve_authorized_bu(request.user, bu_id)
            return Response(
                list_ledger_books(
                    bu=bu,
                    user=request.user,
                    search=request.query_params.get("search", ""),
                    ledger_type=request.query_params.get("ledger_type", "").upper(),
                    status_filter=request.query_params.get("status", "").upper(),
                )
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class LedgerBookCreateBudgetView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request):
        serializer = GuidedBudgetLedgerCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            bu = resolve_authorized_bu(request.user, data["business_unit_id"], require_admin=True)
            book = create_budget_ledger_guided(
                bu=bu,
                ledger_code=data["ledger_code"],
                ledger_name=data["ledger_name"],
                description=data.get("description", ""),
                label_code=data.get("label_code", ""),
                label_name=data.get("label_name", ""),
                label_description=data.get("label_description", ""),
                setup_overrides=data.get("setup_overrides"),
                comment=data.get("comment", ""),
                actor=request.user,
                request=request,
            )
            return Response(get_ledger_book_detail(book=book, user=request.user), status=status.HTTP_201_CREATED)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class LedgerBookDetailView(APIView):
    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def _get_book(self, book_id):
        book = LedgerBook.objects.select_related("business_unit", "business_unit__domain", "business_unit__group").filter(id=book_id).first()
        if book is None:
            raise ValidationError({"book_id": "Ledger book not found."})
        return book

    def get(self, request, book_id):
        try:
            book = self._get_book(book_id)
            return Response(get_ledger_book_detail(book=book, user=request.user))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_404_NOT_FOUND)

    def patch(self, request, book_id):
        serializer = LedgerBookAmendSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        comment = data.pop("comment", "")
        try:
            book = self._get_book(book_id)
            updated = amend_ledger_book(book=book, data=data, comment=comment, actor=request.user, request=request)
            return Response(get_ledger_book_detail(book=updated, user=request.user))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class BudgetLabelListCreateView(APIView):
    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request):
        bu_id = request.query_params.get("business_unit_id")
        if not bu_id:
            return Response({"detail": "business_unit_id is required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            bu = resolve_authorized_bu(request.user, bu_id)
            return Response(list_budget_labels(bu=bu, user=request.user))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_400_BAD_REQUEST)

    def post(self, request):
        serializer = BudgetLabelSaveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            book = LedgerBook.objects.select_related("business_unit", "business_unit__domain").filter(
                id=data["ledger_book_id"]
            ).first()
            if book is None:
                return Response({"detail": "Selected ledger book not found."}, status=status.HTTP_404_NOT_FOUND)
            bu = resolve_authorized_bu(request.user, data.get("business_unit_id") or book.business_unit_id, require_admin=True)
            lbl = save_budget_label(
                bu=bu,
                ledger_book=book,
                label_code=data["label_code"],
                label_name=data["label_name"],
                description=data.get("description", ""),
                actor=request.user,
                request=request,
            )
            return Response(
                {
                    "id": str(lbl.id),
                    "ledger_book_id": str(lbl.ledger_book_id),
                    "ledger_code": lbl.ledger_book.ledger_code,
                    "label_code": lbl.label_code,
                    "label_name": lbl.label_name,
                    "description": lbl.description,
                },
                status=status.HTTP_201_CREATED,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class BudgetLabelDetailView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def patch(self, request, label_id):
        lbl = BudgetLabel.objects.select_related("business_unit", "business_unit__domain", "ledger_book").filter(id=label_id).first()
        if lbl is None:
            return Response({"detail": "Budget label not found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = BudgetLabelSaveSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            bu = resolve_authorized_bu(request.user, lbl.business_unit_id, require_admin=True)
            target_book = lbl.ledger_book
            if "ledger_book_id" in data:
                target_book = LedgerBook.objects.filter(id=data["ledger_book_id"]).first()
                if target_book is None:
                    return Response({"detail": "Target ledger book not found."}, status=status.HTTP_404_NOT_FOUND)
            updated = save_budget_label(
                bu=bu,
                ledger_book=target_book,
                label_code=data.get("label_code", lbl.label_code),
                label_name=data.get("label_name", lbl.label_name),
                description=data.get("description", lbl.description),
                instance=lbl,
                actor=request.user,
                request=request,
            )
            return Response(
                {
                    "id": str(updated.id),
                    "ledger_book_id": str(updated.ledger_book_id),
                    "ledger_code": updated.ledger_book.ledger_code,
                    "label_code": updated.label_code,
                    "label_name": updated.label_name,
                    "description": updated.description,
                }
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class LedgerSetupView(APIView):
    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request):
        bu_id = request.query_params.get("business_unit_id")
        if not bu_id:
            return Response({"detail": "business_unit_id is required."}, status=status.HTTP_400_BAD_REQUEST)
        book_id = request.query_params.get("ledger_book_id")
        try:
            bu = resolve_authorized_bu(request.user, bu_id)
            book = LedgerBook.objects.filter(id=book_id).first() if book_id else None
            return Response(get_ledger_setup_bundle(bu=bu, ledger_book=book, user=request.user))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_400_BAD_REQUEST)

    def put(self, request):
        return self._save(request)

    def patch(self, request):
        return self._save(request)

    def _save(self, request):
        serializer = LedgerSetupSaveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        bu_id = data.pop("business_unit_id")
        book_id = data.pop("ledger_book_id", None)
        clear_override = data.pop("clear_override", False)
        comment = data.pop("comment", "")
        try:
            bu = resolve_authorized_bu(request.user, bu_id, require_admin=True)
            book = LedgerBook.objects.filter(id=book_id).first() if book_id else None
            if book_id and book is None:
                return Response({"detail": "Ledger book not found."}, status=status.HTTP_404_NOT_FOUND)
            return Response(
                save_ledger_setup(
                    bu=bu,
                    ledger_book=book,
                    data=data,
                    clear_override=clear_override,
                    comment=comment,
                    actor=request.user,
                    request=request,
                )
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class BusinessUnitLedgerAssignmentsView(APIView):
    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request, bu_id):
        try:
            bu = resolve_authorized_bu(request.user, bu_id)
            return Response(get_bu_ledger_assignments(bu=bu, user=request.user))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_404_NOT_FOUND)

    def put(self, request, bu_id):
        serializer = LedgerAssignmentsSaveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            bu = resolve_authorized_bu(request.user, bu_id, require_admin=True)
            return Response(
                update_bu_ledger_assignments(
                    bu=bu,
                    primary_budget=data.get("primary_budget_ledger", ""),
                    purchase_commitment=data.get("purchase_commitment_ledger", ""),
                    expected_revenue=data.get("expected_revenue_ledger", ""),
                    comment=data.get("comment", ""),
                    actor=request.user,
                    request=request,
                )
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class ReportModelListCreateView(APIView):
    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request):
        org_id = request.query_params.get("organization_id")
        bu_id = request.query_params.get("business_unit_id")
        try:
            domain = resolve_authorized_domain(request.user, org_id)
            bu = resolve_authorized_bu(request.user, bu_id) if bu_id else None
            return Response(list_report_models_context(domain=domain, bu=bu, user=request.user))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_400_BAD_REQUEST)

    def post(self, request):
        serializer = ReportModelSaveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        org_id = data.pop("organization_id", None)
        try:
            domain = resolve_authorized_domain(request.user, org_id, require_admin=True)
            rm = save_report_model(domain=domain, data=data, actor=request.user, request=request)
            return Response(
                {
                    "id": str(rm.id),
                    "code": rm.code,
                    "name": rm.name,
                    "description": rm.description,
                    "report_category": rm.report_category,
                    "is_active": rm.is_active,
                },
                status=status.HTTP_201_CREATED,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class ReportModelDetailView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def patch(self, request, model_id):
        rm = ReportModel.objects.select_related("domain", "domain__organization").filter(id=model_id).first()
        if rm is None:
            return Response({"detail": "Report model not found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = ReportModelSaveSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        data.pop("organization_id", None)
        try:
            resolve_authorized_domain(request.user, rm.organization_id, require_admin=True)
            updated = save_report_model(domain=rm.domain, data=data, instance=rm, actor=request.user, request=request)
            return Response(
                {
                    "id": str(updated.id),
                    "code": updated.code,
                    "name": updated.name,
                    "description": updated.description,
                    "report_category": updated.report_category,
                    "is_active": updated.is_active,
                }
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class BusinessUnitReportModelAttachmentView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, bu_id):
        serializer = BUReportModelAttachmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            bu = resolve_authorized_bu(request.user, bu_id, require_admin=True)
            rm = ReportModel.objects.filter(id=data["report_model_id"]).first()
            if rm is None:
                return Response({"detail": "Report model not found."}, status=status.HTTP_404_NOT_FOUND)
            return Response(
                set_bu_report_model_attachment(
                    bu=bu,
                    report_model=rm,
                    attach=data["attach"],
                    is_enabled=data["is_enabled"],
                    is_default=data["is_default"],
                    actor=request.user,
                    request=request,
                )
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class FilterDictionaryRegenView(APIView):
    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request, bu_id):
        try:
            bu = resolve_authorized_bu(request.user, bu_id)
            return Response(get_filter_dictionary_state(bu=bu, user=request.user))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_404_NOT_FOUND)

    def post(self, request, bu_id):
        simulate_failure = bool(request.data.get("simulate_failure", False)) if isinstance(request.data, dict) else False
        try:
            bu = resolve_authorized_bu(request.user, bu_id, require_admin=True)
            return Response(
                regenerate_filter_dictionary(
                    bu=bu,
                    simulate_failure=simulate_failure,
                    actor=request.user,
                    request=request,
                )
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class BusinessUnitSetupReadinessView(APIView):
    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request, bu_id):
        try:
            bu = resolve_authorized_bu(request.user, bu_id)
            return Response(compute_bu_setup_readiness(bu=bu, user=request.user))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_404_NOT_FOUND)


class LedgerAuditLogListView(APIView):
    permission_classes = [IsAuthenticated, CanViewBUAAudit]

    def get(self, request):
        org_id = request.query_params.get("organization_id")
        bu_code = (request.query_params.get("bu_code") or "").strip().upper()
        try:
            domain = resolve_authorized_domain(request.user, org_id)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_err_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        ledger_entity_types = [
            AuditEntityType.LEDGER_BOOK,
            AuditEntityType.BUDGET_LABEL,
            AuditEntityType.LEDGER_SETUP,
            AuditEntityType.REPORT_MODEL,
            AuditEntityType.FILTER_DICTIONARY,
        ]
        qs = BUAAuditLog.objects.filter(domain=domain).filter(
            Q(entity_type__in=ledger_entity_types) | Q(action_code="LEDGER_ASSIGNMENTS_UPDATED")
        )
        if bu_code:
            qs = qs.filter(Q(target_bu_code__iexact=bu_code) | Q(entity_code__iexact=bu_code) | Q(entity_code__startswith=f"{bu_code}:"))

        return Response(
            {
                "count": qs.count(),
                "results": BUAAuditLogSerializer(list(qs[:100]), many=True).data,
            }
        )
