import { useState } from "react";
import { AlertTriangle, Plus } from "lucide-react";
import {
  buaAPI,
  type BUAAccountReference,
  type BUACurrencyCode,
  type BUAValue1Config,
  type BUAValue2Config,
  type BUAValue3Config,
  type BUAValue4Config,
  type BUAValue5Config,
  type BUAMemoConfig,
} from "../../services/api";
import { extractApiError } from "../../lib/buaValidation";
import CustomListbox from "../ui/CustomListbox";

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
        <div className="space-y-2 border border-[#C8CDD2] bg-[#F6F8FC] p-3 text-xs">
          <span className="block font-semibold text-[#287EAD]">Register Reference Account</span>
          {acctErr && <p className="text-red-600">{acctErr}</p>}
          <div className="grid gap-2 sm:grid-cols-3">
            <input
              placeholder="Account Code (e.g. 9900)"
              value={acctCode}
              onChange={(e) => setAcctCode(e.target.value.toUpperCase())}
              className="border border-[#C8CDD2] bg-white px-2 py-1.5 font-mono text-xs outline-none focus:border-[#287EAD]"
            />
            <input
              placeholder="Account Name"
              value={acctName}
              onChange={(e) => setAcctName(e.target.value)}
              className="border border-[#C8CDD2] bg-white px-2 py-1.5 text-xs outline-none focus:border-[#287EAD]"
            />
            <CustomListbox
              ariaLabel="Account Type"
              value={acctType}
              onChange={(val) => setAcctType(val as BUAAccountReference["account_type"])}
              buttonClassName="py-1.5 text-xs"
              options={[
                { value: "EXPENSE", label: "Expense (Rounding)" },
                { value: "REVENUE", label: "Revenue" },
                { value: "ASSET", label: "Asset" },
                { value: "LIABILITY", label: "Liability" },
                { value: "MEMO", label: "Memo (Disallowed for balancing)" },
              ]}
            />
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setShowAcctForm(false)} className="border border-[#C8CDD2] bg-white px-2.5 py-1">
              Cancel
            </button>
            <button
              type="button"
              disabled={!acctCode.trim() || !acctName.trim()}
              onClick={() => void handleCreateAccount()}
              className="bg-[#287EAD] px-3 py-1 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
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

          <div className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Credit Balancing Account {requiresAccounts ? "*" : ""}
            </span>
            <CustomListbox
              ariaLabel="Credit Balancing Account"
              disabled={!canAdmin}
              value={creditAccount}
              onChange={onChangeCredit}
              options={[
                { value: "", label: "Select non-Memo account..." },
                ...nonMemoAccounts.map((a) => ({
                  value: a.account_code,
                  label: `${a.account_code} — ${a.name}`,
                })),
              ]}
            />
            {errors.credit && <span className="mt-1 block text-xs text-red-600">{errors.credit}</span>}
          </div>

          <div className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Debit / Net Balancing Account {requiresAccounts ? "*" : ""}
            </span>
            <CustomListbox
              ariaLabel="Debit / Net Balancing Account"
              disabled={!canAdmin}
              value={debitAccount}
              onChange={onChangeDebit}
              options={[
                { value: "", label: "Select non-Memo account..." },
                ...nonMemoAccounts.map((a) => ({
                  value: a.account_code,
                  label: `${a.account_code} — ${a.name}`,
                })),
              ]}
            />
            {errors.debit && <span className="mt-1 block text-xs text-red-600">{errors.debit}</span>}
          </div>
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
    <div className="mt-2 space-y-2 border border-[#C8CDD2] bg-[#F6F8FC] p-3 text-xs">
      {err && <p className="text-red-600">{err}</p>}
      <div className="grid gap-2 sm:grid-cols-3">
        <input
          maxLength={3}
          placeholder="ISO (e.g. USD)"
          value={code}
          onChange={(e) => setCode(e.target.value.toUpperCase())}
          className="border border-[#C8CDD2] bg-white px-2 py-1.5 font-mono uppercase outline-none focus:border-[#287EAD]"
        />
        <input
          placeholder="Currency Name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="border border-[#C8CDD2] bg-white px-2 py-1.5 outline-none focus:border-[#287EAD]"
        />
        <CustomListbox
          ariaLabel="Currency Decimal Places"
          value={String(dp)}
          onChange={(val) => setDp(Number(val))}
          buttonClassName="py-1.5 text-xs"
          options={[0, 1, 2, 3].map((n) => ({
            value: String(n),
            label: `${n} decimals`,
          }))}
        />
      </div>
      <div className="flex justify-end gap-2">
        <button type="button" onClick={() => setOpen(false)} className="border border-[#C8CDD2] bg-white px-2 py-1">
          Cancel
        </button>
        <button
          type="button"
          disabled={code.trim().length !== 3 || !name.trim()}
          onClick={() => void handleSave()}
          className="bg-[#287EAD] px-3 py-1 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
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

          <div className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Base Currency Code *</span>
            <CustomListbox
              ariaLabel="Base Currency Code"
              disabled={!canAdmin}
              value={form.v1_currency_code}
              onChange={(val) => onChange({ v1_currency_code: val })}
              options={[
                { value: "", label: "Select fixed Base Currency..." },
                ...currencies.map((c) => ({
                  value: c.code,
                  label: `${c.code} — ${c.name} (${c.decimal_places} dp)`,
                })),
              ]}
            />
            {errors.v1_currency_code && <span className="mt-1 block text-xs text-red-600">{errors.v1_currency_code}</span>}
          </div>

          <div className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Base Currency Post Rule *</span>
            <CustomListbox
              ariaLabel="Base Currency Post Rule"
              disabled={!canAdmin}
              value={form.v1_post_rule}
              onChange={(val) => onChange({ v1_post_rule: val as BUAValue1Config["v1_post_rule"] })}
              options={[
                { value: "MUST_ENTER", label: "Must Be Entered" },
                { value: "CALCULATED_IF_NOT_ENTERED", label: "Calculated If Not Entered" },
              ]}
            />
          </div>

          <div className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Base Currency Amount Decimal Places *</span>
            <CustomListbox
              ariaLabel="Base Currency Amount Decimal Places"
              disabled={!canAdmin}
              value={String(form.v1_decimal_places)}
              onChange={(val) => onChange({ v1_decimal_places: Number(val) })}
              options={[0, 1, 2, 3].map((dp) => ({
                value: String(dp),
                label: `${dp} decimal places`,
              }))}
            />
            {errors.v1_decimal_places && <span className="mt-1 block text-xs text-red-600">{errors.v1_decimal_places}</span>}
          </div>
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

          <div className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Other Currency Post Rule *</span>
            <CustomListbox
              ariaLabel="Other Currency Post Rule"
              disabled={!canAdmin}
              value={form.v2_post_rule}
              onChange={(val) => {
                const nextRule = val as BUAValue2Config["v2_post_rule"];
                onChange({
                  v2_post_rule: nextRule,
                  ...(nextRule === "UNDEFINED" ? { v2_balancing_mode: "NONE" } : {}),
                });
              }}
              options={[
                { value: "UNDEFINED", label: "Undefined (No Value 2 permitted)" },
                { value: "ONLY_IF_ENTERED", label: "Only Present If Entered" },
                { value: "CALCULATED_IF_NOT_ENTERED", label: "Calculated If Not Entered" },
              ]}
            />
          </div>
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
          <p className="flex items-start gap-2 text-xs text-red-700">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>Reporting Currency cannot be selected as the Pivot Currency in General Entries.</span>
          </p>
        )}

        <div className="grid gap-4 md:grid-cols-2">
          <div className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Value Type *</span>
            <CustomListbox
              ariaLabel="Value Type"
              disabled={!canAdmin}
              value={form.v3_value_type}
              onChange={(val) => {
                const nextType = val as BUAValue3Config["v3_value_type"];
                onChange({
                  v3_value_type: nextType,
                  v3_post_rule: nextType === "NOT_DEFINED" ? "UNDEFINED" : "ALWAYS_CALCULATED",
                  ...(nextType !== "SECOND_BASE" ? { v3_balancing_mode: "NONE" } : {}),
                });
              }}
              options={[
                { value: "NOT_DEFINED", label: "Not Defined" },
                { value: "SECOND_BASE", label: "Second Base Currency (Parallel Base)" },
                { value: "REPORTING", label: "Reporting Currency" },
              ]}
            />
            {errors.v3_value_type && <span className="mt-1 block text-xs text-red-600">{errors.v3_value_type}</span>}
          </div>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Value 3 Currency Name</span>
            <input
              disabled={!canAdmin || form.v3_value_type === "NOT_DEFINED"}
              value={form.v3_name}
              onChange={(e) => onChange({ v3_name: e.target.value })}
              className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
            />
          </label>

          <div className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Value 3 Currency Code</span>
            <CustomListbox
              ariaLabel="Value 3 Currency Code"
              disabled={!canAdmin || form.v3_value_type === "NOT_DEFINED"}
              value={form.v3_currency_code}
              onChange={(val) => onChange({ v3_currency_code: val })}
              options={[
                { value: "", label: "Select fixed Value 3 currency..." },
                ...currencies.map((c) => ({
                  value: c.code,
                  label: `${c.code} — ${c.name} (${c.decimal_places} dp)`,
                })),
              ]}
            />
            {errors.v3_currency_code && <span className="mt-1 block text-xs text-red-600">{errors.v3_currency_code}</span>}
          </div>

          <div className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Value 3 Post Rule</span>
            <CustomListbox
              ariaLabel="Value 3 Post Rule"
              disabled={!canAdmin || form.v3_value_type === "NOT_DEFINED"}
              value={form.v3_post_rule}
              onChange={(val) => onChange({ v3_post_rule: val as BUAValue3Config["v3_post_rule"] })}
              options={[
                { value: "UNDEFINED", label: "Undefined" },
                { value: "ALWAYS_CALCULATED", label: "Always Calculated" },
              ]}
            />
            {errors.v3_post_rule && <span className="mt-1 block text-xs text-red-600">{errors.v3_post_rule}</span>}
          </div>

          <div className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Value 3 Amount Decimal Places</span>
            <CustomListbox
              ariaLabel="Value 3 Amount Decimal Places"
              disabled={!canAdmin || form.v3_value_type === "NOT_DEFINED"}
              value={String(form.v3_decimal_places)}
              onChange={(val) => onChange({ v3_decimal_places: Number(val) })}
              options={[0, 1, 2, 3].map((dp) => ({
                value: String(dp),
                label: `${dp} decimal places`,
              }))}
            />
            {errors.v3_decimal_places && <span className="mt-1 block text-xs text-red-600">{errors.v3_decimal_places}</span>}
          </div>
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

