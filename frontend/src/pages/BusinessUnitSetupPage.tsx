import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ArrowLeft, Building2, Lock, Save } from "lucide-react";
import { clsx } from "../components/ui/clsx";
import CustomListbox from "../components/ui/CustomListbox";
import { ToastContainer, useToast } from "../components/ui/Toast";
import { BUALayout } from "../components/bua/BUALayout";
import {
  GeneralEntriesTab,
  validateGeneralEntriesClient,
  type GeneralEntriesFormState,
} from "../components/bua/GeneralEntriesTab";
import {
  MemoTab,
  Value1Tab,
  Value2Tab,
  Value3Tab,
  Value4Tab,
  Value5Tab,
  validateValues1To3Client,
  validateValues4ToMemoClient,
} from "../components/bua/CurrencyValuesTabs";
import { DataAccessTab } from "../components/bua/DataAccessTab";
import { BusinessUnitIdentitySection } from "../components/bua/BusinessUnitIdentitySection";
import {
  buaAPI,
  type BUAAccountReference,
  type BUABusinessUnitDetail,
  type BUACurrencyCode,
  type BUADataAccessContext,
  type BUAFinancialCalendar,
  type BUAGroupNode,
  type BUAMemoConfig,
  type BUASetupResponse,
  type BUASetupStatus,
  type BUAValue1Config,
  type BUAValue2Config,
  type BUAValue3Config,
  type BUAValue4Config,
  type BUAValue5Config,
} from "../services/api";
import { extractApiError } from "../lib/buaValidation";
import { useAuthStore } from "../store/authStore";

const SETUP_TABS = [
  { id: "header", label: "1. Header Information", implemented: true },
  { id: "identity", label: "BUN & Addresses", implemented: true },
  { id: "general", label: "2. General Entries", implemented: true },
  { id: "value1", label: "3. Value 1 Entries", implemented: true },
  { id: "value2", label: "4. Value 2 Entries", implemented: true },
  { id: "value3", label: "5. Value 3 Entries", implemented: true },
  { id: "value4", label: "6. Value 4 Entries", implemented: true },
  { id: "value5", label: "7. Value 5 Entries", implemented: true },
  { id: "memo", label: "8. Memo Value Entries", implemented: true },
  { id: "data_access", label: "9. Data Access", implemented: true },
];

function toGeneralFormState(ge: BUASetupResponse["general_entries"]): GeneralEntriesFormState {
  return {
    pivot_currency: ge.pivot_currency,
    data_access_group_id: ge.data_access_group_id || "",
    primary_budget_ledger: ge.primary_budget_ledger || "",
    purchase_commitment_ledger: ge.purchase_commitment_ledger || "",
    expected_revenue_ledger: ge.expected_revenue_ledger || "",
    financial_calendar_id: ge.financial_calendar_id || "",
    max_periods: ge.max_periods,
    form_background_color: ge.form_background_color || "#FFFFFF",
    allow_duplicate_coa_names: ge.allow_duplicate_coa_names,
    allow_duplicate_customer_names: ge.allow_duplicate_customer_names,
    allow_duplicate_supplier_names: ge.allow_duplicate_supplier_names,
    decimal_separator: ge.decimal_separator || ".",
    thousand_separator: ge.thousand_separator ?? ",",
    order_fulfilment_decimal_places: ge.order_fulfilment_decimal_places,
    date_format: ge.date_format,
    month_format: ge.month_format,
    date_separator: ge.date_separator || "/",
    archive_to_bu_id: ge.archive_to_bu_id || "",
    payment_drive_path: ge.payment_drive_path || "",
  };
}

