import { useState } from "react";
import { AlertTriangle, Plus } from "lucide-react";
import {
  buaAPI,
  type BUAAccountReference,
  type BUACurrencyCode,
  type BUAValue1Config,
  type BUAValue2Config,
  type BUAValue3Config,
} from "../../services/api";
import { extractApiError } from "../../lib/buaValidation";

interface BalancingSectionProps {
  title: string;
  modeOptions: { value: string; label: string; disabled?: boolean }[];
  mode: string;
  showThreshold: boolean;
  requiresAccounts: boolean;
  threshold?: string;
  creditAccount: string;
  debitAccount: string;
  accounts: BUAAccountReference[];
  canAdmin: boolean;
  errors: { threshold?: string; credit?: string; debit?: string };
  onChangeMode: (val: string) => void;
  onChangeThreshold?: (val: string) => void;
  onChangeCredit: (val: string) => void;
  onChangeDebit: (val: string) => void;
  organizationId: string;
  businessUnitId: string;
  onAccountCreated: (acct: BUAAccountReference) => void;
}

function BalancingConfigSection({
  title,
  modeOptions,
  mode,
  showThreshold,
  requiresAccounts,
  threshold,
  creditAccount,
  debitAccount,
  accounts,
  canAdmin,
  errors,
  onChangeMode,
  onChangeThreshold,
  onChangeCredit,
  onChangeDebit,
  organizationId,
  businessUnitId,
  onAccountCreated,
}: BalancingSectionProps) {
  const [showAcctForm, setShowAcctForm] = useState(false);
  const [acctCode, setAcctCode] = useState("");
  const [acctName, setAcctName] = useState("");
  const [acctType, setAcctType] = useState<BUAAccountReference["account_type"]>("EXPENSE");
  const [acctErr, setAcctErr] = useState("");

  const nonMemoAccounts = accounts.filter((a) => !a.is_memo && a.account_type !== "MEMO" && a.is_active);

  const handleCreateAccount = async () => {
    setAcctErr("");
    try {
      const { data } = await buaAPI.createAccountReference({
        organization_id: organizationId,
        business_unit_id: businessUnitId,
        account_code: acctCode.trim().toUpperCase(),
        name: acctName.trim(),
        account_type: acctType,
        is_memo: acctType === "MEMO",
      });
      onAccountCreated(data);
      setShowAcctForm(false);
      setAcctCode("");
      setAcctName("");
    } catch (err: any) {
      setAcctErr(extractApiError(err, "Failed to add account."));
    }
  };

  return (
    <section className="space-y-4 border border-[#C8CDD2] bg-white p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2">
        <div>
          <h3 className="text-sm font-bold text-[#182332]">{title}</h3>
          <p className="text-xs text-slate-600">
            Automatic balancing applies only to qualifying conversion-rounding differences and requires active non-Memo accounts.
          </p>
        </div>
        {canAdmin && (
          <button
            type="button"
            onClick={() => setShowAcctForm((v) => !v)}
            className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#287EAD] hover:underline"
          >
            <Plus className="h-3 w-3" />
            Register Balancing Account
          </button>
        )}
      </div>

      {showAcctForm && (
        <div className="space-y-2 border border-[#9ECAE8] bg-[#EEF6FC] p-3 text-xs">
          <span className="block font-semibold text-[#0B3B60]">Register Reference Account</span>
          {acctErr && <p className="text-red-600">{acctErr}</p>}
          <div className="grid gap-2 sm:grid-cols-3">
            <input
              placeholder="Account Code (e.g. 9900)"
              value={acctCode}
              onChange={(e) => setAcctCode(e.target.value.toUpperCase())}
              className="border border-[#C8CDD2] bg-white px-2 py-1 font-mono text-xs"
            />
            <input
              placeholder="Account Name"
              value={acctName}
              onChange={(e) => setAcctName(e.target.value)}
              className="border border-[#C8CDD2] bg-white px-2 py-1 text-xs"
            />
            <select
              value={acctType}
              onChange={(e) => setAcctType(e.target.value as BUAAccountReference["account_type"])}
              className="border border-[#C8CDD2] bg-white px-2 py-1 text-xs"
            >
              <option value="EXPENSE">Expense (Rounding)</option>
              <option value="REVENUE">Revenue</option>
              <option value="ASSET">Asset</option>
              <option value="LIABILITY">Liability</option>
              <option value="MEMO">Memo (Disallowed for balancing)</option>
            </select>
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setShowAcctForm(false)} className="border border-[#C8CDD2] bg-white px-2.5 py-1">
              Cancel
            </button>
            <button
              type="button"
              disabled={!acctCode.trim() || !acctName.trim()}
              onClick={() => void handleCreateAccount()}
              className="bg-[#287EAD] px-3 py-1 font-semibold text-white disabled:opacity-50"
            >
              Save Account
            </button>
          </div>
        </div>
      )}

      <div className="grid gap-3 sm:grid-cols-2">
        {modeOptions.map((opt) => (
          <label
            key={opt.value}
            className="flex items-center gap-2 border border-[#C8CDD2] px-3 py-2 text-xs"
          >
            <input
              type="radio"
              disabled={!canAdmin || opt.disabled}
              checked={mode === opt.value}
              onChange={() => onChangeMode(opt.value)}
            />
            <span className="font-semibold text-[#182332]">{opt.label}</span>
          </label>
        ))}
      </div>

      {(showThreshold || requiresAccounts) && (
        <div className="grid gap-4 border-t border-slate-100 pt-3 md:grid-cols-3">
          {showThreshold && onChangeThreshold && (
            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                Rounding Threshold *
              </span>
              <input
                type="number"
                step="0.0001"
                min="0"
                disabled={!canAdmin}
                value={threshold || "0.0000"}
                onChange={(e) => onChangeThreshold(e.target.value)}
                className="w-full border border-[#C8CDD2] px-3 py-2 font-mono text-sm outline-none focus:border-[#287EAD]"
              />
              {errors.threshold && <span className="mt-1 block text-xs text-red-600">{errors.threshold}</span>}
            </label>
          )}

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Credit Balancing Account {requiresAccounts ? "*" : ""}
            </span>
            <select
              disabled={!canAdmin}
              value={creditAccount}
              onChange={(e) => onChangeCredit(e.target.value)}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            >
              <option value="">Select non-Memo account...</option>
              {nonMemoAccounts.map((a) => (
                <option key={a.id} value={a.account_code}>
                  {a.account_code} — {a.name}
                </option>
              ))}
            </select>
            {errors.credit && <span className="mt-1 block text-xs text-red-600">{errors.credit}</span>}
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Debit / Net Balancing Account {requiresAccounts ? "*" : ""}
            </span>
            <select
              disabled={!canAdmin}
              value={debitAccount}
              onChange={(e) => onChangeDebit(e.target.value)}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            >
              <option value="">Select non-Memo account...</option>
              {nonMemoAccounts.map((a) => (
                <option key={a.id} value={a.account_code}>
                  {a.account_code} — {a.name}
                </option>
              ))}
            </select>
            {errors.debit && <span className="mt-1 block text-xs text-red-600">{errors.debit}</span>}
          </label>
        </div>
      )}
    </section>
  );
}