export function validateValues4ToMemoClient(
  v4: BUAValue4Config,
  v5: BUAValue5Config,
  memo: BUAMemoConfig,
  v2PostRule: string,
  v3ValueType: string,
  hasPostedTransactions: boolean,
  initialV4Enabled: boolean,
  initialV4Mode: string,
  initialV4Dp: number,
  initialV5Enabled: boolean,
  initialMemoEnabled: boolean,
  initialMemoDp: number,
) {
  const e4: Record<string, string> = {};
  const e5: Record<string, string> = {};
  const eMemo: Record<string, string> = {};

  if (v4.v4_enabled) {
    if (v4.v4_currency_mode === "NOT_DEFINED") {
      e4.v4_currency_mode = "Select Fixed or Variable currency mode.";
    }
    if (v4.v4_post_rule === "UNDEFINED") {
      e4.v4_post_rule = "Select a valid Value 4 post rule.";
    }
    if (v4.v4_currency_mode === "FIXED" && v4.v4_currency_code.trim().length !== 3) {
      e4.v4_currency_code = "Fixed Value 4 requires a 3-letter ISO currency code.";
    }
    if (v4.v4_currency_mode === "VARIABLE") {
      if (v4.v4_post_rule === "ALWAYS_CALCULATED") {
        e4.v4_post_rule = "Variable Value 4 cannot use Always Calculated.";
      }
      if (v4.v4_balancing_mode === "AUTOMATIC") {
        e4.v4_balancing_mode = "Variable-set Value 4 balancing only supports None or Manual.";
      }
    }
    if (v4.v4_balancing_mode === "AUTOMATIC" && Number(v4.v4_rounding_threshold) <= 0) {
      e4.threshold = "Rounding threshold must be greater than 0.";
    }
    if (v4.v4_balancing_mode === "MANUAL" || v4.v4_balancing_mode === "AUTOMATIC") {
      if (!v4.v4_credit_account_code.trim()) e4.credit = "Credit balancing account is required.";
      if (!v4.v4_debit_account_code.trim()) e4.debit = "Debit/Net balancing account is required.";
    }
  }
  if (hasPostedTransactions) {
    if (initialV4Enabled && !v4.v4_enabled) {
      e4.v4_enabled = "Cannot disable Value 4 after transactions have been posted.";
    }
    if (initialV4Enabled && v4.v4_currency_mode !== initialV4Mode) {
      e4.v4_currency_mode = "Cannot change Value 4 currency mode after transactions have been posted.";
    }
    if (v4.v4_decimal_places < initialV4Dp) {
      e4.v4_decimal_places = `Cannot reduce decimal places below ${initialV4Dp} after posted transactions.`;
    }
  }

  if (v5.v5_enabled) {
    if (v5.v5_currency_code.trim().length !== 3) {
      e5.v5_currency_code = "Value 5 requires a 3-letter ISO currency code.";
    }
    if (v5.v5_rate_source_value === 2 && v2PostRule === "UNDEFINED") {
      e5.v5_rate_source_value = "Cannot reference Value 2 while Value 2 is Undefined.";
    }
    if (v5.v5_rate_source_value === 3 && v3ValueType === "NOT_DEFINED") {
      e5.v5_rate_source_value = "Cannot reference Value 3 while Value 3 is Not Defined.";
    }
  }
  if (hasPostedTransactions && initialV5Enabled && !v5.v5_enabled) {
    e5.v5_enabled = "Cannot disable Value 5 after transactions have been posted.";
  }

  if (memo.memo_enabled && memo.memo_post_rule === "UNDEFINED") {
    eMemo.memo_post_rule = "Select Optional or Required on Memo Accounts when Memo Value is enabled.";
  }
  if (hasPostedTransactions) {
    if (initialMemoEnabled && !memo.memo_enabled) {
      eMemo.memo_enabled = "Cannot disable Memo Value after transactions have been posted.";
    }
    if (memo.memo_decimal_places < initialMemoDp) {
      eMemo.memo_decimal_places = `Cannot reduce decimal places below ${initialMemoDp} after posted transactions.`;
    }
  }

  return { e4, e5, eMemo };
}

