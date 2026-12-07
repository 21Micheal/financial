import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AlertTriangle, ArrowLeft, Building2, CheckCircle2, Layers, Lock, Save, X } from "lucide-react";
import { clsx } from "../components/ui/clsx";
import { Layout } from "../components/shared/Layout";
import { WorkspaceCommandBar } from "../components/shared/WorkspaceCommandBar";
import {
  buaAPI,
  type BUABusinessUnitDetail,
  type BUAGroupNode,
  type BUASetupStatus,
} from "../services/api";
import { extractApiError } from "../lib/buaValidation";
import { useAuthStore } from "../store/authStore";

const SETUP_TABS = [
  { id: "header", label: "1. Header Information", active: true },
  { id: "general", label: "2. General Entries", phase: "Phase 3" },
  { id: "value1", label: "3. Value 1 Entries", phase: "Phase 4" },
  { id: "value2", label: "4. Value 2 Entries", phase: "Phase 4" },
  { id: "value3", label: "5. Value 3 Entries", phase: "Phase 4" },
  { id: "value4", label: "6. Value 4 Entries", phase: "Phase 5" },
  { id: "value5", label: "7. Value 5 Entries", phase: "Phase 5" },
  { id: "memo", label: "8. Memo Value Entries", phase: "Phase 5" },
  { id: "data_access", label: "9. Data Access", phase: "Phase 6" },
];