interface CurrencyQuickAddProps {
  organizationId: string;
  onCurrencyCreated: (cc: BUACurrencyCode) => void;
}

function CurrencyQuickAdd({ organizationId, onCurrencyCreated }: CurrencyQuickAddProps) {
  const [open, setOpen] = useState(false);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [dp, setDp] = useState(2);
  const [err, setErr] = useState("");

  const handleSave = async () => {
    setErr("");
    try {
      const { data } = await buaAPI.createCurrencyCode({
        organization_id: organizationId,
        code: code.trim().toUpperCase(),
        name: name.trim(),
        decimal_places: dp,
      });
      onCurrencyCreated(data);
      setOpen(false);
      setCode("");
      setName("");
    } catch (e: any) {
      setErr(extractApiError(e, "Failed to create currency code."));
    }
  };

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#287EAD] hover:underline"
      >
        <Plus className="h-3 w-3" />
        Add Domain Currency Code
      </button>
    );
  }

  return (
    <div className="mt-2 space-y-2 border border-[#9ECAE8] bg-[#EEF6FC] p-3 text-xs">
      {err && <p className="text-red-600">{err}</p>}
      <div className="grid gap-2 sm:grid-cols-3">
        <input
          maxLength={3}
          placeholder="ISO (e.g. USD)"
          value={code}
          onChange={(e) => setCode(e.target.value.toUpperCase())}
          className="border border-[#C8CDD2] bg-white px-2 py-1 font-mono uppercase"
        />
        <input
          placeholder="Currency Name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="border border-[#C8CDD2] bg-white px-2 py-1"
        />
        <select
          value={dp}
          onChange={(e) => setDp(Number(e.target.value))}
          className="border border-[#C8CDD2] bg-white px-2 py-1"
        >
          {[0, 1, 2, 3].map((n) => (
            <option key={n} value={n}>{n} decimals</option>
          ))}
        </select>
      </div>
      <div className="flex justify-end gap-2">
        <button type="button" onClick={() => setOpen(false)} className="border border-[#C8CDD2] bg-white px-2 py-1">
          Cancel
        </button>
        <button
          type="button"
          disabled={code.trim().length !== 3 || !name.trim()}
          onClick={() => void handleSave()}
          className="bg-[#287EAD] px-3 py-1 font-semibold text-white disabled:opacity-50"
        >
          Save Currency
        </button>
      </div>
    </div>
  );
}