export function Value4Tab({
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
  form: BUAValue4Config;
  currencies: BUACurrencyCode[];
  accounts: BUAAccountReference[];
  organizationId: string;
  businessUnitId: string;
  canAdmin: boolean;
  errors: Record<string, string>;
  onChange: (patch: Partial<BUAValue4Config>) => void;
  onCurrencyCreated: (cc: BUACurrencyCode) => void;
  onAccountCreated: (a: BUAAccountReference) => void;
}) {
  const isVariable = form.v4_currency_mode === "VARIABLE";

  return (
    <div className="space-y-6 p-6">
      <section className="space-y-4 border border-[#C8CDD2] bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2">
          <div>
            <h3 className="text-sm font-bold text-[#182332]">Value 4 — Optional Fourth Currency</h3>
            <p className="text-xs text-slate-600">
              Disabled by default. Supports Fixed or Variable currency with variable-set balancing; cannot serve as Pivot Currency.
            </p>
          </div>
          {canAdmin && <CurrencyQuickAdd organizationId={organizationId} onCurrencyCreated={onCurrencyCreated} />}
        </div>

        <label className="flex items-center gap-2 text-xs font-semibold text-[#182332]">
          <input
            type="checkbox"
            disabled={!canAdmin}
            checked={form.v4_enabled}
            onChange={(e) => {
              const checked = e.target.checked;
              onChange(
                checked
                  ? {
                      v4_enabled: true,
                      v4_currency_mode: form.v4_currency_mode === "NOT_DEFINED" ? "FIXED" : form.v4_currency_mode,
                      v4_post_rule: form.v4_post_rule === "UNDEFINED" ? "ONLY_IF_ENTERED" : form.v4_post_rule,
                    }
                  : {
                      v4_enabled: false,
                      v4_currency_mode: "NOT_DEFINED",
                      v4_currency_code: "",
                      v4_post_rule: "UNDEFINED",
                      v4_balancing_mode: "NONE",
                    },
              );
            }}
          />
          <span>Enable Value 4 Currency on this Business Unit</span>
        </label>
        {errors.v4_enabled && <p className="text-xs text-red-600">{errors.v4_enabled}</p>}

        {!form.v4_enabled ? (
          <p className="text-xs text-slate-500">
            Value 4 is disabled. Enable the checkbox above to configure Fixed or Variable fourth-currency entries.
          </p>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            <div className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Currency Mode *</span>
              <CustomListbox
                ariaLabel="Value 4 Currency Mode"
                disabled={!canAdmin}
                value={form.v4_currency_mode}
                onChange={(val) => {
                  const nextMode = val as BUAValue4Config["v4_currency_mode"];
                  onChange({
                    v4_currency_mode: nextMode,
                    ...(nextMode === "VARIABLE"
                      ? {
                          v4_currency_code: "",
                          ...(form.v4_post_rule === "ALWAYS_CALCULATED"
                            ? { v4_post_rule: "ONLY_IF_ENTERED" }
                            : {}),
                          ...(form.v4_balancing_mode === "AUTOMATIC"
                            ? { v4_balancing_mode: "MANUAL" }
                            : {}),
                        }
                      : {}),
                  });
                }}
                options={[
                  { value: "FIXED", label: "Fixed Currency" },
                  { value: "VARIABLE", label: "Variable Currency (Per Transaction)" },
                ]}
              />
              {errors.v4_currency_mode && <span className="mt-1 block text-xs text-red-600">{errors.v4_currency_mode}</span>}
            </div>

            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Value 4 Currency Name *</span>
              <input
                disabled={!canAdmin}
                value={form.v4_name}
                onChange={(e) => onChange({ v4_name: e.target.value })}
                className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
              />
            </label>

            {!isVariable && (
              <div className="block text-xs">
                <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Fixed Currency Code *</span>
                <CustomListbox
                  ariaLabel="Value 4 Currency Code"
                  disabled={!canAdmin}
                  value={form.v4_currency_code}
                  onChange={(val) => onChange({ v4_currency_code: val })}
                  options={[
                    { value: "", label: "Select fixed Value 4 currency..." },
                    ...currencies.map((c) => ({
                      value: c.code,
                      label: `${c.code} — ${c.name} (${c.decimal_places} dp)`,
                    })),
                  ]}
                />
                {errors.v4_currency_code && <span className="mt-1 block text-xs text-red-600">{errors.v4_currency_code}</span>}
              </div>
            )}

            <div className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Value 4 Post Rule *</span>
              <CustomListbox
                ariaLabel="Value 4 Post Rule"
                disabled={!canAdmin}
                value={form.v4_post_rule}
                onChange={(val) => onChange({ v4_post_rule: val as BUAValue4Config["v4_post_rule"] })}
                options={[
                  { value: "ONLY_IF_ENTERED", label: "Only Present If Entered" },
                  { value: "CALCULATED_IF_NOT_ENTERED", label: "Calculated If Not Entered" },
                  {
                    value: "ALWAYS_CALCULATED",
                    label: "Always Calculated (Fixed Currency Only)",
                    disabled: isVariable,
                  },
                ]}
              />
              {errors.v4_post_rule && <span className="mt-1 block text-xs text-red-600">{errors.v4_post_rule}</span>}
            </div>

            <div className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Decimal Places *</span>
              <CustomListbox
                ariaLabel="Value 4 Decimal Places"
                disabled={!canAdmin}
                value={String(form.v4_decimal_places)}
                onChange={(val) => onChange({ v4_decimal_places: Number(val) })}
                options={[0, 1, 2, 3].map((dp) => ({
                  value: String(dp),
                  label: `${dp} decimal places`,
                }))}
              />
              {errors.v4_decimal_places && <span className="mt-1 block text-xs text-red-600">{errors.v4_decimal_places}</span>}
            </div>
          </div>
        )}
      </section>

      {form.v4_enabled && (
        <BalancingConfigSection
          title={
            isVariable
              ? "Value 4 — Variable-Set Balancing (Manual / None Only)"
              : "Value 4 — Fixed Currency Balancing & Rounding"
          }
          modeOptions={[
            { value: "NONE", label: "None" },
            { value: "MANUAL", label: "Manual (Enforce balanced Value 4 entries)" },
            {
              value: "AUTOMATIC",
              label: "Automatic (Auto-post qualifying rounding for Fixed currency)",
              disabled: isVariable,
            },
          ]}
          mode={form.v4_balancing_mode}
          showThreshold={!isVariable && form.v4_balancing_mode === "AUTOMATIC"}
          requiresAccounts={form.v4_balancing_mode === "MANUAL" || form.v4_balancing_mode === "AUTOMATIC"}
          threshold={form.v4_rounding_threshold}
          creditAccount={form.v4_credit_account_code}
          debitAccount={form.v4_debit_account_code}
          accounts={accounts}
          canAdmin={canAdmin}
          errors={errors}
          onChangeMode={(v) => onChange({ v4_balancing_mode: v as BUAValue4Config["v4_balancing_mode"] })}
          onChangeThreshold={(v) => onChange({ v4_rounding_threshold: v })}
          onChangeCredit={(v) => onChange({ v4_credit_account_code: v })}
          onChangeDebit={(v) => onChange({ v4_debit_account_code: v })}
          organizationId={organizationId}
          businessUnitId={businessUnitId}
          onAccountCreated={onAccountCreated}
        />
      )}
    </div>
  );
}

