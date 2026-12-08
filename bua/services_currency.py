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
    MemoPostRule,
    V1BalancingMode,
    V1PostRule,
    V2BalancingMode,
    V2PostRule,
    V3BalancingMode,
    V3PostRule,
    V3ValueType,
    V4BalancingMode,
    V4CurrencyMode,
    V4PostRule,
    V5PostRule,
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
        (
            config.v4_enabled and config.v4_balancing_mode in (V4BalancingMode.MANUAL, V4BalancingMode.AUTOMATIC),
            config.v4_credit_account_code,
            config.v4_debit_account_code,
            "Value 4",
        ),
    ):
        if mode:
            for code_val, fld in ((credit_acct, "credit"), (debit_acct, "debit")):
                try:
                    validate_balancing_account(domain, bu, code_val, fld)
                except ValidationError as exc:
                    issues.append(f"{label}: {exc.messages[0]}")

    # Value 4 (Optional Fixed/Variable) readiness
    if config.v4_enabled:
        if config.v4_currency_mode == V4CurrencyMode.FIXED:
            if not config.v4_currency_code:
                issues.append("Value 4 Currency Code is required when Value 4 is Fixed.")
            elif not CurrencyCode.objects.filter(domain=domain, code=config.v4_currency_code, is_active=True).exists():
                issues.append(f"Value 4 Currency '{config.v4_currency_code}' is not active in Domain Currency Codes.")
            elif config.pivot_currency in (1, 3):
                pivot_code = config.v1_currency_code if config.pivot_currency == 1 else config.v3_currency_code
                if pivot_code:
                    try:
                        lookup_exchange_rate(domain, pivot_code, config.v4_currency_code)
                    except ValidationError:
                        issues.append(
                            f"Missing conversion rate between Pivot ({pivot_code}) and Value 4 ({config.v4_currency_code})."
                        )

    # Value 5 (Optional Rate-Only Reference) readiness
    if config.v5_enabled:
        if not config.v5_currency_code:
            issues.append("Value 5 Currency Code is required when Value 5 is enabled.")
        elif not CurrencyCode.objects.filter(domain=domain, code=config.v5_currency_code, is_active=True).exists():
            issues.append(f"Value 5 Currency '{config.v5_currency_code}' is not active in Domain Currency Codes.")
        else:
            src_code = (
                config.v1_currency_code
                if config.v5_rate_source_value == 1
                else config.v3_currency_code
                if config.v5_rate_source_value == 3
                else ""
            )
            if src_code:
                try:
                    lookup_exchange_rate(domain, src_code, config.v5_currency_code)
                except ValidationError:
                    issues.append(
                        f"Missing reference rate between Value {config.v5_rate_source_value} ({src_code}) and Value 5 ({config.v5_currency_code})."
                    )

    return issues


def _resolve_signed_memo_amount(
    *,
    domain: Domain,
    bu: BusinessUnit,
    config: BusinessUnitConfig,
    memo_amount=None,
    account_code: str | None = None,
    debit_credit: str | None = None,
) -> Decimal | None:
    """Validate and quantize statistical Memo Value while strictly preserving debit/credit sign."""
    if not config.memo_enabled:
        if memo_amount is not None:
            raise ValidationError({"memo_amount": "Memo Value is disabled on this business unit."})
        return None

    val_memo = to_decimal(memo_amount, "memo_amount") if memo_amount is not None else None
    if val_memo is not None and debit_credit:
        dc = str(debit_credit).strip().upper()
        if dc in ("D", "DR", "DEBIT"):
            val_memo = abs(val_memo)
        elif dc in ("C", "CR", "CREDIT"):
            val_memo = -abs(val_memo)
        else:
            raise ValidationError({"debit_credit": f"Invalid debit_credit indicator '{debit_credit}'."})

    if config.memo_post_rule == MemoPostRule.REQUIRED_FOR_MEMO_ACCOUNTS and account_code and val_memo is None:
        acct_code = str(account_code).strip().upper()
        memo_acct = (
            AccountReference.objects.filter(domain=domain, account_code=acct_code, is_active=True, is_memo=True)
            .filter(business_unit__isnull=True)
            .first()
            or AccountReference.objects.filter(
                domain=domain, business_unit=bu, account_code=acct_code, is_active=True, is_memo=True
            ).first()
        )
        if memo_acct is not None:
            raise ValidationError(
                {"memo_amount": f"Memo Value is required when posting to Memo account '{acct_code}'."}
            )

    return quantize_amount(val_memo, config.memo_decimal_places) if val_memo is not None else None