export default function BusinessUnitSetupPage() {
  const { buId } = useParams<{ buId: string }>();
  const navigate = useNavigate();
  const { user, logout } = useAuthStore();
  const canAdmin = user?.role === "platform_admin" || user?.role === "admin";

  const [bu, setBu] = useState<BUABusinessUnitDetail | null>(null);
  const [groups, setGroups] = useState<BUAGroupNode[]>([]);
  const [selectedTab, setSelectedTab] = useState("header");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Header form state
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [groupId, setGroupId] = useState("");
  const [languageDesc, setLanguageDesc] = useState("English");
  const [sscActive, setSscActive] = useState(false);
  const [setupStatus, setSetupStatus] = useState<BUASetupStatus>("DRAFT");
  const [comment, setComment] = useState("");

  const loadData = useCallback(async () => {
    if (!buId) return;
    setLoading(true);
    setError("");
    try {
      const { data } = await buaAPI.getBusinessUnit(buId);
      setBu(data);
      setName(data.name);
      setDescription(data.description || "");
      setGroupId(data.group_id);
      setLanguageDesc(data.language_description || "English");
      setSscActive(data.ssc_active);
      setSetupStatus(data.setup_status);

      const grpResp = await buaAPI.listGroups(data.organization_id);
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
  }, [buId, logout, navigate]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const isDirty =
    bu != null &&
    (name !== bu.name ||
      description !== (bu.description || "") ||
      groupId !== bu.group_id ||
      languageDesc !== (bu.language_description || "English") ||
      sscActive !== bu.ssc_active ||
      setupStatus !== bu.setup_status);

  const handleSaveHeader = async (e: FormEvent) => {
    e.preventDefault();
    if (!bu) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const { data } = await buaAPI.amendBusinessUnit(bu.id, {
        name: name.trim(),
        description: description.trim(),
        group_id: groupId,
        language_description: languageDesc.trim() || "English",
        ssc_active: sscActive,
        setup_status: bu.setup_status === "READY" ? undefined : setupStatus,
        comment: comment.trim() || "Updated Business Unit Setup Header",
      });
      setBu(data);
      setComment("");
      setNotice(`Saved Header Information for ${data.code} (${data.name}).`);
    } catch (err: any) {
      setError(extractApiError(err, "Failed to save Business Unit changes."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Layout
      sidebarTitle="BUSINESS UNIT SETUP"
      sidebarSubtitle={bu ? `${bu.code} — ${bu.name}` : "Loading..."}
      sidebar={(collapsed) => (
        <div className="space-y-1 px-2 py-2">
          <Link
            to="/bua"
            className="flex w-full items-center gap-2.5 border-l-4 border-transparent px-2.5 py-2 text-left text-[#1F2933] hover:bg-[#E8EAEC]"
          >
            <ArrowLeft className="h-4 w-4 shrink-0" />
            {!collapsed && <span className="text-sm font-medium">Back to BUA Dashboard</span>}
          </Link>
          <Link
            to="/launcher"
            className="flex w-full items-center gap-2.5 border-l-4 border-transparent px-2.5 py-2 text-left text-[#1F2933] hover:bg-[#E8EAEC]"
          >
            <Layers className="h-4 w-4 shrink-0" />
            {!collapsed && <span className="text-sm font-medium">Systems launcher</span>}
          </Link>
        </div>
      )}
    >
      <WorkspaceCommandBar
        actions={
          <Link
            to="/bua"
            className="inline-flex items-center gap-1.5 border border-white/25 bg-white/10 px-2.5 py-1 text-xs font-semibold text-white hover:bg-white/20"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            BUA Dashboard
          </Link>
        }
      >
        <div className="flex items-center gap-2 text-white">
          <Building2 className="h-4 w-4 text-white/80" />
          <span className="text-xs font-semibold uppercase tracking-wider text-white/80">
            Business Unit Administration
          </span>
          <span className="text-white/40">/</span>
          <span className="text-sm font-semibold tracking-wide text-white">
            Business Unit Setup {bu ? `(${bu.code})` : ""}
          </span>
        </div>
      </WorkspaceCommandBar>

      <div className="mx-auto max-w-5xl space-y-5">
        {loading ? (
          <div className="border border-[#C8CDD2] bg-white p-12 text-center text-sm text-slate-500">
            Loading Business Unit Setup...
          </div>
        ) : !bu ? (
          <div className="border border-red-200 bg-red-50 p-6 text-sm text-red-800">
            {error || "Business unit not found."}
          </div>
        ) : (
          <>
            {/* Sticky BU Summary Header */}
            <div className="border border-[#C8CDD2] bg-white p-5 shadow-sm">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <div className="flex items-center gap-2.5">
                    <span className="border border-[#287EAD] bg-[#EEF6FC] px-2.5 py-0.5 font-mono text-sm font-bold text-[#0B3B60]">
                      {bu.code}
                    </span>
                    <h2 className="text-xl font-bold text-[#182332]">{bu.name}</h2>
                    {isDirty && (
                      <span className="border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-900">
                        Unsaved Changes
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-xs text-slate-600">
                    Domain: <strong>{bu.domain_name}</strong> • Group:{" "}
                    <strong>{bu.business_unit_group}</strong> ({bu.group_type_display})
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span
                    className={clsx(
                      "border px-2.5 py-1 font-semibold",
                      bu.setup_status === "READY"
                        ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                        : "border-amber-200 bg-amber-50 text-amber-800",
                    )}
                  >
                    Setup Readiness: {bu.setup_status_display}
                  </span>
                  <span className="border border-slate-300 bg-slate-100 px-2.5 py-1 font-semibold text-slate-700">
                    Connection: {bu.status_display}
                  </span>
                  <span
                    className={clsx(
                      "border px-2.5 py-1 font-semibold",
                      bu.is_operationally_ready
                        ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                        : "border-slate-200 bg-slate-50 text-slate-600",
                    )}
                  >
                    {bu.is_operationally_ready ? "Operationally Active" : "Not Operational"}
                  </span>
                </div>
              </div>

              {bu.copied_from_code && (
                <div className="mt-3 border border-[#9ECAE8] bg-[#EEF6FC] px-3 py-2 text-xs text-[#0B3B60]">
                  Copied from <strong>{bu.copied_from_code}</strong> • Configuration copied:{" "}
                  <strong>{bu.copy_metadata?.copy_configuration ? "Yes" : "No"}</strong> •
                  Transaction data copied:{" "}
                  <strong>{bu.copy_metadata?.copy_transaction_data ? "Yes" : "No"}</strong>
                </div>
              )}

              {!bu.is_live_environment && (
                <div className="mt-3 border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                  This business unit belongs to a <strong>{bu.group_type_display}</strong> group and
                  remains isolated from normal financial and operational ERP modules.
                </div>
              )}
            </div>

            {(error || notice) && (
              <div
                className={clsx(
                  "flex items-start gap-2 border px-3.5 py-2.5 text-sm shadow-sm",
                  error
                    ? "border-red-200 bg-red-50 text-red-800"
                    : "border-emerald-200 bg-emerald-50 text-emerald-800",
                )}
              >
                {error ? (
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                ) : (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                )}
                <span className="flex-1">{error || notice}</span>
                <button type="button" onClick={() => { setError(""); setNotice(""); }}>
                  <X className="h-4 w-4" />
                </button>
              </div>
            )}

            {/* 9-Tab Setup Navigation */}
            <div className="border border-[#C8CDD2] bg-white shadow-sm">
              <div className="flex overflow-x-auto border-b border-[#C8CDD2] bg-[#F6F7F8]">
                {SETUP_TABS.map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setSelectedTab(tab.id)}
                    className={clsx(
                      "whitespace-nowrap border-b-2 px-4 py-2.5 text-xs font-semibold transition-colors",
                      selectedTab === tab.id
                        ? "border-[#287EAD] bg-white text-[#0B3B60]"
                        : "border-transparent text-slate-600 hover:bg-slate-100",
                    )}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              {selectedTab === "header" ? (
                <form onSubmit={handleSaveHeader} className="space-y-4 p-6">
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

                    <label className="block text-xs">
                      <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                        Business Unit Group *
                      </span>
                      <select
                        disabled={!canAdmin || bu.has_posted_transactions}
                        value={groupId}
                        onChange={(e) => setGroupId(e.target.value)}
                        className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
                      >
                        {groups.map((g) => (
                          <option key={g.id} value={g.id}>
                            {g.name} ({g.group_type_display})
                          </option>
                        ))}
                      </select>
                      {bu.has_posted_transactions && (
                        <span className="mt-1 block text-[11px] text-amber-700">
                          Posted transactions exist; environment moves are restricted.
                        </span>
                      )}
                    </label>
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

                    <label className="block text-xs">
                      <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                        Setup Readiness Stage
                      </span>
                      <select
                        disabled={!canAdmin || bu.setup_status === "READY"}
                        value={setupStatus}
                        onChange={(e) => setSetupStatus(e.target.value as BUASetupStatus)}
                        className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
                      >
                        <option value="DRAFT">Draft</option>
                        <option value="INCOMPLETE">Incomplete (Setup In Progress)</option>
                        {bu.setup_status === "READY" && <option value="READY">Ready</option>}
                      </select>
                      <span className="mt-1 block text-[11px] text-slate-500">
                        Readiness advances to Ready only after full setup &amp; readiness validation.
                      </span>
                    </label>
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

                  {canAdmin && (
                    <label className="block text-xs">
                      <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                        Audit Comment
                      </span>
                      <input
                        maxLength={255}
                        value={comment}
                        onChange={(e) => setComment(e.target.value)}
                        placeholder="Describe header amendment for audit log"
                        className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
                      />
                    </label>
                  )}

                  {canAdmin && (
                    <div className="flex items-center justify-end gap-2 border-t border-slate-200 pt-4">
                      <button
                        type="submit"
                        disabled={saving}
                        className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                      >
                        <Save className="h-3.5 w-3.5" />
                        {saving ? "Saving..." : "Save Header Information"}
                      </button>
                    </div>
                  )}
                </form>
              ) : (
                <div className="p-8 text-center text-sm text-slate-600">
                  <p className="font-semibold text-[#182332]">
                    {SETUP_TABS.find((t) => t.id === selectedTab)?.label}
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    This Business Unit Setup section is scheduled for{" "}
                    <strong>{SETUP_TABS.find((t) => t.id === selectedTab)?.phase}</strong>.
                  </p>
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </Layout>
  );
}