export function Value5Tab({
  form,
  currencies,
  v2PostRule,
  v3ValueType,
  organizationId,
  canAdmin,
  errors,
  onChange,
  onCurrencyCreated,
}: {
  form: BUAValue5Config;
  currencies: BUACurrencyCode[];
  v2PostRule: string;
  v3ValueType: string;
  organizationId: string;
  canAdmin: boolean;
  errors: Record<string, string>;
  onChange: (patch: Partial<BUAValue5Config>) => void;
  onCurrencyCreated: (cc: BUACurrencyCode) => void;
}) {
  return (
    <div className="space-y-6 p-6">
      <section className="space-y-4 border border-[#C8CDD2] bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2">
          <div>
            <h3 className="text-sm font-bold text-[#182332]">Value 5 — Optional Rate-Only Reference Currency</h3>
            <p className="text-xs text-slate-600">
              Disabled by default. Records an exchange rate reference against the selected source value without storing or balancing a transaction amount.
            </p>
          </div>
          {canAdmin && <CurrencyQuickAdd organizationId={organizationId} onCurrencyCreated={onCurrencyCreated} />}
        </div>

        <label className="flex items-center gap-2 text-xs font-semibold text-[#182332]">
          <input
            type="checkbox"
            disabled={!canAdmin}
            checked={form.v5_enabled}
            onChange={(e) => {
              const checked = e.target.checked;
              onChange(
                checked
                  ? { v5_enabled: true, v5_post_rule: "RATE_ONLY" }
                  : { v5_enabled: false, v5_currency_code: "", v5_post_rule: "UNDEFINED" },
              );
            }}
          />
          <span>Enable Value 5 Rate-Only Reference on this Business Unit</span>
        </label>
        {errors.v5_enabled && <p className="text-xs text-red-600">{errors.v5_enabled}</p>}

        {!form.v5_enabled ? (
          <p className="text-xs text-slate-500">
            Value 5 is disabled. Enable the checkbox above to track an exchange-rate reference without a transaction amount.
          </p>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Value 5 Reference Name *</span>
              <input
                disabled={!canAdmin}
                value={form.v5_name}
                onChange={(e) => onChange({ v5_name: e.target.value })}
                className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
              />
            </label>

            <div className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Reference Currency Code *</span>
              <CustomListbox
                ariaLabel="Value 5 Currency Code"
                disabled={!canAdmin}
                value={form.v5_currency_code}
                onChange={(val) => onChange({ v5_currency_code: val })}
                options={[
                  { value: "", label: "Select reference currency..." },
                  ...currencies.map((c) => ({
                    value: c.code,
                    label: `${c.code} — ${c.name}`,
                  })),
                ]}
              />
              {errors.v5_currency_code && <span className="mt-1 block text-xs text-red-600">{errors.v5_currency_code}</span>}
            </div>

            <div className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Rate Source Value *</span>
              <CustomListbox
                ariaLabel="Value 5 Rate Source Value"
                disabled={!canAdmin}
                value={String(form.v5_rate_source_value)}
                onChange={(val) => onChange({ v5_rate_source_value: Number(val) as 1 | 2 | 3 })}
                options={[
                  { value: "1", label: "Value 1 (Base Currency)" },
                  {
                    value: "2",
                    label: "Value 2 (Transaction Currency)",
                    disabled: v2PostRule === "UNDEFINED",
                  },
                  {
                    value: "3",
                    label: "Value 3 (Second Base / Reporting)",
                    disabled: v3ValueType === "NOT_DEFINED",
                  },
                ]}
              />
              {errors.v5_rate_source_value && (
                <span className="mt-1 block text-xs text-red-600">{errors.v5_rate_source_value}</span>
              )}
            </div>

            <div className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Posting Mode</span>
              <input
                disabled
                value="Rate Reference Only (No Transaction Amount)"
                className="w-full border border-[#C8CDD2] bg-slate-100 px-3 py-2 text-sm text-slate-600"
              />
            </div>
          </div>
        )}
      </section>
    </div>
  );
}