def calculate_transaction_line_values(
    *,
    bu: BusinessUnit,
    config: BusinessUnitConfig,
    v1_amount=None,
    v2_amount=None,
    v2_currency_code: str | None = None,
    v3_amount=None,
    v4_amount=None,
    v4_currency_code: str | None = None,
    v5_amount=None,
    memo_amount=None,
    account_code: str | None = None,
    debit_credit: str | None = None,
    tx_date: date | None = None,
    fiscal_year: int | None = None,
    period_number: int | None = None,
) -> dict:
    """
    Calculate and validate Values 1–4, Value 5 (rate-only reference), and Memo Value
    using the BU's Pivot Currency, Posting Rules, and Domain Currency Rates.
    """
    domain = bu.domain
    if not config.v1_currency_code:
        raise ValidationError("Business unit Base Currency (Value 1) is not configured.")

    if v5_amount is not None:
        raise ValidationError(
            {"v5_amount": "Value 5 is a rate-only reference currency and cannot carry a transaction amount."}
        )

    val1 = to_decimal(v1_amount, "v1_amount") if v1_amount is not None else None
    val2 = to_decimal(v2_amount, "v2_amount") if v2_amount is not None else None
    val3 = to_decimal(v3_amount, "v3_amount") if v3_amount is not None else None
    val4 = to_decimal(v4_amount, "v4_amount") if v4_amount is not None else None
    v2_code = (v2_currency_code or "").strip().upper()
    v4_code_input = (v4_currency_code or "").strip().upper()

    # Enforce Value 2 Undefined rule
    if config.v2_post_rule == V2PostRule.UNDEFINED and (val2 is not None or v2_code):
        raise ValidationError("Value 2 (Transaction Currency) is Undefined and not permitted on this business unit.")

    # Enforce Value 4 disabled rule
    if not config.v4_enabled and (val4 is not None or v4_code_input):
        raise ValidationError({"v4_amount": "Value 4 (Fourth Currency) is disabled on this business unit."})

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

    # Resolve Value 4 (Optional Fixed or Variable)
    v4_resolved_code: str | None = None
    if not config.v4_enabled or config.v4_currency_mode == V4CurrencyMode.NOT_DEFINED:
        val4 = None
    elif config.v4_currency_mode == V4CurrencyMode.FIXED:
        if v4_code_input and v4_code_input != config.v4_currency_code:
            raise ValidationError(
                {"v4_currency_code": f"Value 4 is fixed to '{config.v4_currency_code}' and cannot use '{v4_code_input}'."}
            )
        v4_resolved_code = config.v4_currency_code
        if val4 is None and config.v4_post_rule in (V4PostRule.CALCULATED_IF_NOT_ENTERED, V4PostRule.ALWAYS_CALCULATED):
            src_amt, src_code = _pivot_source()
            rate = lookup_exchange_rate(
                domain, src_code, v4_resolved_code,
                tx_date=tx_date, fiscal_year=fiscal_year, period_number=period_number,
            )
            val4 = src_amt * rate
    else:
        # Variable Value 4
        v4_resolved_code = v4_code_input
        if config.v4_post_rule == V4PostRule.CALCULATED_IF_NOT_ENTERED and not v4_resolved_code:
            v4_resolved_code = config.v1_currency_code
        if val4 is None and config.v4_post_rule == V4PostRule.CALCULATED_IF_NOT_ENTERED and v4_resolved_code:
            src_amt, src_code = _pivot_source()
            rate = lookup_exchange_rate(
                domain, src_code, v4_resolved_code,
                tx_date=tx_date, fiscal_year=fiscal_year, period_number=period_number,
            )
            val4 = src_amt * rate
        v4_resolved_code = v4_resolved_code or None

    # Resolve Value 5 (Rate-Only Reference, No Amount)
    v5_resolved_code: str | None = None
    v5_reference_rate: Decimal | None = None
    if config.v5_enabled and config.v5_post_rule == V5PostRule.RATE_ONLY:
        v5_resolved_code = config.v5_currency_code
        v5_src_code = (
            config.v1_currency_code
            if config.v5_rate_source_value == 1
            else v2_code
            if config.v5_rate_source_value == 2
            else config.v3_currency_code
        )
        if v5_src_code:
            v5_reference_rate = lookup_exchange_rate(
                domain,
                v5_src_code,
                v5_resolved_code,
                tx_date=tx_date,
                fiscal_year=fiscal_year,
                period_number=period_number,
            )

    # Resolve Memo Value (Statistical, non-currency, debit/credit sign preserved)
    memo_quant = _resolve_signed_memo_amount(
        domain=domain,
        bu=bu,
        config=config,
        memo_amount=memo_amount,
        account_code=account_code,
        debit_credit=debit_credit,
    )

    v1_quant = quantize_amount(val1, config.v1_decimal_places)
    v2_dp = get_currency_precision(domain, v2_code, fallback=2) if v2_code else 2
    v2_quant = quantize_amount(val2, v2_dp) if val2 is not None else None
    v3_quant = quantize_amount(val3, config.v3_decimal_places) if val3 is not None else None
    if val4 is not None:
        v4_dp = (
            config.v4_decimal_places
            if config.v4_currency_mode == V4CurrencyMode.FIXED
            else get_currency_precision(domain, v4_resolved_code or "", fallback=config.v4_decimal_places)
        )
        v4_quant = quantize_amount(val4, v4_dp)
    else:
        v4_quant = None

    return {
        "v1_currency_code": config.v1_currency_code,
        "v1_amount": v1_quant,
        "v2_currency_code": v2_code or None,
        "v2_amount": v2_quant,
        "v3_currency_code": config.v3_currency_code if config.v3_value_type != V3ValueType.NOT_DEFINED else None,
        "v3_amount": v3_quant,
        "v4_currency_code": v4_resolved_code,
        "v4_amount": v4_quant,
        "v5_currency_code": v5_resolved_code,
        "v5_reference_rate": v5_reference_rate,
        "v5_amount": None,
        "memo_amount": memo_quant,
        "memo_unit_label": config.memo_unit_label if config.memo_enabled else None,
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
        "v4_amount": -imbalance if currency_slot == "Value 4" else Decimal("0"),
        "memo_amount": Decimal("0"),
    }