export function validateValues1To3Client(
  v1: BUAValue1Config,
  v2: BUAValue2Config,
  v3: BUAValue3Config,
  pivotCurrency: number,
  hasPostedTransactions: boolean,
  initialV1Dp: number,
  initialV3Dp: number,
) {
  const e1: Record<string, string> = {};
  const e2: Record<string, string> = {};
  const e3: Record<string, string> = {};

  if (!v1.v1_currency_code) {
    e1.v1_currency_code = "Base Currency is mandatory.";
  }
  if (hasPostedTransactions && v1.v1_decimal_places < initialV1Dp) {
    e1.v1_decimal_places = `Cannot reduce below ${initialV1Dp} after transactions are posted.`;
  }
  if (v1.v1_balancing_mode === "AUTOMATIC") {
    if (Number(v1.v1_rounding_threshold) <= 0) {
      e1.threshold = "Rounding threshold must be > 0.";
    }
    if (!v1.v1_credit_account_code) e1.credit = "Credit balancing account is required.";
    if (!v1.v1_debit_account_code) e1.debit = "Debit/Net balancing account is required.";
  }

  if (v2.v2_post_rule === "UNDEFINED" && v2.v2_balancing_mode !== "NONE") {
    e2.v2_balancing_mode = "Balancing must be None when Value 2 is Undefined.";
  }
  if (v2.v2_balancing_mode === "MANUAL") {
    if (!v2.v2_credit_account_code) e2.credit = "Credit balancing account is required.";
    if (!v2.v2_debit_account_code) e2.debit = "Debit/Net balancing account is required.";
  }

  if (v3.v3_value_type !== "NOT_DEFINED") {
    if (!v3.v3_currency_code) e3.v3_currency_code = "Value 3 Currency Code is required.";
    if (v3.v3_value_type === "REPORTING" && pivotCurrency === 3) {
      e3.v3_value_type = "Reporting Currency cannot be selected as Pivot in General Entries.";
    }
    if (v3.v3_value_type === "SECOND_BASE" && v3.v3_post_rule !== "ALWAYS_CALCULATED") {
      e3.v3_post_rule = "Second Base Currency must use Always Calculated post rule.";
    }
    if (hasPostedTransactions && v3.v3_decimal_places < initialV3Dp) {
      e3.v3_decimal_places = `Cannot reduce below ${initialV3Dp} after transactions are posted.`;
    }
    if (v3.v3_balancing_mode === "AUTOMATIC") {
      if (v3.v3_value_type !== "SECOND_BASE") {
        e3.v3_balancing_mode = "Automatic balancing is only available for Second Base Currency.";
      }
      if (Number(v3.v3_rounding_threshold) <= 0) e3.threshold = "Rounding threshold must be > 0.";
      if (!v3.v3_credit_account_code) e3.credit = "Credit balancing account is required.";
      if (!v3.v3_debit_account_code) e3.debit = "Debit/Net balancing account is required.";
    }
  }

  return { e1, e2, e3 };
}

