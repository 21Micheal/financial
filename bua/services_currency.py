"""
bua/services_currency.py

Deterministic fixed-precision Decimal currency conversion, rate lookup,
readiness validation, and automatic journal rounding-balancing engine.

All financial math strictly uses decimal.Decimal (never float).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import ValidationError

from .models import (
    AccountReference,
    BusinessUnit,
    BusinessUnitConfig,
    CurrencyCode,
    CurrencyDailyRate,
    CurrencyPeriodRate,
    Domain,
    V1BalancingMode,
    V1PostRule,
    V2BalancingMode,
    V2PostRule,
    V3BalancingMode,
    V3PostRule,
    V3ValueType,
    validate_balancing_account,
    validate_pivot_rules,
)

RATE_QUANT = Decimal("0.00000001")


def to_decimal(val, field_name: str = "amount") -> Decimal:
    if isinstance(val, Decimal):
        return val
    try:
        return Decimal(str(val))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({field_name: f"Invalid decimal value: {val!r}"}) from exc


def quantize_amount(amount: Decimal, decimal_places: int) -> Decimal:
    places = max(0, min(3, int(decimal_places)))
    quant = Decimal("1") if places == 0 else Decimal("10") ** (-places)
    return amount.quantize(quant, rounding=ROUND_HALF_UP)


def get_currency_precision(domain: Domain, currency_code: str, fallback: int = 2) -> int:
    code = (currency_code or "").strip().upper()
    if not code:
        return fallback
    cc = CurrencyCode.objects.filter(domain=domain, code=code, is_active=True).first()
    return cc.decimal_places if cc else fallback


def lookup_exchange_rate(
    domain: Domain,
    from_currency: str,
    to_currency: str,
    *,
    tx_date: date | None = None,
    fiscal_year: int | None = None,
    period_number: int | None = None,
) -> Decimal:
    """
    Resolve conversion rate (from_currency * rate = to_currency) using Domain rates.

    Supports 1:1 self-conversion when from_currency == to_currency.
    Checks Daily Rates first (effective_date <= tx_date), then Period Rates.
    Never hard-codes exchange rates.
    """
    src = (from_currency or "").strip().upper()
    dst = (to_currency or "").strip().upper()
    if not src or not dst:
        raise ValidationError("Both source and target currency codes are required for rate lookup.")
    if src == dst:
        return Decimal("1.00000000")

    # 1. Direct Daily Rate
    daily_qs = CurrencyDailyRate.objects.filter(
        domain=domain, from_currency=src, to_currency=dst, is_active=True
    )
    if tx_date is not None:
        daily_qs = daily_qs.filter(effective_date__lte=tx_date)
    daily = daily_qs.order_by("-effective_date").first()
    if daily is not None:
        return Decimal(daily.rate)

    # 2. Inverse Daily Rate
    inv_daily_qs = CurrencyDailyRate.objects.filter(
        domain=domain, from_currency=dst, to_currency=src, is_active=True
    )
    if tx_date is not None:
        inv_daily_qs = inv_daily_qs.filter(effective_date__lte=tx_date)
    inv_daily = inv_daily_qs.order_by("-effective_date").first()
    if inv_daily is not None and Decimal(inv_daily.rate) > Decimal("0"):
        return (Decimal("1") / Decimal(inv_daily.rate)).quantize(RATE_QUANT, rounding=ROUND_HALF_UP)

    # 3. Direct Period Rate
    period_qs = CurrencyPeriodRate.objects.filter(
        domain=domain, from_currency=src, to_currency=dst, is_active=True
    )
    if fiscal_year is not None and period_number is not None:
        period_qs = period_qs.filter(fiscal_year=fiscal_year, period_number=period_number)
    period_rate = period_qs.order_by("-fiscal_year", "-period_number").first()
    if period_rate is not None:
        return Decimal(period_rate.rate)

    # 4. Inverse Period Rate
    inv_period_qs = CurrencyPeriodRate.objects.filter(
        domain=domain, from_currency=dst, to_currency=src, is_active=True
    )
    if fiscal_year is not None and period_number is not None:
        inv_period_qs = inv_period_qs.filter(fiscal_year=fiscal_year, period_number=period_number)
    inv_period = inv_period_qs.order_by("-fiscal_year", "-period_number").first()
    if inv_period is not None and Decimal(inv_period.rate) > Decimal("0"):
        return (Decimal("1") / Decimal(inv_period.rate)).quantize(RATE_QUANT, rounding=ROUND_HALF_UP)

    raise ValidationError(
        f"No active exchange rate configured in Domain '{domain.code}' for {src} -> {dst}."
    )


def validate_currency_readiness(bu: BusinessUnit, config: BusinessUnitConfig) -> list[str]:
    """Validate that the BU currency configuration is complete and ready for financial processing."""
    issues: list[str] = []
    domain = bu.domain

    if not config.v1_currency_code:
        issues.append("Value 1 (Base Currency) code is mandatory.")
        return issues

    if not CurrencyCode.objects.filter(domain=domain, code=config.v1_currency_code, is_active=True).exists():
        issues.append(f"Base Currency '{config.v1_currency_code}' is not active in Domain Currency Codes.")

    try:
        validate_pivot_rules(config.pivot_currency, config.v2_post_rule, config.v3_value_type)
    except ValidationError as exc:
        issues.extend(exc.messages)

    if config.v3_value_type != V3ValueType.NOT_DEFINED:
        if not config.v3_currency_code:
            issues.append("Value 3 Currency Code is required when Value 3 is configured.")
        elif not CurrencyCode.objects.filter(domain=domain, code=config.v3_currency_code, is_active=True).exists():
            issues.append(f"Value 3 Currency '{config.v3_currency_code}' is not active in Domain Currency Codes.")
        elif config.pivot_currency in (1, 3):
            pivot_code = config.v1_currency_code if config.pivot_currency == 1 else config.v3_currency_code
            target_code = config.v3_currency_code if config.pivot_currency == 1 else config.v1_currency_code
            try:
                lookup_exchange_rate(domain, pivot_code, target_code)
            except ValidationError:
                issues.append(
                    f"Missing conversion rate between Pivot ({pivot_code}) and fixed currency ({target_code})."
                )

    for mode, credit_acct, debit_acct, label in (
        (config.v1_balancing_mode == V1BalancingMode.AUTOMATIC, config.v1_credit_account_code, config.v1_debit_account_code, "Value 1"),
        (config.v2_balancing_mode == V2BalancingMode.MANUAL, config.v2_credit_account_code, config.v2_debit_account_code, "Value 2"),
        (config.v3_balancing_mode == V3BalancingMode.AUTOMATIC, config.v3_credit_account_code, config.v3_debit_account_code, "Value 3"),
    ):
        if mode:
            for code_val, fld in ((credit_acct, "credit"), (debit_acct, "debit")):
                try:
                    validate_balancing_account(domain, bu, code_val, fld)
                except ValidationError as exc:
                    issues.append(f"{label}: {exc.messages[0]}")

    return issues


def calculate_transaction_line_values(
    *,
    bu: BusinessUnit,
    config: BusinessUnitConfig,
    v1_amount=None,
    v2_amount=None,
    v2_currency_code: str | None = None,
    v3_amount=None,
    tx_date: date | None = None,
    fiscal_year: int | None = None,
    period_number: int | None = None,
) -> dict:
    """
    Calculate and validate Value 1, Value 2, and Value 3 amounts for a transaction line
    using the BU's Pivot Currency, Posting Rules, and Domain Currency Rates.
    """
    domain = bu.domain
    if not config.v1_currency_code:
        raise ValidationError("Business unit Base Currency (Value 1) is not configured.")

    val1 = to_decimal(v1_amount, "v1_amount") if v1_amount is not None else None
    val2 = to_decimal(v2_amount, "v2_amount") if v2_amount is not None else None
    val3 = to_decimal(v3_amount, "v3_amount") if v3_amount is not None else None
    v2_code = (v2_currency_code or "").strip().upper()

    # Enforce Value 2 Undefined rule
    if config.v2_post_rule == V2PostRule.UNDEFINED and (val2 is not None or v2_code):
        raise ValidationError("Value 2 (Transaction Currency) is Undefined and not permitted on this business unit.")

    # Value 2 fallback when CALCULATED_IF_NOT_ENTERED and no transaction currency code provided
    if config.v2_post_rule == V2PostRule.CALCULATED_IF_NOT_ENTERED and not v2_code:
        v2_code = config.v1_currency_code
        if val2 is None and val1 is not None:
            val2 = val1

    # Determine pivot source amount & code
    def _pivot_source() -> tuple[Decimal, str]:
        if config.pivot_currency == 1:
            if val1 is None:
                raise ValidationError("Pivot Currency (Value 1) amount is required to calculate dependent values.")
            return val1, config.v1_currency_code
        if config.pivot_currency == 2:
            if val2 is None or not v2_code:
                raise ValidationError("Pivot Currency (Value 2) amount and currency code are required.")
            return val2, v2_code
        if config.pivot_currency == 3:
            if config.v3_value_type != V3ValueType.SECOND_BASE or not config.v3_currency_code:
                raise ValidationError("Value 3 is not configured as a valid Pivot Second Base Currency.")
            if val3 is None:
                raise ValidationError("Pivot Currency (Value 3) amount is required.")
            return val3, config.v3_currency_code
        raise ValidationError("Invalid pivot currency configuration.")

    # Resolve Value 1 if CALCULATED_IF_NOT_ENTERED
    if val1 is None:
        if config.v1_post_rule == V1PostRule.MUST_ENTER:
            raise ValidationError("Value 1 (Base Currency) Must Be Entered.")
        src_amt, src_code = _pivot_source()
        rate = lookup_exchange_rate(
            domain, src_code, config.v1_currency_code,
            tx_date=tx_date, fiscal_year=fiscal_year, period_number=period_number,
        )
        val1 = src_amt * rate

    # Resolve Value 2 if CALCULATED_IF_NOT_ENTERED and still missing
    if config.v2_post_rule == V2PostRule.CALCULATED_IF_NOT_ENTERED and val2 is None:
        src_amt, src_code = _pivot_source()
        rate = lookup_exchange_rate(
            domain, src_code, v2_code,
            tx_date=tx_date, fiscal_year=fiscal_year, period_number=period_number,
        )
        val2 = src_amt * rate

    # Resolve Value 3
    if config.v3_value_type == V3ValueType.NOT_DEFINED or config.v3_post_rule == V3PostRule.UNDEFINED:
        val3 = None
    elif config.v3_post_rule == V3PostRule.ALWAYS_CALCULATED and val3 is None:
        src_amt, src_code = _pivot_source()
        rate = lookup_exchange_rate(
            domain, src_code, config.v3_currency_code,
            tx_date=tx_date, fiscal_year=fiscal_year, period_number=period_number,
        )
        val3 = src_amt * rate

    v1_quant = quantize_amount(val1, config.v1_decimal_places)
    v2_dp = get_currency_precision(domain, v2_code, fallback=2) if v2_code else 2
    v2_quant = quantize_amount(val2, v2_dp) if val2 is not None else None
    v3_quant = quantize_amount(val3, config.v3_decimal_places) if val3 is not None else None

    return {
        "v1_currency_code": config.v1_currency_code,
        "v1_amount": v1_quant,
        "v2_currency_code": v2_code or None,
        "v2_amount": v2_quant,
        "v3_currency_code": config.v3_currency_code if config.v3_value_type != V3ValueType.NOT_DEFINED else None,
        "v3_amount": v3_quant,
    }


def _build_rounding_line(
    *,
    domain: Domain,
    bu: BusinessUnit,
    imbalance: Decimal,
    threshold: Decimal,
    credit_acct: str,
    debit_acct: str,
    currency_slot: str,
    line_count: int,
) -> dict:
    """Validate rounding qualification and construct the balancing line."""
    abs_diff = abs(imbalance)
    if line_count < 2:
        raise ValidationError(
            f"{currency_slot} imbalance ({imbalance}) cannot be auto-balanced on a single-line journal."
        )
    if abs_diff > threshold:
        raise ValidationError(
            f"{currency_slot} imbalance ({abs_diff}) exceeds configured rounding threshold ({threshold})."
        )

    # Positive net sum (excess debits) -> post negative credit offset to Credit Balancing Account
    # Negative net sum (excess credits) -> post positive debit offset to Debit/Net Balancing Account
    target_acct = credit_acct if imbalance > Decimal("0") else debit_acct
    validate_balancing_account(domain, bu, target_acct, f"{currency_slot}_balancing_account")

    return {
        "account_code": target_acct,
        "is_auto_balancing_line": True,
        "balancing_slot": currency_slot,
        "v1_amount": -imbalance if currency_slot == "Value 1" else Decimal("0"),
        "v2_amount": Decimal("0"),
        "v3_amount": -imbalance if currency_slot == "Value 3" else Decimal("0"),
    }


def balance_journal_lines(
    *,
    bu: BusinessUnit,
    config: BusinessUnitConfig,
    lines: list[dict],
) -> dict:
    """
    Evaluate journal balance across Value 1, Value 2, and Value 3, applying Automatic
    conversion-rounding balancing only when all safeguards are satisfied.
    """
    if not lines:
        raise ValidationError("At least two journal lines are required.")

    domain = bu.domain
    sum_v1 = Decimal("0")
    sum_v2 = Decimal("0")
    sum_v3 = Decimal("0")

    for idx, line in enumerate(lines):
        if line.get("v1_amount") is not None:
            sum_v1 += quantize_amount(to_decimal(line["v1_amount"], f"lines[{idx}].v1_amount"), config.v1_decimal_places)
        if line.get("v2_amount") is not None:
            v2_code = (line.get("v2_currency_code") or "").strip().upper()
            v2_dp = get_currency_precision(domain, v2_code, fallback=2) if v2_code else 2
            sum_v2 += quantize_amount(to_decimal(line["v2_amount"], f"lines[{idx}].v2_amount"), v2_dp)
        if line.get("v3_amount") is not None:
            sum_v3 += quantize_amount(to_decimal(line["v3_amount"], f"lines[{idx}].v3_amount"), config.v3_decimal_places)

    # Check Value 2 balance first if V2 Manual balancing is enabled
    if config.v2_balancing_mode == V2BalancingMode.MANUAL and sum_v2 != Decimal("0"):
        raise ValidationError(
            f"Value 2 (Transaction Currency) is out of balance by {sum_v2}; manual balancing is required."
        )

    # Check whether another non-auto-balanced currency fails to balance before auto-correcting
    v3_active = config.v3_value_type == V3ValueType.SECOND_BASE
    v3_auto = v3_active and config.v3_balancing_mode == V3BalancingMode.AUTOMATIC
    v1_auto = config.v1_balancing_mode == V1BalancingMode.AUTOMATIC

    if not v1_auto and sum_v1 != Decimal("0"):
        raise ValidationError(
            f"Value 1 (Base Currency) is out of balance by {sum_v1}; manual balancing is required."
        )

    if v3_active and not v3_auto and sum_v3 != Decimal("0"):
        raise ValidationError(
            f"Value 3 (Second Base Currency) is out of balance by {sum_v3} and Automatic balancing is disabled."
        )

    # Cross-currency safeguard: if V1 is auto-balanced, V2/V3 must either balance or be within V3's own auto-rounding
    if v1_auto and sum_v1 != Decimal("0"):
        if config.v2_post_rule != V2PostRule.UNDEFINED and sum_v2 != Decimal("0"):
            raise ValidationError(
                f"Cannot automatically balance Value 1 while Value 2 does not balance ({sum_v2})."
            )
        if v3_active and (not v3_auto or abs(sum_v3) > Decimal(config.v3_rounding_threshold)) and sum_v3 != Decimal("0"):
            raise ValidationError(
                "Cannot automatically balance Value 1 while Value 3 has a non-rounding imbalance."
            )

    if v3_auto and sum_v3 != Decimal("0"):
        if config.v2_post_rule != V2PostRule.UNDEFINED and sum_v2 != Decimal("0"):
            raise ValidationError(
                f"Cannot automatically balance Value 3 while Value 2 does not balance ({sum_v2})."
            )
        if not v1_auto and sum_v1 != Decimal("0"):
            raise ValidationError(
                f"Cannot automatically balance Value 3 while Value 1 does not balance ({sum_v1})."
            )
        if v1_auto and abs(sum_v1) > Decimal(config.v1_rounding_threshold):
            raise ValidationError(
                "Cannot automatically balance Value 3 while Value 1 exceeds its rounding threshold."
            )

    generated_lines: list[dict] = []
    if v1_auto and sum_v1 != Decimal("0"):
        generated_lines.append(
            _build_rounding_line(
                domain=domain,
                bu=bu,
                imbalance=sum_v1,
                threshold=Decimal(config.v1_rounding_threshold),
                credit_acct=config.v1_credit_account_code,
                debit_acct=config.v1_debit_account_code,
                currency_slot="Value 1",
                line_count=len(lines),
            )
        )

    if v3_auto and sum_v3 != Decimal("0"):
        generated_lines.append(
            _build_rounding_line(
                domain=domain,
                bu=bu,
                imbalance=sum_v3,
                threshold=Decimal(config.v3_rounding_threshold),
                credit_acct=config.v3_credit_account_code,
                debit_acct=config.v3_debit_account_code,
                currency_slot="Value 3",
                line_count=len(lines),
            )
        )

    final_v1 = sum_v1 + sum(g["v1_amount"] for g in generated_lines)
    final_v3 = sum_v3 + sum(g["v3_amount"] for g in generated_lines)

    return {
        "balanced": True,
        "initial_totals": {"v1": str(sum_v1), "v2": str(sum_v2), "v3": str(sum_v3)},
        "final_totals": {"v1": str(final_v1), "v2": str(sum_v2), "v3": str(final_v3)},
        "generated_rounding_lines": [
            {
                **g,
                "v1_amount": str(g["v1_amount"]),
                "v2_amount": str(g["v2_amount"]),
                "v3_amount": str(g["v3_amount"]),
            }
            for g in generated_lines
        ],
    }
