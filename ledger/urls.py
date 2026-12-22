from django.urls import path

from .views import (
    BudgetLabelDetailView,
    BudgetLabelListCreateView,
    BusinessUnitLedgerAssignmentsView,
    BusinessUnitReportModelAttachmentView,
    FilterDictionaryRegenView,
    LedgerAuditLogListView,
    LedgerBookCreateBudgetView,
    LedgerBookDetailView,
    LedgerBookListView,
    LedgerSetupView,
    ReportModelDetailView,
    ReportModelListCreateView,
)

urlpatterns = [
    path("books/", LedgerBookListView.as_view(), name="ledger-books"),
    path("books/create-budget/", LedgerBookCreateBudgetView.as_view(), name="ledger-create-budget"),
    path("books/<uuid:book_id>/", LedgerBookDetailView.as_view(), name="ledger-book-detail"),
    path("budget-labels/", BudgetLabelListCreateView.as_view(), name="ledger-budget-labels"),
    path("budget-labels/<uuid:label_id>/", BudgetLabelDetailView.as_view(), name="ledger-budget-label-detail"),
    path("setup/", LedgerSetupView.as_view(), name="ledger-setup"),
    path("assignments/<uuid:bu_id>/", BusinessUnitLedgerAssignmentsView.as_view(), name="ledger-bu-assignments"),
    path("report-models/", ReportModelListCreateView.as_view(), name="ledger-report-models"),
    path("report-models/<uuid:model_id>/", ReportModelDetailView.as_view(), name="ledger-report-model-detail"),
    path(
        "business-units/<uuid:bu_id>/report-models/",
        BusinessUnitReportModelAttachmentView.as_view(),
        name="ledger-bu-report-models",
    ),
    path(
        "filter-dictionary/<uuid:bu_id>/regenerate/",
        FilterDictionaryRegenView.as_view(),
        name="ledger-filter-dict-regen",
    ),
    path("audit-logs/", LedgerAuditLogListView.as_view(), name="ledger-audit-logs"),
]