export function Value1Tab({
  form,
  currencies,
  accounts,
  organizationId,
  businessUnitId,
  canAdmin,
  errors,
  onChange,
  onCurrencyCreated,
  onAccountCreated,
}: {
  form: BUAValue1Config;
  currencies: BUACurrencyCode[];
  accounts: BUAAccountReference[];
  organizationId: string;
  businessUnitId: string;
  canAdmin: boolean;
  errors: Record<string, string>;
  onChange: (patch: Partial<BUAValue1Config>) => void;
  onCurrencyCreated: (cc: BUACurrencyCode) => void;
  onAccountCreated: (a: BUAAccountReference) => void;
}) {
  return (
    <div className="space-y-6 p-6">
      <section className="space-y-4 border border-[#C8CDD2] bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2">
          <div>
            <h3 className="text-sm font-bold text-[#182332]">Value 1 — Base Currency (General)</h3>
            <p className="text-xs text-slate-600">Fixed book currency for this business unit (mandatory).</p>
          </div>
          {canAdmin && <CurrencyQuickAdd organizationId={organizationId} onCurrencyCreated={onCurrencyCreated} />}
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Base Currency Name *</span>
            <input
              disabled={!canAdmin}
              value={form.v1_name}
              onChange={(e) => onChange({ v1_name: e.target.value })}
              className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            />
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Base Currency Code *</span>
            <select
              disabled={!canAdmin}
              value={form.v1_currency_code}
              onChange={(e) => onChange({ v1_currency_code: e.target.value })}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 font-mono text-sm outline-none focus:border-[#287EAD]"
            >
              <option value="">Select fixed Base Currency...</option>
              {currencies.map((c) => (
                <option key={c.id} value={c.code}>
                  {c.code} — {c.name} ({c.decimal_places} dp)
                </option>
              ))}
            </select>
            {errors.v1_currency_code && <span className="mt-1 block text-xs text-red-600">{errors.v1_currency_code}</span>}
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Base Currency Post Rule *</span>
            <select
              disabled={!canAdmin}
              value={form.v1_post_rule}
              onChange={(e) => onChange({ v1_post_rule: e.target.value as BUAValue1Config["v1_post_rule"] })}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            >
              <option value="MUST_ENTER">Must Be Entered</option>
              <option value="CALCULATED_IF_NOT_ENTERED">Calculated If Not Entered</option>
            </select>
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Base Currency Amount Decimal Places *</span>
            <select
              disabled={!canAdmin}
              value={form.v1_decimal_places}
              onChange={(e) => onChange({ v1_decimal_places: Number(e.target.value) })}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            >
              {[0, 1, 2, 3].map((dp) => (
                <option key={dp} value={dp}>{dp} decimal places</option>
              ))}
            </select>
            {errors.v1_decimal_places && <span className="mt-1 block text-xs text-red-600">{errors.v1_decimal_places}</span>}
          </label>
        </div>
      </section>

      <BalancingConfigSection
        title="Value 1 — Amount Balancing & Rounding Details"
        modeOptions={[
          { value: "MANUAL", label: "Manual (Operators balance journals manually)" },
          { value: "AUTOMATIC", label: "Automatic (Auto-post qualifying conversion rounding)" },
        ]}
        mode={form.v1_balancing_mode}
        showThreshold={form.v1_balancing_mode === "AUTOMATIC"}
        requiresAccounts={form.v1_balancing_mode === "AUTOMATIC"}
        threshold={form.v1_rounding_threshold}
        creditAccount={form.v1_credit_account_code}
        debitAccount={form.v1_debit_account_code}
        accounts={accounts}
        canAdmin={canAdmin}
        errors={errors}
        onChangeMode={(v) => onChange({ v1_balancing_mode: v as BUAValue1Config["v1_balancing_mode"] })}
        onChangeThreshold={(v) => onChange({ v1_rounding_threshold: v })}
        onChangeCredit={(v) => onChange({ v1_credit_account_code: v })}
        onChangeDebit={(v) => onChange({ v1_debit_account_code: v })}
        organizationId={organizationId}
        businessUnitId={businessUnitId}
        onAccountCreated={onAccountCreated}
      />
    </div>
  );
}

export function Value2Tab({
  form,
  accounts,
  organizationId,
  businessUnitId,
  canAdmin,
  errors,
  onChange,
  onAccountCreated,
}: {
  form: BUAValue2Config;
  accounts: BUAAccountReference[];
  organizationId: string;
  businessUnitId: string;
  canAdmin: boolean;
  errors: Record<string, string>;
  onChange: (patch: Partial<BUAValue2Config>) => void;
  onAccountCreated: (a: BUAAccountReference) => void;
}) {
  return (
    <div className="space-y-6 p-6">
      <section className="space-y-4 border border-[#C8CDD2] bg-white p-4">
        <div className="border-b border-slate-200 pb-2">
          <h3 className="text-sm font-bold text-[#182332]">Value 2 — Transaction Currency (General)</h3>
          <p className="text-xs text-slate-600">
            Variable per transaction. When Calculated If Not Entered is active and no currency code is entered, falls back to Base Currency.
          </p>
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Other Currency Name *</span>
            <input
              disabled={!canAdmin}
              value={form.v2_name}
              onChange={(e) => onChange({ v2_name: e.target.value })}
              className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            />
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Other Currency Post Rule *</span>
            <select
              disabled={!canAdmin}
              value={form.v2_post_rule}
              onChange={(e) => {
                const nextRule = e.target.value as BUAValue2Config["v2_post_rule"];
                onChange({
                  v2_post_rule: nextRule,
                  ...(nextRule === "UNDEFINED" ? { v2_balancing_mode: "NONE" } : {}),
                });
              }}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            >
              <option value="UNDEFINED">Undefined (No Value 2 permitted)</option>
              <option value="ONLY_IF_ENTERED">Only Present If Entered</option>
              <option value="CALCULATED_IF_NOT_ENTERED">Calculated If Not Entered</option>
            </select>
          </label>
        </div>
      </section>

      <BalancingConfigSection
        title="Value 2 — Amount Balancing & Balancing Accounts"
        modeOptions={[
          { value: "NONE", label: "None" },
          { value: "MANUAL", label: "Manual", disabled: form.v2_post_rule === "UNDEFINED" },
        ]}
        mode={form.v2_balancing_mode}
        showThreshold={false}
        requiresAccounts={form.v2_balancing_mode === "MANUAL"}
        creditAccount={form.v2_credit_account_code}
        debitAccount={form.v2_debit_account_code}
        accounts={accounts}
        canAdmin={canAdmin}
        errors={errors}
        onChangeMode={(v) => onChange({ v2_balancing_mode: v as BUAValue2Config["v2_balancing_mode"] })}
        onChangeCredit={(v) => onChange({ v2_credit_account_code: v })}
        onChangeDebit={(v) => onChange({ v2_debit_account_code: v })}
        organizationId={organizationId}
        businessUnitId={businessUnitId}
        onAccountCreated={onAccountCreated}
      />
    </div>
  );
}

export function Value3Tab({
  form,
  pivotCurrency,
  currencies,
  accounts,
  organizationId,
  businessUnitId,
  canAdmin,
  errors,
  onChange,
  onCurrencyCreated,
  onAccountCreated,
}: {
  form: BUAValue3Config;
  pivotCurrency: number;
  currencies: BUACurrencyCode[];
  accounts: BUAAccountReference[];
  organizationId: string;
  businessUnitId: string;
  canAdmin: boolean;
  errors: Record<string, string>;
  onChange: (patch: Partial<BUAValue3Config>) => void;
  onCurrencyCreated: (cc: BUACurrencyCode) => void;
  onAccountCreated: (a: BUAAccountReference) => void;
}) {
  return (
    <div className="space-y-6 p-6">
      <section className="space-y-4 border border-[#C8CDD2] bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2">
          <div>
            <h3 className="text-sm font-bold text-[#182332]">Value 3 — Second Base or Reporting Currency</h3>
            <p className="text-xs text-slate-600">
              Fixed parallel base or reporting currency. Reporting currencies cannot be selected as Pivot.
            </p>
          </div>
          {canAdmin && <CurrencyQuickAdd organizationId={organizationId} onCurrencyCreated={onCurrencyCreated} />}
        </div>

        {form.v3_value_type === "REPORTING" && pivotCurrency === 3 && (
          <div className="flex items-start gap-2 border border-red-200 bg-red-50 p-2.5 text-xs text-red-800">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>Reporting Currency cannot be selected as the Pivot Currency in General Entries.</span>
          </div>
        )}

        <div className="grid gap-4 md:grid-cols-2">
          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Value Type *</span>
            <select
              disabled={!canAdmin}
              value={form.v3_value_type}
              onChange={(e) => {
                const nextType = e.target.value as BUAValue3Config["v3_value_type"];
                onChange({
                  v3_value_type: nextType,
                  v3_post_rule: nextType === "NOT_DEFINED" ? "UNDEFINED" : "ALWAYS_CALCULATED",
                  ...(nextType !== "SECOND_BASE" ? { v3_balancing_mode: "NONE" } : {}),
                });
              }}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            >
              <option value="NOT_DEFINED">Not Defined</option>
              <option value="SECOND_BASE">Second Base Currency (Parallel Base)</option>
              <option value="REPORTING">Reporting Currency</option>
            </select>
            {errors.v3_value_type && <span className="mt-1 block text-xs text-red-600">{errors.v3_value_type}</span>}
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Value 3 Currency Name</span>
            <input
              disabled={!canAdmin || form.v3_value_type === "NOT_DEFINED"}
              value={form.v3_name}
              onChange={(e) => onChange({ v3_name: e.target.value })}
              className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
            />
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Value 3 Currency Code</span>
            <select
              disabled={!canAdmin || form.v3_value_type === "NOT_DEFINED"}
              value={form.v3_currency_code}
              onChange={(e) => onChange({ v3_currency_code: e.target.value })}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 font-mono text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
            >
              <option value="">Select fixed Value 3 currency...</option>
              {currencies.map((c) => (
                <option key={c.id} value={c.code}>
                  {c.code} — {c.name} ({c.decimal_places} dp)
                </option>
              ))}
            </select>
            {errors.v3_currency_code && <span className="mt-1 block text-xs text-red-600">{errors.v3_currency_code}</span>}
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Value 3 Post Rule</span>
            <select
              disabled={!canAdmin || form.v3_value_type === "NOT_DEFINED"}
              value={form.v3_post_rule}
              onChange={(e) => onChange({ v3_post_rule: e.target.value as BUAValue3Config["v3_post_rule"] })}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
            >
              <option value="UNDEFINED">Undefined</option>
              <option value="ALWAYS_CALCULATED">Always Calculated</option>
            </select>
            {errors.v3_post_rule && <span className="mt-1 block text-xs text-red-600">{errors.v3_post_rule}</span>}
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Value 3 Amount Decimal Places</span>
            <select
              disabled={!canAdmin || form.v3_value_type === "NOT_DEFINED"}
              value={form.v3_decimal_places}
              onChange={(e) => onChange({ v3_decimal_places: Number(e.target.value) })}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
            >
              {[0, 1, 2, 3].map((dp) => (
                <option key={dp} value={dp}>{dp} decimal places</option>
              ))}
            </select>
            {errors.v3_decimal_places && <span className="mt-1 block text-xs text-red-600">{errors.v3_decimal_places}</span>}
          </label>
        </div>
      </section>

      <BalancingConfigSection
        title="Value 3 — Amount Balancing (Second Base Currency)"
        modeOptions={[
          { value: "NONE", label: "None" },
          {
            value: "AUTOMATIC",
            label: "Automatic (Available for Second Base Currency)",
            disabled: form.v3_value_type !== "SECOND_BASE",
          },
        ]}
        mode={form.v3_balancing_mode}
        showThreshold={form.v3_balancing_mode === "AUTOMATIC"}
        requiresAccounts={form.v3_balancing_mode === "AUTOMATIC"}
        threshold={form.v3_rounding_threshold}
        creditAccount={form.v3_credit_account_code}
        debitAccount={form.v3_debit_account_code}
        accounts={accounts}
        canAdmin={canAdmin}
        errors={errors}
        onChangeMode={(v) => onChange({ v3_balancing_mode: v as BUAValue3Config["v3_balancing_mode"] })}
        onChangeThreshold={(v) => onChange({ v3_rounding_threshold: v })}
        onChangeCredit={(v) => onChange({ v3_credit_account_code: v })}
        onChangeDebit={(v) => onChange({ v3_debit_account_code: v })}
        organizationId={organizationId}
        businessUnitId={businessUnitId}
        onAccountCreated={onAccountCreated}
      />
    </div>
  );
}