export function MemoTab({
  form,
  canAdmin,
  errors,
  onChange,
}: {
  form: BUAMemoConfig;
  canAdmin: boolean;
  errors: Record<string, string>;
  onChange: (patch: Partial<BUAMemoConfig>) => void;
}) {
  return (
    <div className="space-y-6 p-6">
      <section className="space-y-4 border border-[#C8CDD2] bg-white p-4">
        <div className="border-b border-slate-200 pb-2">
          <h3 className="text-sm font-bold text-[#182332]">Memo Value — Optional Statistical Quantity</h3>
          <p className="text-xs text-slate-600">
            Disabled by default. Captures non-monetary statistical figures (units, hours, headcount) with debit/credit sign preserved (+ debit / − credit) and does not undergo currency conversion or balancing.
          </p>
        </div>

        <label className="flex items-center gap-2 text-xs font-semibold text-[#182332]">
          <input
            type="checkbox"
            disabled={!canAdmin}
            checked={form.memo_enabled}
            onChange={(e) => {
              const checked = e.target.checked;
              onChange(
                checked
                  ? {
                      memo_enabled: true,
                      memo_post_rule: form.memo_post_rule === "UNDEFINED" ? "OPTIONAL" : form.memo_post_rule,
                    }
                  : {
                      memo_enabled: false,
                      memo_post_rule: "UNDEFINED",
                    },
              );
            }}
          />
          <span>Enable Memo Statistical Value on this Business Unit</span>
        </label>
        {errors.memo_enabled && <p className="text-xs text-red-600">{errors.memo_enabled}</p>}

        {!form.memo_enabled ? (
          <p className="text-xs text-slate-500">
            Memo Value is disabled. Enable the checkbox above to capture non-balancing statistical quantities.
          </p>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Memo Value Label *</span>
              <input
                disabled={!canAdmin}
                value={form.memo_name}
                onChange={(e) => onChange({ memo_name: e.target.value })}
                className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
              />
            </label>

            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Unit of Measure Label</span>
              <input
                disabled={!canAdmin}
                maxLength={24}
                placeholder="e.g. Units, Hours, KG"
                value={form.memo_unit_label}
                onChange={(e) => onChange({ memo_unit_label: e.target.value })}
                className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
              />
            </label>

            <div className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Memo Post Rule *</span>
              <CustomListbox
                ariaLabel="Memo Post Rule"
                disabled={!canAdmin}
                value={form.memo_post_rule}
                onChange={(val) => onChange({ memo_post_rule: val as BUAMemoConfig["memo_post_rule"] })}
                options={[
                  { value: "OPTIONAL", label: "Optional Statistical Entry" },
                  { value: "REQUIRED_FOR_MEMO_ACCOUNTS", label: "Required on Memo Accounts" },
                ]}
              />
              {errors.memo_post_rule && <span className="mt-1 block text-xs text-red-600">{errors.memo_post_rule}</span>}
            </div>

            <div className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">Decimal Places *</span>
              <CustomListbox
                ariaLabel="Memo Decimal Places"
                disabled={!canAdmin}
                value={String(form.memo_decimal_places)}
                onChange={(val) => onChange({ memo_decimal_places: Number(val) })}
                options={[0, 1, 2, 3].map((dp) => ({
                  value: String(dp),
                  label: `${dp} decimal places`,
                }))}
              />
              {errors.memo_decimal_places && <span className="mt-1 block text-xs text-red-600">{errors.memo_decimal_places}</span>}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
