import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Database, FileBarChart2, Plus, RefreshCw } from "lucide-react";
import { BUALayout, type BUANavItem } from "../components/bua/BUALayout";
import CustomListbox from "../components/ui/CustomListbox";
import { NoticeModal } from "../components/ui/NoticeModal";
import { extractApiError } from "../lib/buaValidation";
import { useAuthStore } from "../store/authStore";
import {
  ledgerAPI,
  type FilterDictionaryState,
  type ReportModelCategory,
  type ReportModelsContextResponse,
} from "../services/api";

export default function ReportingPage() {
  const [searchParams] = useSearchParams();
  const initialBuId = searchParams.get("business_unit_id") || "";
  const { user } = useAuthStore();
  const canAdmin = user?.role === "platform_admin" || user?.role === "admin";

  const [buOptions, setBuOptions] = useState<Array<{ id: string; code: string; name: string }>>([]);
  const [selectedBuId, setSelectedBuId] = useState(initialBuId);
  const [modelsCtx, setModelsCtx] = useState<ReportModelsContextResponse | null>(null);
  const [filterDict, setFilterDict] = useState<FilterDictionaryState | null>(null);
  const [loading, setLoading] = useState(true);

  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [category, setCategory] = useState<ReportModelCategory>("TRIAL_BALANCE");
  const [description, setDescription] = useState("");

  const [notice, setNotice] = useState<{
    open: boolean;
    tone: "success" | "error" | "info";
    title: string;
    message: string;
  }>({ open: false, tone: "info", title: "", message: "" });

  useEffect(() => {
    (async () => {
      try {
        const { data } = await ledgerAPI.listBooks();
        const bus = data.business_units || [];
        setBuOptions(bus);
        if (!selectedBuId && bus.length > 0) setSelectedBuId(bus[0].id);
      } catch {
        // handled by child load
      }
    })();
  }, []);

  const loadReporting = useCallback(async () => {
    setLoading(true);
    try {
      const rmResp = await ledgerAPI.listReportModels(
        selectedBuId ? { business_unit_id: selectedBuId } : undefined,
      );
      setModelsCtx(rmResp.data);
      if (selectedBuId) {
        const fdResp = await ledgerAPI.getFilterDictionaryState(selectedBuId);
        setFilterDict(fdResp.data);
      } else {
        setFilterDict(null);
      }
    } catch (err) {
      setNotice({
        open: true,
        tone: "error",
        title: "Failed to Load Reporting Setup",
        message: extractApiError(err, "Unable to load Report Models."),
      });
    } finally {
      setLoading(false);
    }
  }, [selectedBuId]);

  useEffect(() => {
    void loadReporting();
  }, [loadReporting]);

  const handleCreateModel = async () => {
    if (!code.trim() || !name.trim()) {
      setNotice({
        open: true,
        tone: "error",
        title: "Validation Error",
        message: "Report Model code and name are required.",
      });
      return;
    }
    try {
      await ledgerAPI.createReportModel({
        code: code.trim(),
        name: name.trim(),
        report_category: category,
        description: description.trim(),
        is_active: true,
      });
      setCode("");
      setName("");
      setDescription("");
      await loadReporting();
      setNotice({
        open: true,
        tone: "success",
        title: "Report Model Created",
        message: "New Report Model is now available to attach to Business Units.",
      });
    } catch (err) {
      setNotice({
        open: true,
        tone: "error",
        title: "Creation Failed",
        message: extractApiError(err, "Unable to create Report Model."),
      });
    }
  };

  const handleToggleAttach = async (modelId: string, attach: boolean, isEnabled: boolean, isDefault = false) => {
    if (!selectedBuId) return;
    try {
      const resp = await ledgerAPI.attachReportModelToBU(selectedBuId, {
        report_model_id: modelId,
        attach,
        is_enabled: isEnabled,
        is_default: isDefault,
      });
      setModelsCtx(resp.data);
    } catch (err) {
      setNotice({
        open: true,
        tone: "error",
        title: "Attachment Error",
        message: extractApiError(err, "Unable to update Business Unit report model assignment."),
      });
    }
  };

  const handleRegenerateDictionary = async () => {
    if (!selectedBuId) return;
    try {
      const resp = await ledgerAPI.regenerateFilterDictionary(selectedBuId);
      setFilterDict(resp.data);
      setNotice({
        open: true,
        tone: "success",
        title: "Filter Data Dictionary Regenerated",
        message: `Completed regeneration for Business Unit ${resp.data.business_unit_code} (Attempt #${resp.data.attempt_count}).`,
      });
    } catch (err) {
      setNotice({
        open: true,
        tone: "error",
        title: "Regeneration Failed",
        message: extractApiError(err, "Filter Data Dictionary Regeneration failed."),
      });
    }
  };

  const navItems: BUANavItem[] = [
    { id: "report-models", label: "Report Models (RMD)", icon: <FileBarChart2 className="h-4 w-4" /> },
  ];

  return (
    <BUALayout
      title="Reporting Setup"
      subtitle="Report Models & Dependencies"
      navItems={navItems}
      activeId="report-models"
    >
      <NoticeModal
        open={notice.open}
        tone={notice.tone}
        title={notice.title}
        message={notice.message}
        onClose={() => setNotice((prev) => ({ ...prev, open: false }))}
      />

      <div className="mx-auto max-w-[1320px] space-y-5 text-xs text-[#1F1F1F]">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#C8CDD2] pb-4">
          <div>
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[#287EAD]">
              Reporting &gt; Setup &gt; Report Models (RMD)
            </span>
            <h1 className="mt-0.5 text-xl font-semibold">Report Models Administration</h1>
          </div>
          <div className="flex items-center gap-2">
            <div className="w-64">
              <CustomListbox
                ariaLabel="Select Business Unit"
                value={selectedBuId}
                placeholder="Select Business Unit..."
                options={buOptions.map((u) => ({ value: u.id, label: `${u.code} — ${u.name}` }))}
                onChange={setSelectedBuId}
              />
            </div>
            <button
              type="button"
              onClick={() => void loadReporting()}
              className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 font-medium hover:bg-[#F6F8FC]"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Refresh</span>
            </button>
          </div>
        </div>

        {/* Create Report Model */}
        {canAdmin && (
          <div className="space-y-3 border border-[#C8CDD2] bg-white p-4">
            <div className="flex items-center gap-2 font-semibold">
              <Plus className="h-4 w-4 text-[#287EAD]" />
              <span>Create Domain Report Model</span>
            </div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
              <input
                type="text"
                maxLength={24}
                value={code}
                onChange={(e) => setCode(e.target.value.toUpperCase())}
                placeholder="Model Code (e.g. TB-STD)"
                className="border border-[#C8CDD2] px-2.5 py-1.5 uppercase focus:border-[#287EAD] focus:outline-none"
              />
              <input
                type="text"
                maxLength={120}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Model Name (e.g. Standard Trial Balance)"
                className="border border-[#C8CDD2] px-2.5 py-1.5 focus:border-[#287EAD] focus:outline-none"
              />
              <CustomListbox
                ariaLabel="Report Category"
                value={category}
                options={[
                  { value: "TRIAL_BALANCE", label: "Trial Balance" },
                  { value: "INCOME_STATEMENT", label: "Income Statement" },
                  { value: "BALANCE_SHEET", label: "Balance Sheet" },
                  { value: "BUDGET_VARIANCE", label: "Budget vs Actual" },
                  { value: "TRANSACTION_LISTING", label: "Transaction Listing" },
                  { value: "CUSTOM", label: "Custom" },
                ]}
                onChange={(v) => setCategory(v as ReportModelCategory)}
              />
              <div className="flex gap-2">
                <input
                  type="text"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Description..."
                  className="flex-1 border border-[#C8CDD2] px-2.5 py-1.5 focus:border-[#287EAD] focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => void handleCreateModel()}
                  className="bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92]"
                >
                  Create
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Report Models Table with BU Attachment Controls */}
        <div className="overflow-x-auto border border-[#C8CDD2] bg-white">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase text-[#5F6368]">
              <tr>
                <th className="px-4 py-2.5">Code</th>
                <th className="px-4 py-2.5">Name</th>
                <th className="px-4 py-2.5">Category</th>
                <th className="px-4 py-2.5">Domain Active</th>
                <th className="px-4 py-2.5">BU Status ({modelsCtx?.business_unit_code || "None"})</th>
                <th className="px-4 py-2.5 text-right">BU Assignment</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E3E8EF]">
              {loading ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-[#5F6368]">Loading Report Models...</td>
                </tr>
              ) : (modelsCtx?.results || []).length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-[#5F6368]">
                    No Report Models created in this Domain yet. New Business Units require at least one Report Model before running reports.
                  </td>
                </tr>
              ) : (
                (modelsCtx?.results || []).map((rm) => (
                  <tr key={rm.id} className="hover:bg-[#F6F8FC]/70">
                    <td className="px-4 py-2.5 font-mono font-bold text-[#287EAD]">{rm.code}</td>
                    <td className="px-4 py-2.5">
                      <div className="font-medium">{rm.name}</div>
                      {rm.description && <div className="text-[11px] text-[#5F6368]">{rm.description}</div>}
                    </td>
                    <td className="px-4 py-2.5 text-[#5F6368]">{rm.report_category_display}</td>
                    <td className="px-4 py-2.5 font-semibold">
                      <span className={rm.is_active ? "text-emerald-700" : "text-slate-500"}>
                        {rm.is_active ? "Active" : "Disabled"}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 font-semibold">
                      {rm.attached_to_bu ? (
                        <span className={rm.bu_enabled ? "text-emerald-700" : "text-amber-800"}>
                          {rm.bu_enabled ? (rm.bu_is_default ? "Enabled (Default)" : "Enabled") : "Disabled on BU"}
                        </span>
                      ) : (
                        <span className="text-[#5F6368]">Not Attached</span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      {canAdmin && selectedBuId && (
                        <div className="inline-flex items-center gap-1.5">
                          {rm.attached_to_bu ? (
                            <>
                              <button
                                type="button"
                                onClick={() => void handleToggleAttach(rm.id, true, !rm.bu_enabled, rm.bu_is_default)}
                                className="border border-[#C8CDD2] bg-white px-2.5 py-1 text-[11px] hover:bg-[#F6F8FC]"
                              >
                                {rm.bu_enabled ? "Disable" : "Enable"}
                              </button>
                              <button
                                type="button"
                                onClick={() => void handleToggleAttach(rm.id, false, false, false)}
                                className="border border-red-200 bg-white px-2.5 py-1 text-[11px] text-red-700 hover:bg-red-50"
                              >
                                Detach
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              onClick={() => void handleToggleAttach(rm.id, true, true, true)}
                              className="bg-[#287EAD] px-3 py-1 text-[11px] font-semibold text-white hover:bg-[#1f6a92]"
                            >
                              Attach to {modelsCtx?.business_unit_code}
                            </button>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Conditional Filter Data Dictionary Regeneration (PK1 Component Only) */}
        {filterDict && (
          <div className="flex flex-wrap items-center justify-between gap-4 border border-[#C8CDD2] bg-white p-4">
            <div className="space-y-0.5">
              <div className="flex items-center gap-2 font-semibold">
                <Database className="h-4 w-4 text-[#287EAD]" />
                <span>Filter Data Dictionary Regeneration (FDD)</span>
              </div>
              {filterDict.component_installed ? (
                <p className="text-[#5F6368]">
                  PK1 Component Attached • Status: <strong>{filterDict.status_display}</strong>
                  {filterDict.last_regenerated_at && (
                    <> • Last Run: {new Date(filterDict.last_regenerated_at).toLocaleString()} ({filterDict.last_regenerated_by})</>
                  )}
                </p>
              ) : (
                <p className="text-[#5F6368]">
                  Not Applicable — PK1 component is not installed in this environment (optional task).
                </p>
              )}
              {filterDict.error_message && (
                <p className="font-semibold text-red-700">Error: {filterDict.error_message}</p>
              )}
            </div>
            {filterDict.component_installed && canAdmin && (
              <button
                type="button"
                onClick={() => void handleRegenerateDictionary()}
                className="bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92]"
              >
                {filterDict.status === "FAILED" ? "Retry Regeneration" : "Regenerate Filter Dictionary"}
              </button>
            )}
          </div>
        )}
      </div>
    </BUALayout>
  );
}