export default function BusinessUnitSetupPage() {
  const { buId } = useParams<{ buId: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { user, logout } = useAuthStore();
  const canAdmin = user?.role === "platform_admin" || user?.role === "admin";

  const initialTabParam = searchParams.get("tab") || "header";
  const [setupData, setSetupData] = useState<BUASetupResponse | null>(null);
  const [groups, setGroups] = useState<BUAGroupNode[]>([]);
  const [selectedTab, setSelectedTab] = useState(
    SETUP_TABS.some((t) => t.id === initialTabParam) ? initialTabParam : "header",
  );
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const { toasts, push: pushToast, dismiss: dismissToast } = useToast();

  // Tab 1: Header state
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [groupId, setGroupId] = useState("");
  const [languageDesc, setLanguageDesc] = useState("English");
  const [sscActive, setSscActive] = useState(false);
  const [setupStatus, setSetupStatus] = useState<BUASetupStatus>("DRAFT");
  const [comment, setComment] = useState("");

  // Tab 2: General Entries state
  const [generalForm, setGeneralForm] = useState<GeneralEntriesFormState | null>(null);
  const [initialGeneralForm, setInitialGeneralForm] = useState<GeneralEntriesFormState | null>(null);

  // Tabs 3-8: Value 1-5 & Memo currency states
  const [v1Form, setV1Form] = useState<BUAValue1Config | null>(null);
  const [initialV1, setInitialV1] = useState<BUAValue1Config | null>(null);
  const [v2Form, setV2Form] = useState<BUAValue2Config | null>(null);
  const [initialV2, setInitialV2] = useState<BUAValue2Config | null>(null);
  const [v3Form, setV3Form] = useState<BUAValue3Config | null>(null);
  const [initialV3, setInitialV3] = useState<BUAValue3Config | null>(null);
  const [v4Form, setV4Form] = useState<BUAValue4Config | null>(null);
  const [initialV4, setInitialV4] = useState<BUAValue4Config | null>(null);
  const [v5Form, setV5Form] = useState<BUAValue5Config | null>(null);
  const [initialV5, setInitialV5] = useState<BUAValue5Config | null>(null);
  const [memoForm, setMemoForm] = useState<BUAMemoConfig | null>(null);
  const [initialMemo, setInitialMemo] = useState<BUAMemoConfig | null>(null);
  const [dataAccessCtx, setDataAccessCtx] = useState<BUADataAccessContext | null>(null);

  const hydrateFromSetup = useCallback((data: BUASetupResponse) => {
    setSetupData(data);
    const bu = data.header;
    setName(bu.name);
    setDescription(bu.description || "");
    setGroupId(bu.group_id);
    setLanguageDesc(bu.language_description || "English");
    setSscActive(bu.ssc_active);
    setSetupStatus(bu.setup_status);
    const gf = toGeneralFormState(data.general_entries);
    setGeneralForm(gf);
    setInitialGeneralForm(gf);
    setV1Form(data.value1);
    setInitialV1(data.value1);
    setV2Form(data.value2);
    setInitialV2(data.value2);
    setV3Form(data.value3);
    setInitialV3(data.value3);
    setV4Form(data.value4);
    setInitialV4(data.value4);
    setV5Form(data.value5);
    setInitialV5(data.value5);
    setMemoForm(data.memo);
    setInitialMemo(data.memo);
    setDataAccessCtx(data.data_access);
    setWarnings(data.warnings || data.general_entries.payment_drive_warnings || []);
  }, []);

  const loadData = useCallback(async () => {
    if (!buId) return;
    setLoading(true);
    setError("");
    try {
      const { data } = await buaAPI.getSetup(buId);
      hydrateFromSetup(data);
      const grpResp = await buaAPI.listGroups(data.header.organization_id);
      setGroups(grpResp.data.results || []);
    } catch (err: any) {
      if (err.response?.status === 401) {
        logout();
        navigate("/login");
        return;
      }
      setError(extractApiError(err, "Failed to load Business Unit Setup."));
    } finally {
      setLoading(false);
    }
  }, [buId, hydrateFromSetup, logout, navigate]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const bu: BUABusinessUnitDetail | null = setupData?.header || null;

  const headerErrors = useMemo(() => {
    const errs: Record<string, string> = {};
    if (bu && !name.trim()) errs.name = "Business unit name is required.";
    return errs;
  }, [bu, name]);

  const generalErrors = useMemo(() => {
    if (!bu || !generalForm || !setupData) return {};
    return validateGeneralEntriesClient(generalForm, {
      v2PostRule: v2Form?.v2_post_rule || setupData.general_entries.v2_post_rule,
      v3ValueType: v3Form?.v3_value_type || setupData.general_entries.v3_value_type,
      hasPostedTransactions: bu.has_posted_transactions,
      initialDecimalPlaces: setupData.general_entries.order_fulfilment_decimal_places,
    });
  }, [bu, generalForm, setupData, v2Form?.v2_post_rule, v3Form?.v3_value_type]);

  const currencyErrors = useMemo(() => {
    if (!bu || !v1Form || !v2Form || !v3Form || !generalForm || !setupData) {
      return { e1: {}, e2: {}, e3: {} };
    }
    return validateValues1To3Client(
      v1Form,
      v2Form,
      v3Form,
      generalForm.pivot_currency,
      bu.has_posted_transactions,
      setupData.value1.v1_decimal_places,
      setupData.value3.v3_decimal_places,
    );
  }, [bu, v1Form, v2Form, v3Form, generalForm, setupData]);

  const optionalCurrencyErrors = useMemo(() => {
    if (!bu || !v4Form || !v5Form || !memoForm || !v2Form || !v3Form || !setupData) {
      return { e4: {}, e5: {}, eMemo: {} };
    }
    return validateValues4ToMemoClient(
      v4Form,
      v5Form,
      memoForm,
      v2Form.v2_post_rule,
      v3Form.v3_value_type,
      bu.has_posted_transactions,
      setupData.value4.v4_enabled,
      setupData.value4.v4_currency_mode,
      setupData.value4.v4_decimal_places,
      setupData.value5.v5_enabled,
      setupData.memo.memo_enabled,
      setupData.memo.memo_decimal_places,
    );
  }, [bu, v4Form, v5Form, memoForm, v2Form, v3Form, setupData]);

  const isHeaderDirty =
    bu != null &&
    (name !== bu.name ||
      description !== (bu.description || "") ||
      groupId !== bu.group_id ||
      languageDesc !== (bu.language_description || "English") ||
      sscActive !== bu.ssc_active ||
      setupStatus !== bu.setup_status);

  const isGeneralDirty =
    generalForm != null &&
    initialGeneralForm != null &&
    JSON.stringify(generalForm) !== JSON.stringify(initialGeneralForm);

  const isV1Dirty = v1Form != null && initialV1 != null && JSON.stringify(v1Form) !== JSON.stringify(initialV1);
  const isV2Dirty = v2Form != null && initialV2 != null && JSON.stringify(v2Form) !== JSON.stringify(initialV2);
  const isV3Dirty = v3Form != null && initialV3 != null && JSON.stringify(v3Form) !== JSON.stringify(initialV3);
  const isV4Dirty = v4Form != null && initialV4 != null && JSON.stringify(v4Form) !== JSON.stringify(initialV4);
  const isV5Dirty = v5Form != null && initialV5 != null && JSON.stringify(v5Form) !== JSON.stringify(initialV5);
  const isMemoDirty = memoForm != null && initialMemo != null && JSON.stringify(memoForm) !== JSON.stringify(initialMemo);

  const isDirty =
    isHeaderDirty || isGeneralDirty || isV1Dirty || isV2Dirty || isV3Dirty || isV4Dirty || isV5Dirty || isMemoDirty;
  const totalErrors =
    Object.keys(headerErrors).length +
    Object.keys(generalErrors).length +
    Object.keys(currencyErrors.e1).length +
    Object.keys(currencyErrors.e2).length +
    Object.keys(currencyErrors.e3).length +
    Object.keys(optionalCurrencyErrors.e4).length +
    Object.keys(optionalCurrencyErrors.e5).length +
    Object.keys(optionalCurrencyErrors.eMemo).length;

  const buildPayload = () => {
    if (!bu || !generalForm || !v1Form || !v2Form || !v3Form || !v4Form || !v5Form || !memoForm) return {};
    return {
      header: {
        name: name.trim(),
        description: description.trim(),
        group_id: groupId,
        language_description: languageDesc.trim() || "English",
        ssc_active: sscActive,
        setup_status: bu.setup_status === "READY" ? undefined : setupStatus,
      },
      general_entries: {
        pivot_currency: generalForm.pivot_currency,
        data_access_group_id: generalForm.data_access_group_id || null,
        primary_budget_ledger: generalForm.primary_budget_ledger,
        purchase_commitment_ledger: generalForm.purchase_commitment_ledger,
        expected_revenue_ledger: generalForm.expected_revenue_ledger,
        financial_calendar_id: generalForm.financial_calendar_id || null,
        max_periods: generalForm.max_periods,
        form_background_color: generalForm.form_background_color,
        allow_duplicate_coa_names: generalForm.allow_duplicate_coa_names,
        allow_duplicate_customer_names: generalForm.allow_duplicate_customer_names,
        allow_duplicate_supplier_names: generalForm.allow_duplicate_supplier_names,
        decimal_separator: generalForm.decimal_separator,
        thousand_separator: generalForm.thousand_separator,
        order_fulfilment_decimal_places: generalForm.order_fulfilment_decimal_places,
        date_format: generalForm.date_format,
        month_format: generalForm.month_format,
        date_separator: generalForm.date_separator,
        archive_to_bu_id: generalForm.archive_to_bu_id || null,
        ...(setupData?.general_entries.payment_drive_restricted
          ? {}
          : { payment_drive_path: generalForm.payment_drive_path }),
      },
      value1: v1Form,
      value2: v2Form,
      value3: v3Form,
      value4: v4Form,
      value5: v5Form,
      memo: memoForm,
      comment: comment.trim() || "Updated Business Unit Setup",
    };
  };

  const handleValidate = async () => {
    if (!bu) return;
    setError("");
    if (totalErrors > 0) {
      pushToast("Please resolve the highlighted validation errors before saving.", "warning");
      return;
    }
    try {
      const { data } = await buaAPI.validateSetup(bu.id, buildPayload());
      if (data.valid) {
        setWarnings(data.warnings || []);
        pushToast(`Validation passed (effective periods: ${data.effective_max_periods}).`, "success");
      }
    } catch (err: any) {
      pushToast(extractApiError(err, "Validation failed."), "error");
    }
  };

  const handleSaveAll = async (e?: FormEvent) => {
    e?.preventDefault();
    if (!bu) return;
    if (totalErrors > 0) {
      pushToast("Resolve all tab validation errors before saving.", "warning");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const { data } = await buaAPI.saveSetup(bu.id, buildPayload());
      hydrateFromSetup(data);
      setComment("");
      pushToast(`Saved Business Unit Setup (v${data.general_entries.config_version}) for ${data.header.code}.`, "success");
    } catch (err: any) {
      pushToast(extractApiError(err, "Failed to save Business Unit Setup."), "error");
    } finally {
      setSaving(false);
    }
  };

  const handleCalendarCreated = (cal: BUAFinancialCalendar) => {
    setSetupData((prev) =>
      prev
        ? {
            ...prev,
            reference_options: {
              ...prev.reference_options,
              financial_calendars: [cal, ...prev.reference_options.financial_calendars],
            },
          }
        : prev,
    );
  };

  const handleCurrencyCreated = (cc: BUACurrencyCode) => {
    setSetupData((prev) =>
      prev
        ? {
            ...prev,
            reference_options: {
              ...prev.reference_options,
              currency_codes: [...prev.reference_options.currency_codes, cc].sort((a, b) =>
                a.code.localeCompare(b.code),
              ),
            },
          }
        : prev,
    );
  };

  const handleAccountCreated = (acct: BUAAccountReference) => {
    setSetupData((prev) =>
      prev
        ? {
            ...prev,
            reference_options: {
              ...prev.reference_options,
              accounts: [...prev.reference_options.accounts, acct].sort((a, b) =>
                a.account_code.localeCompare(b.account_code),
              ),
            },
          }
        : prev,
    );
  };

  return (
    <BUALayout
      title="Business Unit Setup"
      subtitle={bu ? `${bu.code} — ${bu.name}` : undefined}
      navItems={[
        { id: "back", label: "Back to Directory", icon: <ArrowLeft className="h-4 w-4" />, to: "/bua" },
        { id: "setup", label: "Business Unit Setup", icon: <Building2 className="h-4 w-4" /> },
      ]}
      activeId="setup"
    >
      <ToastContainer toasts={toasts} onDismiss={dismissToast} />
      <div className="mx-auto max-w-[1360px] space-y-5">
        {loading ? (
          <div className="border border-[#C8CDD2] bg-white p-12 text-center text-sm text-slate-500">
            Loading Business Unit Setup...
          </div>
        ) : !bu || !setupData || !generalForm || !v1Form || !v2Form || !v3Form || !v4Form || !v5Form || !memoForm ? (
          <p className="text-sm font-medium text-red-700">
            {error || "Business unit not found."}
          </p>
        ) : (
          <>
            {/* BU Summary Header — free-text status indicators on plain canvas */}
            <div className="border-b border-[#C8CDD2] pb-4">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <div className="flex flex-wrap items-center gap-3">
                    <span className="font-mono text-sm font-bold text-[#287EAD]">
                      {bu.code}
                    </span>
                    <h2 className="text-xl font-semibold text-[#1F1F1F]">{bu.name}</h2>
                    {isDirty && (
                      <span className="text-xs font-semibold text-amber-700">
                        • Unsaved Changes
                      </span>
                    )}
                    {totalErrors > 0 && (
                      <span className="text-xs font-semibold text-red-700">
                        • {totalErrors} Validation Error{totalErrors === 1 ? "" : "s"}
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-xs text-[#5F6368]">
                    Domain: <strong>{bu.domain_name}</strong> • Group:{" "}
                    <strong>{bu.business_unit_group}</strong> ({bu.group_type_display}) • Config v
                    {setupData.general_entries.config_version}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-4 text-xs">
                  <span
                    className={clsx(
                      "font-semibold",
                      bu.setup_status === "READY" ? "text-emerald-700" : "text-amber-700",
                    )}
                  >
                    Setup: {bu.setup_status_display}
                  </span>
                  <span className="font-semibold text-slate-700">
                    Connection: {bu.status_display}
                  </span>
                  <span
                    className={clsx(
                      "font-semibold",
                      bu.is_operationally_ready ? "text-emerald-700" : "text-slate-600",
                    )}
                  >
                    {bu.is_operationally_ready ? "Operationally Active" : "Not Operational"}
                  </span>
                </div>
              </div>

              {setupData.currency_readiness_issues.length > 0 && (
                <p className="mt-2.5 text-xs text-amber-800">
                  <strong>Currency Readiness Pending:</strong>{" "}
                  {setupData.currency_readiness_issues.join(" • ")}
                </p>
              )}
            </div>

            {/* 9-Tab Setup Navigation */}
            <div className="border border-[#C8CDD2] bg-white">
              <div className="flex overflow-x-auto border-b border-[#C8CDD2] bg-[#F6F8FC]">
                {SETUP_TABS.map((tab) => {
                  const tabErrCount =
                    tab.id === "header"
                      ? Object.keys(headerErrors).length
                      : tab.id === "general"
                      ? Object.keys(generalErrors).length
                      : tab.id === "value1"
                      ? Object.keys(currencyErrors.e1).length
                      : tab.id === "value2"
                      ? Object.keys(currencyErrors.e2).length
                      : tab.id === "value3"
                      ? Object.keys(currencyErrors.e3).length
                      : tab.id === "value4"
                      ? Object.keys(optionalCurrencyErrors.e4).length
                      : tab.id === "value5"
                      ? Object.keys(optionalCurrencyErrors.e5).length
                      : tab.id === "memo"
                      ? Object.keys(optionalCurrencyErrors.eMemo).length
                      : 0;
                  const tabDirty =
                    (tab.id === "header" && isHeaderDirty) ||
                    (tab.id === "general" && isGeneralDirty) ||
                    (tab.id === "value1" && isV1Dirty) ||
                    (tab.id === "value2" && isV2Dirty) ||
                    (tab.id === "value3" && isV3Dirty) ||
                    (tab.id === "value4" && isV4Dirty) ||
                    (tab.id === "value5" && isV5Dirty) ||
                    (tab.id === "memo" && isMemoDirty);

                  return (
                    <button
                      key={tab.id}
                      type="button"
                      onClick={() => setSelectedTab(tab.id)}
                      className={clsx(
                        "flex items-center gap-1.5 whitespace-nowrap border-b-2 px-4 py-2.5 text-xs font-semibold transition-colors",
                        selectedTab === tab.id
                          ? "border-[#287EAD] bg-white text-[#287EAD]"
                          : "border-transparent text-[#5F6368] hover:bg-[#EEF6FC]",
                      )}
                    >
                      <span>{tab.label}</span>
                      {tabDirty && <span className="h-1.5 w-1.5 rounded-full bg-amber-500" title="Unsaved changes" />}
                      {tabErrCount > 0 && (
                        <span className="bg-red-600 px-1.5 py-0.2 text-[10px] font-bold text-white">
                          {tabErrCount}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>

              {selectedTab === "header" && (
                <form onSubmit={handleSaveAll} className="space-y-4 p-6">
                  <div className="grid gap-4 sm:grid-cols-2">
                    <label className="block text-xs">
                      <span className="mb-1 flex items-center gap-1 font-semibold uppercase tracking-wide text-slate-600">
                        Business Unit Code
                        <Lock className="h-3 w-3 text-slate-400" />
                      </span>
                      <input
                        disabled
                        value={bu.code}
                        className="w-full border border-[#C8CDD2] bg-slate-100 px-3 py-2 font-mono text-sm font-bold text-slate-600"
                      />
                      <span className="mt-1 block text-[11px] text-slate-500">
                        Immutable after creation.
                      </span>
                    </label>

                    <div className="block text-xs">
                      <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                        Business Unit Group *
                      </span>
                      <CustomListbox
                        ariaLabel="Business Unit Group"
                        className="w-full"
                        disabled={!canAdmin || bu.has_posted_transactions}
                        value={groupId}
                        onChange={(val) => setGroupId(val)}
                        options={groups.map((g) => ({
                          value: g.id,
                          label: `${g.name} (${g.group_type_display})`,
                        }))}
                      />
                    </div>
                  </div>

                  <label className="block text-xs">
                    <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                      Business Unit Name *
                    </span>
                    <input
                      required
                      disabled={!canAdmin}
                      maxLength={150}
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
                    />
                    {headerErrors.name && <span className="mt-1 block text-xs text-red-600">{headerErrors.name}</span>}
                  </label>

                  <label className="block text-xs">
                    <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                      Business Unit Description
                    </span>
                    <textarea
                      rows={3}
                      disabled={!canAdmin}
                      value={description}
                      onChange={(e) => setDescription(e.target.value)}
                      className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
                    />
                  </label>

                  <div className="grid gap-4 sm:grid-cols-2">
                    <label className="block text-xs">
                      <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                        Language Description
                      </span>
                      <input
                        disabled={!canAdmin}
                        value={languageDesc}
                        onChange={(e) => setLanguageDesc(e.target.value)}
                        className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
                      />
                    </label>

                    <div className="block text-xs">
                      <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                        Setup Readiness Stage
                      </span>
                      <CustomListbox
                        ariaLabel="Setup Readiness Stage"
                        className="w-full"
                        disabled={!canAdmin || bu.setup_status === "READY"}
                        value={setupStatus}
                        onChange={(val) => setSetupStatus(val as BUASetupStatus)}
                        options={[
                          { value: "DRAFT", label: "Draft" },
                          { value: "INCOMPLETE", label: "Incomplete (Setup In Progress)" },
                          ...(bu.setup_status === "READY" ? [{ value: "READY", label: "Ready" }] : []),
                        ]}
                      />
                    </div>
                  </div>

                  <label className="flex items-center gap-2 text-xs text-[#182332]">
                    <input
                      type="checkbox"
                      disabled={!canAdmin}
                      checked={sscActive}
                      onChange={(e) => setSscActive(e.target.checked)}
                    />
                    <span>SSC Active (configuration flag — connectivity: {bu.ssc_connectivity_display})</span>
                  </label>
                </form>
              )}

              {selectedTab === "identity" && (
                <BusinessUnitIdentitySection
                  buId={bu.id}
                  organizationId={bu.organization_id}
                  canAdmin={canAdmin}
                  onNotify={pushToast}
                  onSavedHeaderSync={() => void loadData()}
                  onViewAudit={() => navigate("/bua?view=audit")}
                />
              )}

              {selectedTab === "general" && (
                <GeneralEntriesTab
                  bu={bu}
                  form={generalForm}
                  initialDecimalPlaces={setupData.general_entries.order_fulfilment_decimal_places}
                  v2PostRule={v2Form.v2_post_rule}
                  v3ValueType={v3Form.v3_value_type}
                  dataArchived={setupData.general_entries.data_archived}
                  archiveFromCode={setupData.general_entries.archive_from_bu_code}
                  paymentRestricted={setupData.general_entries.payment_drive_restricted}
                  paymentWarnings={warnings}
                  referenceOptions={setupData.reference_options}
                  canAdmin={canAdmin}
                  errors={generalErrors}
                  onChange={(patch) => setGeneralForm((prev) => (prev ? { ...prev, ...patch } : prev))}
                  onCalendarCreated={handleCalendarCreated}
                />
              )}

              {selectedTab === "value1" && (
                <Value1Tab
                  form={v1Form}
                  currencies={setupData.reference_options.currency_codes}
                  accounts={setupData.reference_options.accounts}
                  organizationId={bu.organization_id}
                  businessUnitId={bu.id}
                  canAdmin={canAdmin}
                  errors={currencyErrors.e1}
                  onChange={(patch) => setV1Form((prev) => (prev ? { ...prev, ...patch } : prev))}
                  onCurrencyCreated={handleCurrencyCreated}
                  onAccountCreated={handleAccountCreated}
                />
              )}

              {selectedTab === "value2" && (
                <Value2Tab
                  form={v2Form}
                  accounts={setupData.reference_options.accounts}
                  organizationId={bu.organization_id}
                  businessUnitId={bu.id}
                  canAdmin={canAdmin}
                  errors={currencyErrors.e2}
                  onChange={(patch) => setV2Form((prev) => (prev ? { ...prev, ...patch } : prev))}
                  onAccountCreated={handleAccountCreated}
                />
              )}

              {selectedTab === "value3" && (
                <Value3Tab
                  form={v3Form}
                  pivotCurrency={generalForm.pivot_currency}
                  currencies={setupData.reference_options.currency_codes}
                  accounts={setupData.reference_options.accounts}
                  organizationId={bu.organization_id}
                  businessUnitId={bu.id}
                  canAdmin={canAdmin}
                  errors={currencyErrors.e3}
                  onChange={(patch) => setV3Form((prev) => (prev ? { ...prev, ...patch } : prev))}
                  onCurrencyCreated={handleCurrencyCreated}
                  onAccountCreated={handleAccountCreated}
                />
              )}

              {selectedTab === "value4" && (
                <Value4Tab
                  form={v4Form}
                  currencies={setupData.reference_options.currency_codes}
                  accounts={setupData.reference_options.accounts}
                  organizationId={bu.organization_id}
                  businessUnitId={bu.id}
                  canAdmin={canAdmin}
                  errors={optionalCurrencyErrors.e4}
                  onChange={(patch) => setV4Form((prev) => (prev ? { ...prev, ...patch } : prev))}
                  onCurrencyCreated={handleCurrencyCreated}
                  onAccountCreated={handleAccountCreated}
                />
              )}

              {selectedTab === "value5" && (
                <Value5Tab
                  form={v5Form}
                  currencies={setupData.reference_options.currency_codes}
                  v2PostRule={v2Form.v2_post_rule}
                  v3ValueType={v3Form.v3_value_type}
                  organizationId={bu.organization_id}
                  canAdmin={canAdmin}
                  errors={optionalCurrencyErrors.e5}
                  onChange={(patch) => setV5Form((prev) => (prev ? { ...prev, ...patch } : prev))}
                  onCurrencyCreated={handleCurrencyCreated}
                />
              )}

              {selectedTab === "memo" && (
                <MemoTab
                  form={memoForm}
                  canAdmin={canAdmin}
                  errors={optionalCurrencyErrors.eMemo}
                  onChange={(patch) => setMemoForm((prev) => (prev ? { ...prev, ...patch } : prev))}
                />
              )}

              {selectedTab === "data_access" && dataAccessCtx && (
                <DataAccessTab
                  bu={bu}
                  dataAccess={dataAccessCtx}
                  canAdmin={canAdmin}
                  onRefreshSetup={loadData}
                  onUpdateDataAccess={(next) => {
                    setDataAccessCtx(next);
                    setGeneralForm((prev) =>
                      prev
                        ? { ...prev, data_access_group_id: next.assigned_data_access_group_id || "" }
                        : prev,
                    );
                  }}
                  onToast={pushToast}
                />
              )}

              {canAdmin && ["header", "general", "value1", "value2", "value3", "value4", "value5", "memo"].includes(selectedTab) && (
                <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#C8CDD2] bg-[#F6F8FC] px-6 py-3">
                  <input
                    maxLength={255}
                    value={comment}
                    onChange={(e) => setComment(e.target.value)}
                    placeholder="Audit comment for setup update..."
                    className="min-w-[240px] flex-1 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs outline-none focus:border-[#287EAD]"
                  />
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void handleValidate()}
                      className="border border-[#C8CDD2] bg-white px-3.5 py-1.5 text-xs font-medium text-[#1F1F1F] hover:bg-[#EEF6FC]"
                    >
                      Validate Configuration
                    </button>
                    <button
                      type="button"
                      disabled={saving || totalErrors > 0}
                      onClick={() => void handleSaveAll()}
                      className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                    >
                      <Save className="h-3.5 w-3.5" />
                      {saving ? "Saving..." : "Save Setup Configuration"}
                    </button>
                  </div>
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </BUALayout>
  );
}
