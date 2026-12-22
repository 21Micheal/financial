"""
ledger/models.py

Shared Multi-Ledger Administration, Setup Dependencies & Financial Transaction Architecture:
  - ledger_books (`LedgerBook`): A (Actual, auto-created) + optional B-K (Budget) per Business Unit
  - ledger_budget_labels (`BudgetLabel`): Descriptive custom labels attached to B-K budget ledgers
  - ledger_setup (`LedgerSetup`): BU-wide default rules (ledger_book=NULL) + per-ledger overrides
  - ledger_journals (`LedgerJournal`): Shared journal headers bound to (business_unit, ledger_book)
  - ledger_transactions (`LedgerTransaction`): ONE shared table for all ledgers A-K (no ledger_a_*, ledger_b_* tables)
  - ledger_report_models (`ReportModel`) & ledger_bu_report_models (`BusinessUnitReportModel`)
  - ledger_filter_dict_state (`FilterDictionaryState`): Conditional PK1 Filter Data Dictionary Regeneration
"""
from __future__ import annotations

import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q

ALL_LEDGER_CODES = tuple("ABCDEFGHIJK")
BUDGET_ONLY_CODES = tuple("BCDEFGHIJK")


class LedgerType(models.TextChoices):
    ACTUAL = "ACTUAL", "Actual"
    BUDGET = "BUDGET", "Budget"


class LedgerBookStatus(models.TextChoices):
    ACTIVE = "ACTIVE", "Active"
    INACTIVE = "INACTIVE", "Inactive"


class PostingControlMode(models.TextChoices):
    OPEN = "OPEN", "Open"
    CONTROLLED = "CONTROLLED", "Controlled"
    SUSPENDED = "SUSPENDED", "Suspended"


class PeriodRestrictionMode(models.TextChoices):
    OPEN_PERIODS_ONLY = "OPEN_PERIODS_ONLY", "Open Periods Only"
    ALLOW_FUTURE_PERIODS = "ALLOW_FUTURE_PERIODS", "Allow Future Periods"
    CLOSED = "CLOSED", "Closed"


class ReportingVisibility(models.TextChoices):
    STANDARD = "STANDARD", "Standard Reporting"
    CONSOLIDATION_INCLUDED = "CONSOLIDATION_INCLUDED", "Include in Consolidation"
    EXCLUDED = "EXCLUDED", "Excluded from Standard Reports"


class JournalStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    PROVISIONAL = "PROVISIONAL", "Provisional"
    POSTED = "POSTED", "Posted"
    REVERSED = "REVERSED", "Reversed"


class DebitCreditIndicator(models.TextChoices):
    DEBIT = "D", "Debit"
    CREDIT = "C", "Credit"


class ReportModelCategory(models.TextChoices):
    TRIAL_BALANCE = "TRIAL_BALANCE", "Trial Balance"
    INCOME_STATEMENT = "INCOME_STATEMENT", "Income Statement"
    BALANCE_SHEET = "BALANCE_SHEET", "Balance Sheet"
    BUDGET_VARIANCE = "BUDGET_VARIANCE", "Budget vs. Actual"
    TRANSACTION_LISTING = "TRANSACTION_LISTING", "Transaction Listing"
    CUSTOM = "CUSTOM", "Custom Financial Report"


class FilterDictionaryStatus(models.TextChoices):
    NOT_APPLICABLE = "NOT_APPLICABLE", "Not Applicable (PK1 Not Installed)"
    PENDING = "PENDING", "Pending Regeneration"
    IN_PROGRESS = "IN_PROGRESS", "In Progress"
    COMPLETED = "COMPLETED", "Completed"
    FAILED = "FAILED", "Failed"


