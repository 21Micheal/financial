import { useState } from "react";
import { AlertTriangle, Calendar, Info, Lock, Plus } from "lucide-react";
import { clsx } from "../ui/clsx";
import {
  buaAPI,
  type BUABusinessUnitDetail,
  type BUAFinancialCalendar,
  type BUASetupResponse,
} from "../../services/api";
import { formatBUDate, formatBUNumber, type BUADateFormat, type BUAMonthFormat } from "../../lib/buaFormatting";
import { extractApiError } from "../../lib/buaValidation";

export interface GeneralEntriesFormState {
  pivot_currency: 1 | 2 | 3;
  data_access_group_id: string;
  primary_budget_ledger: string;
  purchase_commitment_ledger: string;
  expected_revenue_ledger: string;
  financial_calendar_id: string;
  max_periods: number;
  form_background_color: string;
  allow_duplicate_coa_names: boolean;
  allow_duplicate_customer_names: boolean;
  allow_duplicate_supplier_names: boolean;
  decimal_separator: string;
  thousand_separator: string;
  order_fulfilment_decimal_places: number;
  date_format: BUADateFormat;
  month_format: BUAMonthFormat;
  date_separator: string;
  archive_to_bu_id: string;
  payment_drive_path: string;
}

interface GeneralEntriesTabProps {
  bu: BUABusinessUnitDetail;
  form: GeneralEntriesFormState;
  initialDecimalPlaces: number;
  v2PostRule: string;
  v3ValueType: string;
  dataArchived: boolean;
  archiveFromCode: string | null;
  paymentRestricted: boolean;
  paymentWarnings: string[];
  referenceOptions: BUASetupResponse["reference_options"];
  canAdmin: boolean;
  errors: Record<string, string>;
  onChange: (patch: Partial<GeneralEntriesFormState>) => void;
  onCalendarCreated: (cal: BUAFinancialCalendar) => void;
}

const BUDGET_LEDGERS = ["B", "C", "D", "E", "F", "G", "H", "I", "J", "K"];
const BG_SWATCHES = ["#FFFFFF", "#F4F7FA", "#EEF6FC", "#FFF8E5", "#E6F4EA", "#FEF2F3"];

const THOUSAND_PRESETS = [
  { value: ",", label: "Comma (,)" },
  { value: ".", label: "Period (.)" },
  { value: " ", label: "Space ( )" },
  { value: "'", label: "Apostrophe (')" },
];

export function validateGeneralEntriesClient(
  form: GeneralEntriesFormState,
  opts: {
    v2PostRule: string;
    v3ValueType: string;
    hasPostedTransactions: boolean;
    initialDecimalPlaces: number;
  },
): Record<string, string> {
  const errs: Record<string, string> = {};

  if (![1, 2, 3].includes(form.pivot_currency)) {
    errs.pivot_currency = "Pivot currency must be Value 1, Value 2, or Value 3.";
  } else if (opts.v3ValueType === "REPORTING" && form.pivot_currency === 3) {
    errs.pivot_currency = "Value 3 cannot be pivot when configured as Reporting Currency.";
  } else if (opts.v3ValueType === "SECOND_BASE" && ![1, 3].includes(form.pivot_currency)) {
    errs.pivot_currency = "When Second Base Currency (Value 3) is defined, pivot must be Value 1 or Value 3.";
  } else if (opts.v3ValueType !== "SECOND_BASE" && opts.v2PostRule !== "UNDEFINED" && ![1, 2].includes(form.pivot_currency)) {
    errs.pivot_currency = "With Base and Transaction currencies defined, pivot must be Value 1 or Value 2.";
  }

  if (form.primary_budget_ledger) {
    if (form.purchase_commitment_ledger === form.primary_budget_ledger) {
      errs.purchase_commitment_ledger = "Must not match the Primary Budget Ledger.";
    }
    if (form.expected_revenue_ledger === form.primary_budget_ledger) {
      errs.expected_revenue_ledger = "Must not match the Primary Budget Ledger.";
    }
  }

  if (form.max_periods < 1 || form.max_periods > 999 || !Number.isInteger(form.max_periods)) {
    errs.max_periods = "Maximum periods must be an integer between 1 and 999.";
  }

  if (!/^#[0-9A-Fa-f]{6}$/.test(form.form_background_color)) {
    errs.form_background_color = "Must be a valid 6-digit hex colour (e.g. #FFFFFF).";
  }

  if (form.decimal_separator.length !== 1 || /\d/.test(form.decimal_separator) || form.decimal_separator === " ") {
    errs.decimal_separator = "Must be a single non-numeric character (not a space).";
  }
  if (form.thousand_separator.length !== 1 || /\d/.test(form.thousand_separator)) {
    errs.thousand_separator = "Must be a single non-numeric character (Space is supported).";
  }
  if (form.decimal_separator === form.thousand_separator) {
    errs.thousand_separator = "Thousand separator must differ from Decimal separator.";
  }
  if (form.date_separator.length !== 1 || /\d/.test(form.date_separator)) {
    errs.date_separator = "Date separator must be a single non-numeric character.";
  }

  if (opts.hasPostedTransactions && form.order_fulfilment_decimal_places < opts.initialDecimalPlaces) {
    errs.order_fulfilment_decimal_places = `Cannot reduce below ${opts.initialDecimalPlaces} after transactions have been posted.`;
  }

  if (form.payment_drive_path.includes("..")) {
    errs.payment_drive_path = "Path traversal ('..') is not allowed.";
  }

  return errs;
}