def balance_journal_lines(
    *,
    bu: BusinessUnit,
    config: BusinessUnitConfig,
    lines: list[dict],
) -> dict:
    """
    Evaluate journal balance across Values 1–4 (and accumulate statistical Memo totals
    with debit/credit sign preserved), applying Automatic conversion-rounding balancing
    only when all safeguards are satisfied. Value 5 is rate-only and never accepts amounts.
    """
    if not lines:
        raise ValidationError("At least two journal lines are required.")

    domain = bu.domain
    sum_v1 = Decimal("0")
    sum_v2 = Decimal("0")
    sum_v3 = Decimal("0")
    sum_v4 = Decimal("0")
    sum_memo = Decimal("0")

    for idx, line in enumerate(lines):
        if line.get("v5_amount") is not None:
            raise ValidationError(
                {f"lines[{idx}].v5_amount": "Value 5 is a rate-only reference currency and cannot carry a transaction amount."}
            )
        if line.get("v1_amount") is not None:
            sum_v1 += quantize_amount(to_decimal(line["v1_amount"], f"lines[{idx}].v1_amount"), config.v1_decimal_places)
        if line.get("v2_amount") is not None:
            v2_code = (line.get("v2_currency_code") or "").strip().upper()
            v2_dp = get_currency_precision(domain, v2_code, fallback=2) if v2_code else 2
            sum_v2 += quantize_amount(to_decimal(line["v2_amount"], f"lines[{idx}].v2_amount"), v2_dp)
        if line.get("v3_amount") is not None:
            sum_v3 += quantize_amount(to_decimal(line["v3_amount"], f"lines[{idx}].v3_amount"), config.v3_decimal_places)
        if line.get("v4_amount") is not None:
            if not config.v4_enabled:
                raise ValidationError({f"lines[{idx}].v4_amount": "Value 4 is disabled on this business unit."})
            v4_code = (line.get("v4_currency_code") or "").strip().upper()
            v4_dp = (
                config.v4_decimal_places
                if config.v4_currency_mode == V4CurrencyMode.FIXED
                else get_currency_precision(domain, v4_code, fallback=config.v4_decimal_places)
            )
            sum_v4 += quantize_amount(to_decimal(line["v4_amount"], f"lines[{idx}].v4_amount"), v4_dp)
        memo_val = _resolve_signed_memo_amount(
            domain=domain,
            bu=bu,
            config=config,
            memo_amount=line.get("memo_amount"),
            account_code=line.get("account_code"),
            debit_credit=line.get("debit_credit"),
        )
        if memo_val is not None:
            sum_memo += memo_val

    # Check Value 2 balance first if V2 Manual balancing is enabled
    if config.v2_balancing_mode == V2BalancingMode.MANUAL and sum_v2 != Decimal("0"):
        raise ValidationError(
            f"Value 2 (Transaction Currency) is out of balance by {sum_v2}; manual balancing is required."
        )

    v3_active = config.v3_value_type == V3ValueType.SECOND_BASE
    v3_auto = v3_active and config.v3_balancing_mode == V3BalancingMode.AUTOMATIC
    v4_active = bool(config.v4_enabled and config.v4_currency_mode != V4CurrencyMode.NOT_DEFINED)
    v4_auto = v4_active and config.v4_currency_mode == V4CurrencyMode.FIXED and config.v4_balancing_mode == V4BalancingMode.AUTOMATIC
    v1_auto = config.v1_balancing_mode == V1BalancingMode.AUTOMATIC

    if not v1_auto and sum_v1 != Decimal("0"):
        raise ValidationError(
            f"Value 1 (Base Currency) is out of balance by {sum_v1}; manual balancing is required."
        )

    if v3_active and not v3_auto and sum_v3 != Decimal("0"):
        raise ValidationError(
            f"Value 3 (Second Base Currency) is out of balance by {sum_v3} and Automatic balancing is disabled."
        )

    if v4_active and config.v4_balancing_mode == V4BalancingMode.MANUAL and sum_v4 != Decimal("0"):
        raise ValidationError(
            f"Value 4 (Fourth Currency) is out of balance by {sum_v4}; manual balancing is required."
        )

    def _v4_blocks_other() -> bool:
        if not v4_active or sum_v4 == Decimal("0"):
            return False
        if config.v4_balancing_mode == V4BalancingMode.NONE:
            return False
        if config.v4_balancing_mode == V4BalancingMode.MANUAL:
            return True
        return not v4_auto or abs(sum_v4) > Decimal(config.v4_rounding_threshold)

    # Cross-currency safeguards across V1, V2, V3, and V4
    if v1_auto and sum_v1 != Decimal("0"):
        if config.v2_post_rule != V2PostRule.UNDEFINED and sum_v2 != Decimal("0"):
            raise ValidationError(
                f"Cannot automatically balance Value 1 while Value 2 does not balance ({sum_v2})."
            )
        if v3_active and (not v3_auto or abs(sum_v3) > Decimal(config.v3_rounding_threshold)) and sum_v3 != Decimal("0"):
            raise ValidationError(
                "Cannot automatically balance Value 1 while Value 3 has a non-rounding imbalance."
            )
        if _v4_blocks_other():
            raise ValidationError(
                "Cannot automatically balance Value 1 while Value 4 has a non-rounding imbalance."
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
        if _v4_blocks_other():
            raise ValidationError(
                "Cannot automatically balance Value 3 while Value 4 has a non-rounding imbalance."
            )

    if v4_auto and sum_v4 != Decimal("0"):
        if config.v2_post_rule != V2PostRule.UNDEFINED and sum_v2 != Decimal("0"):
            raise ValidationError(
                f"Cannot automatically balance Value 4 while Value 2 does not balance ({sum_v2})."
            )
        if not v1_auto and sum_v1 != Decimal("0"):
            raise ValidationError(
                f"Cannot automatically balance Value 4 while Value 1 does not balance ({sum_v1})."
            )
        if v1_auto and abs(sum_v1) > Decimal(config.v1_rounding_threshold):
            raise ValidationError(
                "Cannot automatically balance Value 4 while Value 1 exceeds its rounding threshold."
            )
        if v3_active and (not v3_auto or abs(sum_v3) > Decimal(config.v3_rounding_threshold)) and sum_v3 != Decimal("0"):
            raise ValidationError(
                "Cannot automatically balance Value 4 while Value 3 has a non-rounding imbalance."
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

    if v4_auto and sum_v4 != Decimal("0"):
        generated_lines.append(
            _build_rounding_line(
                domain=domain,
                bu=bu,
                imbalance=sum_v4,
                threshold=Decimal(config.v4_rounding_threshold),
                credit_acct=config.v4_credit_account_code,
                debit_acct=config.v4_debit_account_code,
                currency_slot="Value 4",
                line_count=len(lines),
            )
        )

    final_v1 = sum_v1 + sum(g["v1_amount"] for g in generated_lines)
    final_v3 = sum_v3 + sum(g["v3_amount"] for g in generated_lines)
    final_v4 = sum_v4 + sum(g["v4_amount"] for g in generated_lines)

    initial_totals = {"v1": str(sum_v1), "v2": str(sum_v2), "v3": str(sum_v3)}
    final_totals = {"v1": str(final_v1), "v2": str(sum_v2), "v3": str(final_v3)}
    if config.v4_enabled:
        initial_totals["v4"] = str(sum_v4)
        final_totals["v4"] = str(final_v4)
    if config.memo_enabled:
        initial_totals["memo"] = str(sum_memo)
        final_totals["memo"] = str(sum_memo)

    return {
        "balanced": True,
        "initial_totals": initial_totals,
        "final_totals": final_totals,
        "generated_rounding_lines": [
            {
                **g,
                "v1_amount": str(g["v1_amount"]),
                "v2_amount": str(g["v2_amount"]),
                "v3_amount": str(g["v3_amount"]),
                **({"v4_amount": str(g["v4_amount"])} if config.v4_enabled else {}),
            }
            for g in generated_lines
        ],
    }