class LedgerBook(models.Model):
    """
    Central ledger definition table (`ledger_books`).
    Every Business Unit owns exactly one Ledger A (Actual) and zero or more optional Budget Ledgers (B-K).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "licensing.ClientOrganization",
        on_delete=models.PROTECT,
        related_name="ledger_books",
    )
    domain = models.ForeignKey(
        "bua.Domain",
        on_delete=models.PROTECT,
        related_name="ledger_books",
    )
    business_unit = models.ForeignKey(
        "bua.BusinessUnit",
        on_delete=models.PROTECT,
        related_name="ledger_books",
    )
    ledger_code = models.CharField(
        max_length=1,
        choices=[(c, f"Ledger {c}") for c in ALL_LEDGER_CODES],
    )
    ledger_name = models.CharField(max_length=120)
    ledger_type = models.CharField(
        max_length=12,
        choices=LedgerType.choices,
        default=LedgerType.BUDGET,
    )
    description = models.TextField(blank=True, default="")
    status = models.CharField(
        max_length=16,
        choices=LedgerBookStatus.choices,
        default=LedgerBookStatus.ACTIVE,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_ledger_books",
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="updated_ledger_books",
    )

    class Meta:
        db_table = "ledger_books"
        ordering = ["business_unit__code", "ledger_code"]
        constraints = [
            models.UniqueConstraint(
                fields=["business_unit", "ledger_code"],
                name="uq_ledger_book_bu_code",
            ),
            models.CheckConstraint(
                condition=(
                    Q(ledger_code="A", ledger_type=LedgerType.ACTUAL)
                    | Q(ledger_code__in=list(BUDGET_ONLY_CODES), ledger_type=LedgerType.BUDGET)
                ),
                name="ck_ledger_book_code_type",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "business_unit", "ledger_code"]),
            models.Index(fields=["business_unit", "status"]),
        ]

    def __str__(self):
        bu_code = self.business_unit.code if self.business_unit_id else "?"
        return f"{bu_code} / Ledger {self.ledger_code} ({self.ledger_name})"

    def clean(self):
        self.ledger_code = (self.ledger_code or "").strip().upper()
        self.ledger_name = (self.ledger_name or "").strip()

        if self.ledger_code not in ALL_LEDGER_CODES:
            raise ValidationError({"ledger_code": "Ledger code must be between A and K."})
        if self.ledger_code == "A":
            self.ledger_type = LedgerType.ACTUAL
        else:
            self.ledger_type = LedgerType.BUDGET
        if not self.ledger_name:
            raise ValidationError({"ledger_name": "Ledger name is required."})

        if self.business_unit_id:
            if self.domain_id and self.business_unit.domain_id != self.domain_id:
                raise ValidationError({"domain": "Ledger Book domain must match Business Unit domain."})
            self.domain_id = self.business_unit.domain_id
            expected_org_id = self.business_unit.domain.organization_id
            if self.organization_id and self.organization_id != expected_org_id:
                raise ValidationError({"organization": "Ledger Book organization must match Business Unit organization."})
            self.organization_id = expected_org_id

        # Immutability of ledger_code once financial transactions exist
        if self.pk and LedgerBook.objects.filter(pk=self.pk).exists():
            orig = LedgerBook.objects.get(pk=self.pk)
            if orig.ledger_code != self.ledger_code:
                raise ValidationError({"ledger_code": "Ledger code cannot be changed after creation."})
            if self.status == LedgerBookStatus.INACTIVE and orig.status == LedgerBookStatus.ACTIVE:
                if self.ledger_code == "A":
                    raise ValidationError({"status": "Ledger A (Actual Financial Ledger) cannot be deactivated."})
                cfg = getattr(self.business_unit, "config", None)
                if cfg and self.ledger_code in {
                    cfg.primary_budget_ledger,
                    cfg.purchase_commitment_ledger,
                    cfg.expected_revenue_ledger,
                }:
                    raise ValidationError(
                        {
                            "status": (
                                f"Ledger '{self.ledger_code}' is currently assigned in Business Unit Ledger Assignments. "
                                "Reassign or clear its BU assignment before deactivating."
                            )
                        }
                    )

    def delete(self, *args, **kwargs):
        if self.ledger_code == "A":
            raise ValidationError("Ledger A is mandatory for the Business Unit and cannot be deleted.")
        if self.transactions.exists() or self.journals.exists():
            raise ValidationError("Cannot delete a ledger book that contains financial transactions or journals.")
        super().delete(*args, **kwargs)

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class BudgetLabel(models.Model):
    """Descriptive identity & purpose label attached to an optional Budget Ledger (B-K)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "licensing.ClientOrganization",
        on_delete=models.PROTECT,
        related_name="ledger_budget_labels",
    )
    business_unit = models.ForeignKey(
        "bua.BusinessUnit",
        on_delete=models.CASCADE,
        related_name="budget_labels",
    )
    ledger_book = models.OneToOneField(
        LedgerBook,
        on_delete=models.CASCADE,
        related_name="budget_label",
    )
    label_code = models.CharField(max_length=20)
    label_name = models.CharField(max_length=100)
    description = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_budget_labels",
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="updated_budget_labels",
    )

    class Meta:
        db_table = "ledger_budget_labels"
        ordering = ["business_unit__code", "ledger_book__ledger_code", "label_code"]
        constraints = [
            models.UniqueConstraint(
                fields=["business_unit", "label_code"],
                name="uq_ledger_budget_label_bu_code",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "business_unit"]),
        ]

    def __str__(self):
        return f"{self.label_code} — {self.label_name}"

    def clean(self):
        self.label_code = (self.label_code or "").strip().upper()
        self.label_name = (self.label_name or "").strip()
        if not self.label_code:
            raise ValidationError({"label_code": "Budget label code is required."})
        if not self.label_name:
            raise ValidationError({"label_name": "Budget label name is required."})
        if self.ledger_book_id:
            if self.ledger_book.ledger_type != LedgerType.BUDGET or self.ledger_book.ledger_code == "A":
                raise ValidationError(
                    {"ledger_book": "Budget labels can only be assigned to Budget Ledgers (B-K), not Ledger A."}
                )
            if self.business_unit_id and self.ledger_book.business_unit_id != self.business_unit_id:
                raise ValidationError({"ledger_book": "Budget label must reference a ledger book in the same Business Unit."})
            self.business_unit_id = self.ledger_book.business_unit_id
            self.organization_id = self.ledger_book.organization_id

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class LedgerSetup(models.Model):
    """
    Ledger processing & control rules (`ledger_setup`).
    `ledger_book = NULL` holds Business-Unit-wide default ledger rules; non-null rows represent
    ledger-specific overrides without duplicating shared BU rules across every book.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "licensing.ClientOrganization",
        on_delete=models.PROTECT,
        related_name="ledger_setups",
    )
    domain = models.ForeignKey(
        "bua.Domain",
        on_delete=models.PROTECT,
        related_name="ledger_setups",
    )
    business_unit = models.ForeignKey(
        "bua.BusinessUnit",
        on_delete=models.CASCADE,
        related_name="ledger_setups",
    )
    ledger_book = models.OneToOneField(
        LedgerBook,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="ledger_setup",
    )
    posting_control = models.CharField(
        max_length=16,
        choices=PostingControlMode.choices,
        default=PostingControlMode.CONTROLLED,
    )
    journal_numbering_prefix = models.CharField(max_length=16, blank=True, default="JRN")
    allow_provisional_postings = models.BooleanField(default=False)
    require_balanced_journals = models.BooleanField(default=True)
    period_restriction_mode = models.CharField(
        max_length=24,
        choices=PeriodRestrictionMode.choices,
        default=PeriodRestrictionMode.OPEN_PERIODS_ONLY,
    )
    min_open_period = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(999)]
    )
    max_open_period = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(999)]
    )
    enforce_budget_check = models.BooleanField(default=False)
    allow_manual_journals = models.BooleanField(default=True)
    allow_import_postings = models.BooleanField(default=True)
    require_reference = models.BooleanField(default=False)
    require_description = models.BooleanField(default=True)
    reporting_visibility = models.CharField(
        max_length=24,
        choices=ReportingVisibility.choices,
        default=ReportingVisibility.STANDARD,
    )
    custom_rules_json = models.JSONField(default=dict, blank=True)
    is_configured = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="updated_ledger_setups",
    )

    class Meta:
        db_table = "ledger_setup"
        ordering = ["business_unit__code", "ledger_book__ledger_code"]
        constraints = [
            models.UniqueConstraint(
                fields=["business_unit"],
                condition=Q(ledger_book__isnull=True),
                name="uq_ledger_setup_bu_default",
            ),
        ]

    def __str__(self):
        scope = f"Ledger {self.ledger_book.ledger_code}" if self.ledger_book_id else "BU Default"
        bu_code = self.business_unit.code if self.business_unit_id else "?"
        return f"{bu_code} LedgerSetup ({scope})"

    def clean(self):
        self.journal_numbering_prefix = (self.journal_numbering_prefix or "").strip().upper()
        if self.business_unit_id:
            self.domain_id = self.business_unit.domain_id
            self.organization_id = self.business_unit.domain.organization_id
            if self.ledger_book_id and self.ledger_book.business_unit_id != self.business_unit_id:
                raise ValidationError({"ledger_book": "Ledger setup target book must belong to the same Business Unit."})

        if self.min_open_period and self.max_open_period and self.min_open_period > self.max_open_period:
            raise ValidationError({"min_open_period": "Minimum open period cannot exceed maximum open period."})

        if self.business_unit_id and hasattr(self.business_unit, "config"):
            max_allowed = self.business_unit.config.effective_max_periods
            for fld in ("min_open_period", "max_open_period"):
                val = getattr(self, fld)
                if val is not None and val > max_allowed:
                    raise ValidationError(
                        {fld: f"Open period ({val}) exceeds Business Unit configured maximum periods ({max_allowed})."}
                    )

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class LedgerJournal(models.Model):
    """Shared journal header table bound strictly to one (BusinessUnit, LedgerBook)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "licensing.ClientOrganization",
        on_delete=models.PROTECT,
        related_name="ledger_journals",
    )
    business_unit = models.ForeignKey(
        "bua.BusinessUnit",
        on_delete=models.PROTECT,
        related_name="ledger_journals",
    )
    ledger_book = models.ForeignKey(
        LedgerBook,
        on_delete=models.PROTECT,
        related_name="journals",
    )
    journal_number = models.CharField(max_length=40, db_index=True)
    journal_type = models.CharField(max_length=32, default="GENERAL")
    accounting_year = models.PositiveSmallIntegerField(db_index=True)
    accounting_period = models.PositiveSmallIntegerField(db_index=True)
    journal_date = models.DateField(db_index=True)
    description = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(
        max_length=16,
        choices=JournalStatus.choices,
        default=JournalStatus.DRAFT,
        db_index=True,
    )
    source_module = models.CharField(max_length=32, default="GL")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_ledger_journals",
    )
    posted_at = models.DateTimeField(null=True, blank=True)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="posted_ledger_journals",
    )

    class Meta:
        db_table = "ledger_journals"
        ordering = ["-journal_date", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["business_unit", "ledger_book", "journal_number"],
                name="uq_ledger_journal_bu_book_num",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "business_unit", "ledger_book"]),
            models.Index(fields=["business_unit", "ledger_book", "accounting_year", "accounting_period"]),
        ]

    def clean(self):
        self.journal_number = (self.journal_number or "").strip().upper()
        if not self.journal_number:
            raise ValidationError({"journal_number": "Journal number is required."})
        if self.ledger_book_id:
            if self.business_unit_id and self.ledger_book.business_unit_id != self.business_unit_id:
                raise ValidationError({"ledger_book": "Journal ledger book must belong to the same Business Unit."})
            self.business_unit_id = self.ledger_book.business_unit_id
            self.organization_id = self.ledger_book.organization_id
            if self._state.adding and self.ledger_book.status != LedgerBookStatus.ACTIVE:
                raise ValidationError({"ledger_book": f"Inactive ledger '{self.ledger_book.ledger_code}' cannot accept new journals."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class LedgerTransaction(models.Model):
    """
    Single shared `ledger_transactions` table supporting all ledger books (A-K).
    NEVER partition into physical per-ledger tables; every row is isolated by organization, business_unit, and ledger_book.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "licensing.ClientOrganization",
        on_delete=models.PROTECT,
        related_name="ledger_transactions",
    )
    business_unit = models.ForeignKey(
        "bua.BusinessUnit",
        on_delete=models.PROTECT,
        related_name="ledger_transactions",
    )
    ledger_book = models.ForeignKey(
        LedgerBook,
        on_delete=models.PROTECT,
        related_name="transactions",
    )
    journal = models.ForeignKey(
        LedgerJournal,
        on_delete=models.PROTECT,
        related_name="lines",
    )
    line_number = models.PositiveIntegerField(default=1)
    journal_number = models.CharField(max_length=40, db_index=True)
    account = models.ForeignKey(
        "bua.AccountReference",
        on_delete=models.PROTECT,
        related_name="ledger_transactions",
    )
    transaction_date = models.DateField(db_index=True)
    accounting_year = models.PositiveSmallIntegerField(db_index=True)
    accounting_period = models.PositiveSmallIntegerField(db_index=True)
    transaction_reference = models.CharField(max_length=80, blank=True, default="")
    description = models.CharField(max_length=255, blank=True, default="")
    debit_credit_indicator = models.CharField(
        max_length=1,
        choices=DebitCreditIndicator.choices,
        default=DebitCreditIndicator.DEBIT,
    )

    # Value 1 (Base Currency — mandatory)
    base_currency_code = models.CharField(max_length=3)
    base_currency_amount = models.DecimalField(max_digits=20, decimal_places=4)

    # Value 2 (Transaction Currency — optional depending on BU setup)
    transaction_currency_code = models.CharField(max_length=3, blank=True, default="")
    transaction_currency_amount = models.DecimalField(max_digits=20, decimal_places=4, null=True, blank=True)

    # Value 3 (Second Base / Reporting Currency — optional)
    reporting_currency_code = models.CharField(max_length=3, blank=True, default="")
    reporting_currency_amount = models.DecimalField(max_digits=20, decimal_places=4, null=True, blank=True)

    # Value 4 (Optional 4th Currency — Fixed or Variable)
    value4_currency_code = models.CharField(max_length=3, blank=True, default="")
    value4_amount = models.DecimalField(max_digits=20, decimal_places=4, null=True, blank=True)

    # Value 5 (Optional Rate-Only Reference — stores code & rate, never an amount)
    value5_currency_code = models.CharField(max_length=3, blank=True, default="")
    value5_exchange_rate = models.DecimalField(max_digits=20, decimal_places=8, null=True, blank=True)

    # Memo Value (Optional statistical non-financial quantity)
    memo_value = models.DecimalField(max_digits=20, decimal_places=4, null=True, blank=True)

    transaction_status = models.CharField(
        max_length=16,
        choices=JournalStatus.choices,
        default=JournalStatus.DRAFT,
        db_index=True,
    )
    source_module = models.CharField(max_length=32, default="GL")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_ledger_transactions",
    )

    class Meta:
        db_table = "ledger_transactions"
        ordering = ["-transaction_date", "journal_number", "line_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["journal", "line_number"],
                name="uq_ledger_tx_journal_line",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "business_unit", "ledger_book"]),
            models.Index(fields=["business_unit", "ledger_book", "accounting_year", "accounting_period"]),
            models.Index(fields=["business_unit", "ledger_book", "account", "accounting_year", "accounting_period"]),
            models.Index(fields=["business_unit", "journal_number"]),
            models.Index(fields=["business_unit", "transaction_date"]),
        ]

    def clean(self):
        self.base_currency_code = (self.base_currency_code or "").strip().upper()
        self.transaction_currency_code = (self.transaction_currency_code or "").strip().upper()
        self.reporting_currency_code = (self.reporting_currency_code or "").strip().upper()
        self.value4_currency_code = (self.value4_currency_code or "").strip().upper()
        self.value5_currency_code = (self.value5_currency_code or "").strip().upper()

        if self.journal_id:
            if self.ledger_book_id and self.journal.ledger_book_id != self.ledger_book_id:
                raise ValidationError(
                    {"ledger_book": "Journal transactions cannot mix different ledger books inside the same journal."}
                )
            if self.business_unit_id and self.journal.business_unit_id != self.business_unit_id:
                raise ValidationError(
                    {"business_unit": "Journal transactions must belong to the same Business Unit as their journal header."}
                )
            self.ledger_book_id = self.journal.ledger_book_id
            self.business_unit_id = self.journal.business_unit_id
            self.organization_id = self.journal.organization_id
            self.journal_number = self.journal.journal_number

        if self.ledger_book_id:
            if self.business_unit_id and self.ledger_book.business_unit_id != self.business_unit_id:
                raise ValidationError({"ledger_book": "Transaction ledger book must belong to the owning Business Unit."})
            if self.organization_id and self.ledger_book.organization_id != self.organization_id:
                raise ValidationError({"organization": "Transaction organization must match owning ledger organization."})
            if self._state.adding and self.ledger_book.status != LedgerBookStatus.ACTIVE:
                raise ValidationError(
                    {"ledger_book": f"Inactive ledger '{self.ledger_book.ledger_code}' cannot receive new transactions."}
                )

        if self.account_id and self.business_unit_id:
            if self.account.domain_id != self.business_unit.domain_id:
                raise ValidationError({"account": "Account reference must belong to the same organization Domain."})
            if self.account.business_unit_id and self.account.business_unit_id != self.business_unit_id:
                raise ValidationError({"account": "BU-specific Account reference belongs to another Business Unit."})

        if self.base_currency_amount is None or Decimal(self.base_currency_amount) < Decimal("0"):
            raise ValidationError({"base_currency_amount": "Base currency amount must be non-negative (use D/C indicator)."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class ReportModel(models.Model):
    """Domain-scoped Report Model catalog attached explicitly to individual Business Units."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "licensing.ClientOrganization",
        on_delete=models.PROTECT,
        related_name="report_models",
    )
    domain = models.ForeignKey(
        "bua.Domain",
        on_delete=models.PROTECT,
        related_name="report_models",
    )
    code = models.CharField(max_length=24)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    report_category = models.CharField(
        max_length=24,
        choices=ReportModelCategory.choices,
        default=ReportModelCategory.TRIAL_BALANCE,
    )
    definition_json = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_report_models",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "ledger_report_models"
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["domain", "code"], name="uq_ledger_report_model_domain_code"),
        ]

    def __str__(self):
        return f"{self.code} — {self.name}"

    def clean(self):
        self.code = (self.code or "").strip().upper()
        self.name = (self.name or "").strip()
        if not self.code:
            raise ValidationError({"code": "Report Model code is required."})
        if not self.name:
            raise ValidationError({"name": "Report Model name is required."})
        if self.domain_id:
            self.organization_id = self.domain.organization_id

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class BusinessUnitReportModel(models.Model):
    """Explicit association between a Business Unit and an enabled Report Model."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business_unit = models.ForeignKey(
        "bua.BusinessUnit",
        on_delete=models.CASCADE,
        related_name="report_model_links",
    )
    report_model = models.ForeignKey(
        ReportModel,
        on_delete=models.PROTECT,
        related_name="business_unit_links",
    )
    is_enabled = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False)
    assigned_at = models.DateTimeField(auto_now_add=True)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assigned_report_models",
    )

    class Meta:
        db_table = "ledger_bu_report_models"
        ordering = ["report_model__code"]
        constraints = [
            models.UniqueConstraint(
                fields=["business_unit", "report_model"],
                name="uq_ledger_bu_report_model",
            ),
        ]

    def clean(self):
        if self.business_unit_id and self.report_model_id:
            if self.business_unit.domain_id != self.report_model.domain_id:
                raise ValidationError({"report_model": "Report Model must belong to the Business Unit's organization Domain."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class FilterDictionaryState(models.Model):
    """Tracks conditional PK1 Filter Data Dictionary Regeneration state per Business Unit."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "licensing.ClientOrganization",
        on_delete=models.PROTECT,
        related_name="filter_dictionary_states",
    )
    domain = models.ForeignKey(
        "bua.Domain",
        on_delete=models.PROTECT,
        related_name="filter_dictionary_states",
    )
    business_unit = models.OneToOneField(
        "bua.BusinessUnit",
        on_delete=models.CASCADE,
        related_name="filter_dictionary_state",
    )
    status = models.CharField(
        max_length=20,
        choices=FilterDictionaryStatus.choices,
        default=FilterDictionaryStatus.PENDING,
    )
    last_regenerated_at = models.DateTimeField(null=True, blank=True)
    last_regenerated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="regenerated_filter_dictionaries",
    )
    error_message = models.TextField(blank=True, default="")
    attempt_count = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "ledger_filter_dict_state"

    def save(self, *args, **kwargs):
        if self.business_unit_id:
            self.domain_id = self.business_unit.domain_id
            self.organization_id = self.business_unit.domain.organization_id
        super().save(*args, **kwargs)