export function GeneralEntriesTab({
  bu,
  form,
  initialDecimalPlaces,
  v2PostRule,
  v3ValueType,
  dataArchived,
  archiveFromCode,
  paymentRestricted,
  paymentWarnings,
  referenceOptions,
  canAdmin,
  errors,
  onChange,
  onCalendarCreated,
}: GeneralEntriesTabProps) {
  const [showCalForm, setShowCalForm] = useState(false);
  const [calCode, setCalCode] = useState("");
  const [calName, setCalName] = useState("");
  const [calYear, setCalYear] = useState(2026);
  const [calPeriods, setCalPeriods] = useState(12);
  const [calErr, setCalErr] = useState("");
  const [calSaving, setCalSaving] = useState(false);

  const selectedCalendar = referenceOptions.financial_calendars.find(
    (c) => c.id === form.financial_calendar_id,
  );
  const effectivePeriods = selectedCalendar ? selectedCalendar.period_count : form.max_periods;

  const isPresetThousand = THOUSAND_PRESETS.some((p) => p.value === form.thousand_separator);

  const handleCreateCalendar = async () => {
    setCalSaving(true);
    setCalErr("");
    try {
      const { data } = await buaAPI.createCalendar({
        organization_id: bu.organization_id,
        code: calCode.trim().toUpperCase(),
        name: calName.trim(),
        fiscal_year: calYear,
        period_count: calPeriods,
        is_active: true,
      });
      onCalendarCreated(data);
      onChange({ financial_calendar_id: data.id });
      setShowCalForm(false);
      setCalCode("");
      setCalName("");
    } catch (err: any) {
      setCalErr(extractApiError(err, "Failed to create Financial Calendar."));
    } finally {
      setCalSaving(false);
    }
  };

  const numberPreview = formatBUNumber(1234567.89123, {
    decimal_separator: form.decimal_separator || ".",
    thousand_separator: form.thousand_separator ?? ",",
    order_fulfilment_decimal_places: form.order_fulfilment_decimal_places,
  });

  const datePreview = formatBUDate("2026-03-05", {
    date_format: form.date_format,
    month_format: form.month_format,
    date_separator: form.date_separator || "/",
  });

  return (
    <div className="space-y-6 p-6">
      {/* 3.2 Pivot Value */}
      <section className="space-y-3 border border-[#C8CDD2] bg-white p-4">
        <div className="border-b border-slate-200 pb-2">
          <h3 className="text-sm font-bold text-[#182332]">Pivot Value</h3>
          <p className="text-xs text-slate-600">
            Select which transaction currency (Value 1, 2, or 3) is used as the conversion pivot. Values 4 and 5
            and Reporting Currency Value 3 cannot be pivot.
          </p>
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          {[
            { value: 1 as const, label: "Value 1 — Base Currency", disabled: false },
            {
              value: 2 as const,
              label: "Value 2 — Transaction Currency",
              disabled: v3ValueType === "SECOND_BASE" || v2PostRule === "UNDEFINED",
            },
            {
              value: 3 as const,
              label: "Value 3 — Second Base Currency",
              disabled: v3ValueType !== "SECOND_BASE",
            },
          ].map((opt) => (
            <label
              key={opt.value}
              className={clsx(
                "flex items-start gap-2 border p-3 text-xs",
                form.pivot_currency === opt.value
                  ? "border-[#287EAD] bg-[#EEF6FC]"
                  : "border-[#C8CDD2] bg-white",
                (!canAdmin || opt.disabled) && "cursor-not-allowed opacity-60",
              )}
            >
              <input
                type="radio"
                name="pivot_currency"
                disabled={!canAdmin || opt.disabled}
                checked={form.pivot_currency === opt.value}
                onChange={() => onChange({ pivot_currency: opt.value })}
                className="mt-0.5"
              />
              <div>
                <span className="block font-semibold text-[#182332]">{opt.label}</span>
                {opt.disabled && (
                  <span className="text-[11px] text-slate-500">
                    Unavailable under current V2 ({v2PostRule}) / V3 ({v3ValueType}) setup.
                  </span>
                )}
              </div>
            </label>
          ))}
        </div>
        {errors.pivot_currency && <p className="text-xs text-red-600">{errors.pivot_currency}</p>}
      </section>

      {/* 3.3 Options */}
      <section className="space-y-4 border border-[#C8CDD2] bg-white p-4">
        <div className="border-b border-slate-200 pb-2">
          <h3 className="text-sm font-bold text-[#182332]">General Options &amp; Ledgers</h3>
          <p className="text-xs text-slate-600">
            Configure budget ledgers (B–K), accounting periods, financial calendar precedence, form appearance, and duplicate-name rules.
          </p>
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Data Access Group Code <span className="font-normal text-slate-400">(Optional)</span>
            </span>
            <select
              disabled={!canAdmin}
              value={form.data_access_group_id}
              onChange={(e) => onChange({ data_access_group_id: e.target.value })}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
            >
              <option value="">None (Unrestricted within role)</option>
              {referenceOptions.data_access_groups.map((dag) => (
                <option key={dag.id} value={dag.id}>
                  {dag.code} — {dag.name}
                </option>
              ))}
            </select>
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Primary Budget Ledger <span className="font-normal text-slate-400">(B–K)</span>
            </span>
            <select
              disabled={!canAdmin}
              value={form.primary_budget_ledger}
              onChange={(e) => onChange({ primary_budget_ledger: e.target.value })}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
            >
              <option value="">Not Assigned</option>
              {BUDGET_LEDGERS.map((code) => (
                <option key={code} value={code}>
                  Ledger {code}
                </option>
              ))}
            </select>
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Purchase Commitment Ledger <span className="font-normal text-slate-400">(≠ Primary)</span>
            </span>
            <select
              disabled={!canAdmin}
              value={form.purchase_commitment_ledger}
              onChange={(e) => onChange({ purchase_commitment_ledger: e.target.value })}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
            >
              <option value="">Not Assigned</option>
              {BUDGET_LEDGERS.map((code) => (
                <option key={code} value={code}>
                  Ledger {code}
                </option>
              ))}
            </select>
            {errors.purchase_commitment_ledger && (
              <span className="mt-1 block text-xs text-red-600">{errors.purchase_commitment_ledger}</span>
            )}
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Expected Revenue Ledger <span className="font-normal text-slate-400">(≠ Primary)</span>
            </span>
            <select
              disabled={!canAdmin}
              value={form.expected_revenue_ledger}
              onChange={(e) => onChange({ expected_revenue_ledger: e.target.value })}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
            >
              <option value="">Not Assigned</option>
              {BUDGET_LEDGERS.map((code) => (
                <option key={code} value={code}>
                  Ledger {code}
                </option>
              ))}
            </select>
            {errors.expected_revenue_ledger && (
              <span className="mt-1 block text-xs text-red-600">{errors.expected_revenue_ledger}</span>
            )}
          </label>
        </div>

        {/* Financial Calendar & Maximum Periods */}
        <div className="grid gap-4 border-t border-slate-100 pt-4 md:grid-cols-2">
          <div>
            <div className="mb-1 flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                Active Financial Calendar <span className="font-normal text-slate-400">(Optional)</span>
              </span>
              {canAdmin && (
                <button
                  type="button"
                  onClick={() => setShowCalForm((v) => !v)}
                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#287EAD] hover:underline"
                >
                  <Plus className="h-3 w-3" />
                  New Calendar
                </button>
              )}
            </div>
            <select
              disabled={!canAdmin}
              value={form.financial_calendar_id}
              onChange={(e) => onChange({ financial_calendar_id: e.target.value })}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
            >
              <option value="">No linked Financial Calendar (use manual Max Periods)</option>
              {referenceOptions.financial_calendars.map((cal) => (
                <option key={cal.id} value={cal.id}>
                  {cal.code} — {cal.name} ({cal.period_count} periods)
                </option>
              ))}
            </select>

            {showCalForm && (
              <div className="mt-2 space-y-2 border border-[#9ECAE8] bg-[#EEF6FC] p-3 text-xs">
                <div className="flex items-center gap-1.5 font-semibold text-[#0B3B60]">
                  <Calendar className="h-3.5 w-3.5" />
                  Create Domain Financial Calendar
                </div>
                {calErr && <p className="text-red-600">{calErr}</p>}
                <div className="grid gap-2 sm:grid-cols-2">
                  <input
                    placeholder="Code (e.g. FY2026)"
                    value={calCode}
                    onChange={(e) => setCalCode(e.target.value.toUpperCase())}
                    className="border border-[#C8CDD2] bg-white px-2 py-1 text-xs"
                  />
                  <input
                    placeholder="Name"
                    value={calName}
                    onChange={(e) => setCalName(e.target.value)}
                    className="border border-[#C8CDD2] bg-white px-2 py-1 text-xs"
                  />
                  <input
                    type="number"
                    placeholder="Year"
                    value={calYear}
                    onChange={(e) => setCalYear(Number(e.target.value))}
                    className="border border-[#C8CDD2] bg-white px-2 py-1 text-xs"
                  />
                  <input
                    type="number"
                    min={1}
                    max={999}
                    placeholder="Periods (1-999)"
                    value={calPeriods}
                    onChange={(e) => setCalPeriods(Number(e.target.value))}
                    className="border border-[#C8CDD2] bg-white px-2 py-1 text-xs"
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setShowCalForm(false)}
                    className="border border-[#C8CDD2] bg-white px-2.5 py-1 text-xs"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={calSaving || !calCode.trim() || !calName.trim()}
                    onClick={() => void handleCreateCalendar()}
                    className="bg-[#287EAD] px-3 py-1 text-xs font-semibold text-white disabled:opacity-50"
                  >
                    {calSaving ? "Saving..." : "Create"}
                  </button>
                </div>
              </div>
            )}
          </div>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Maximum Number of Periods * <span className="font-normal text-slate-400">(1–999)</span>
            </span>
            <input
              type="number"
              min={1}
              max={999}
              disabled={!canAdmin || Boolean(selectedCalendar)}
              value={selectedCalendar ? selectedCalendar.period_count : form.max_periods}
              onChange={(e) => onChange({ max_periods: Number(e.target.value) })}
              className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
            />
            <span className="mt-1 block text-[11px] text-slate-500">
              {selectedCalendar
                ? `Governed by active calendar '${selectedCalendar.name}' (${effectivePeriods} periods take precedence).`
                : "Common values: 12 or 13 monthly, 4 quarterly, 52 weekly, 365 daily."}
            </span>
            {errors.max_periods && <span className="mt-0.5 block text-xs text-red-600">{errors.max_periods}</span>}
          </label>
        </div>

        {/* Form Background Colour & Duplicate Names */}
        <div className="grid gap-4 border-t border-slate-100 pt-4 md:grid-cols-2">
          <div>
            <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
              Form Background Colour *
            </span>
            <div className="flex flex-wrap items-center gap-2">
              {BG_SWATCHES.map((hex) => (
                <button
                  key={hex}
                  type="button"
                  disabled={!canAdmin}
                  onClick={() => onChange({ form_background_color: hex })}
                  style={{ backgroundColor: hex }}
                  className={clsx(
                    "h-7 w-7 border transition",
                    form.form_background_color.toUpperCase() === hex
                      ? "border-[#287EAD] ring-2 ring-[#287EAD]/40"
                      : "border-[#C8CDD2]",
                  )}
                  title={hex}
                />
              ))}
              <input
                type="text"
                maxLength={7}
                disabled={!canAdmin}
                value={form.form_background_color}
                onChange={(e) => onChange({ form_background_color: e.target.value })}
                className="w-24 border border-[#C8CDD2] px-2 py-1 font-mono text-xs uppercase outline-none focus:border-[#287EAD]"
              />
            </div>
            {errors.form_background_color && (
              <span className="mt-1 block text-xs text-red-600">{errors.form_background_color}</span>
            )}
          </div>

          <div className="space-y-1.5 text-xs">
            <span className="block font-semibold uppercase tracking-wide text-slate-600">
              Allow Duplicate Names
            </span>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                disabled={!canAdmin}
                checked={form.allow_duplicate_coa_names}
                onChange={(e) => onChange({ allow_duplicate_coa_names: e.target.checked })}
              />
              <span>Chart of Account codes</span>
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                disabled={!canAdmin}
                checked={form.allow_duplicate_customer_names}
                onChange={(e) => onChange({ allow_duplicate_customer_names: e.target.checked })}
              />
              <span>Customer records</span>
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                disabled={!canAdmin}
                checked={form.allow_duplicate_supplier_names}
                onChange={(e) => onChange({ allow_duplicate_supplier_names: e.target.checked })}
              />
              <span>Supplier records</span>
            </label>
          </div>
        </div>
      </section>

      {/* 3.4 & 3.5 Formatting & Date Details */}
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="space-y-4 border border-[#C8CDD2] bg-white p-4">
          <div className="border-b border-slate-200 pb-2">
            <h3 className="text-sm font-bold text-[#182332]">Number &amp; Order Fulfilment Format</h3>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                Decimal Separator *
              </span>
              <input
                maxLength={1}
                disabled={!canAdmin}
                value={form.decimal_separator}
                onChange={(e) => onChange({ decimal_separator: e.target.value })}
                className="w-full border border-[#C8CDD2] px-3 py-2 font-mono text-sm outline-none focus:border-[#287EAD]"
              />
              {errors.decimal_separator && (
                <span className="mt-1 block text-xs text-red-600">{errors.decimal_separator}</span>
              )}
            </label>

            <div className="text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                Thousand Separator *
              </span>
              <div className="flex gap-2">
                <select
                  disabled={!canAdmin}
                  value={isPresetThousand ? form.thousand_separator : "__CUSTOM__"}
                  onChange={(e) => {
                    if (e.target.value !== "__CUSTOM__") {
                      onChange({ thousand_separator: e.target.value });
                    }
                  }}
                  className="flex-1 border border-[#C8CDD2] bg-white px-2.5 py-2 text-xs outline-none focus:border-[#287EAD]"
                >
                  {THOUSAND_PRESETS.map((p) => (
                    <option key={p.label} value={p.value}>
                      {p.label}
                    </option>
                  ))}
                  {!isPresetThousand && <option value="__CUSTOM__">Custom</option>}
                </select>
                <input
                  maxLength={1}
                  disabled={!canAdmin}
                  aria-label="Custom thousand separator"
                  value={form.thousand_separator}
                  onChange={(e) => onChange({ thousand_separator: e.target.value })}
                  className="w-12 border border-[#C8CDD2] px-2 py-2 text-center font-mono text-sm outline-none focus:border-[#287EAD]"
                />
              </div>
              <span className="mt-1 block text-[11px] text-slate-500">
                Active: {form.thousand_separator === " " ? "[Space]" : `'${form.thousand_separator}'`}
              </span>
              {errors.thousand_separator && (
                <span className="mt-0.5 block text-xs text-red-600">{errors.thousand_separator}</span>
              )}
            </div>
          </div>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Order Fulfilment Decimal Places * <span className="font-normal text-slate-400">(0–5)</span>
            </span>
            <input
              type="number"
              min={bu.has_posted_transactions ? initialDecimalPlaces : 0}
              max={5}
              disabled={!canAdmin}
              value={form.order_fulfilment_decimal_places}
              onChange={(e) => onChange({ order_fulfilment_decimal_places: Number(e.target.value) })}
              className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            />
            {bu.has_posted_transactions && (
              <span className="mt-1 block text-[11px] text-amber-700">
                Posted transactions exist: decimal places cannot be reduced below {initialDecimalPlaces}.
              </span>
            )}
            {errors.order_fulfilment_decimal_places && (
              <span className="mt-0.5 block text-xs text-red-600">{errors.order_fulfilment_decimal_places}</span>
            )}
          </label>

          <div
            className="border border-slate-200 p-2.5 text-xs"
            style={{ backgroundColor: form.form_background_color }}
          >
            <span className="text-slate-500">Live Number Preview: </span>
            <strong className="font-mono text-[#182332]">{numberPreview}</strong>
          </div>
        </section>

        <section className="space-y-4 border border-[#C8CDD2] bg-white p-4">
          <div className="border-b border-slate-200 pb-2">
            <h3 className="text-sm font-bold text-[#182332]">Date Details</h3>
          </div>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Date Format *
            </span>
            <select
              disabled={!canAdmin}
              value={form.date_format}
              onChange={(e) => onChange({ date_format: e.target.value as BUADateFormat })}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            >
              <option value="EUROPEAN">European (DD/MM/YYYY)</option>
              <option value="AMERICAN">American (MM/DD/YYYY)</option>
              <option value="ORIENTAL">Oriental (YYYY/MM/DD)</option>
            </select>
          </label>

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                Month Format *
              </span>
              <select
                disabled={!canAdmin}
                value={form.month_format}
                onChange={(e) => onChange({ month_format: e.target.value as BUAMonthFormat })}
                className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
              >
                <option value="NUMERICAL">Numerical (03)</option>
                <option value="ALPHABETICAL">Alphabetical (Mar)</option>
              </select>
            </label>

            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                Date Separator *
              </span>
              <input
                maxLength={1}
                disabled={!canAdmin}
                value={form.date_separator}
                onChange={(e) => onChange({ date_separator: e.target.value })}
                className="w-full border border-[#C8CDD2] px-3 py-2 font-mono text-sm outline-none focus:border-[#287EAD]"
              />
              {errors.date_separator && (
                <span className="mt-1 block text-xs text-red-600">{errors.date_separator}</span>
              )}
            </label>
          </div>

          <div
            className="border border-slate-200 p-2.5 text-xs"
            style={{ backgroundColor: form.form_background_color }}
          >
            <span className="text-slate-500">Live Date Preview (5 Mar 2026): </span>
            <strong className="font-mono text-[#182332]">{datePreview}</strong>
          </div>
        </section>
      </div>

      {/* 3.6 Archiving & 3.7 Payment */}
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="space-y-3 border border-[#C8CDD2] bg-white p-4">
          <div className="border-b border-slate-200 pb-2">
            <h3 className="text-sm font-bold text-[#182332]">Business Unit Archiving</h3>
            <p className="text-xs text-slate-600">
              1-to-1 pairing between a Live business unit and its Archive destination. Locked once archiving runs.
            </p>
          </div>

          {archiveFromCode ? (
            <div className="border border-[#9ECAE8] bg-[#EEF6FC] p-3 text-xs text-[#0B3B60]">
              This business unit is the designated Archive target originating from Live Business Unit{" "}
              <strong>{archiveFromCode}</strong>.
            </div>
          ) : (
            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                Archive To Business Unit <span className="font-normal text-slate-400">(Optional)</span>
              </span>
              <select
                disabled={!canAdmin || !bu.is_live_environment || dataArchived}
                value={form.archive_to_bu_id}
                onChange={(e) => onChange({ archive_to_bu_id: e.target.value })}
                className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
              >
                <option value="">None</option>
                {referenceOptions.archive_candidates.map((cand) => (
                  <option key={cand.id} value={cand.id}>
                    {cand.code} — {cand.name} ({cand.group_name})
                  </option>
                ))}
              </select>
              {!bu.is_live_environment && (
                <span className="mt-1 block text-[11px] text-slate-500">
                  Only Live business units may define an outgoing Archive destination.
                </span>
              )}
              {dataArchived && (
                <span className="mt-1 block text-[11px] text-amber-700">
                  Archiving has been executed; the Archive From/To link is immutable.
                </span>
              )}
            </label>
          )}

          <div className="flex items-center justify-between border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
            <span className="flex items-center gap-1.5 font-semibold text-slate-700">
              <Lock className="h-3.5 w-3.5 text-slate-400" />
              Data Archived (System-Controlled)
            </span>
            <span
              className={clsx(
                "border px-2 py-0.5 text-[11px] font-semibold",
                dataArchived
                  ? "border-amber-200 bg-amber-50 text-amber-800"
                  : "border-slate-200 bg-white text-slate-600",
              )}
            >
              {dataArchived ? "Yes (Archived)" : "No"}
            </span>
          </div>
        </section>

        <section className="space-y-3 border border-[#C8CDD2] bg-white p-4">
          <div className="border-b border-slate-200 pb-2">
            <h3 className="text-sm font-bold text-[#182332]">Payment File Destination</h3>
            <p className="text-xs text-slate-600">
              Shared network location where generated payment files are written. Restricted from non-admin users.
            </p>
          </div>

          {paymentRestricted ? (
            <div className="flex items-center gap-2 border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
              <Lock className="h-4 w-4 shrink-0 text-slate-400" />
              <span>Filesystem path hidden for non-administrative roles.</span>
            </div>
          ) : (
            <>
              <label className="block text-xs">
                <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                  Payment Drive Path <span className="font-normal text-slate-400">(UNC or Shared Mount)</span>
                </span>
                <input
                  disabled={!canAdmin}
                  maxLength={500}
                  value={form.payment_drive_path}
                  onChange={(e) => onChange({ payment_drive_path: e.target.value })}
                  placeholder="\\fileserver\erp\payments or /mnt/erp/payments"
                  className="w-full border border-[#C8CDD2] px-3 py-2 font-mono text-xs outline-none focus:border-[#287EAD] disabled:bg-slate-100"
                />
                {errors.payment_drive_path && (
                  <span className="mt-1 block text-xs text-red-600">{errors.payment_drive_path}</span>
                )}
              </label>

              {paymentWarnings.map((w, idx) => (
                <div
                  key={idx}
                  className="flex items-start gap-2 border border-amber-200 bg-amber-50 p-2.5 text-[11px] text-amber-900"
                >
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                  <span>{w}</span>
                </div>
              ))}

              <div className="flex items-start gap-2 border border-slate-200 bg-slate-50 p-2.5 text-[11px] text-slate-600">
                <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#287EAD]" />
                <span>
                  Application service account requires <strong>Read &amp; Write</strong> permissions on the target
                  shared directory across all application server nodes.
                </span>
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
