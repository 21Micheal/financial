import { useCallback, useEffect, useMemo, useState } from "react";
import {
  BookOpen,
  CheckCircle2,
  Eye,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Settings2,
  Tag,
  X,
} from "lucide-react";
import { clsx } from "../ui/clsx";
import CustomListbox from "../ui/CustomListbox";
import { NoticeModal } from "../ui/NoticeModal";
import { extractApiError } from "../../lib/buaValidation";
import {
  ledgerAPI,
  type BudgetLabelsResponse,
  type LedgerBookDetail,
  type LedgerBooksListResponse,
  type LedgerBookSummary,
  type LedgerSetupBundle,
  type LedgerSetupFields,
} from "../../services/api";

export type MultiLedgerSection = "ledger-books" | "budget-labels" | "ledger-setup";

interface Props {
  section: MultiLedgerSection;
  initialBusinessUnitId?: string;
  canAdmin: boolean;
}

const DEFAULT_SETUP_FIELDS: LedgerSetupFields = {
  posting_control: "CONTROLLED",
  journal_numbering_prefix: "JRN",
  allow_provisional_postings: false,
  require_balanced_journals: true,
  period_restriction_mode: "OPEN_PERIODS_ONLY",
  min_open_period: null,
  max_open_period: null,
  enforce_budget_check: false,
  allow_manual_journals: true,
  allow_import_postings: true,
  require_reference: false,
  require_description: true,
  reporting_visibility: "STANDARD",
  custom_rules_json: {},
};

export function MultiLedgerWorkspace({ section, initialBusinessUnitId, canAdmin }: Props) {
  const [buOptions, setBuOptions] = useState<
    Array<{ id: string; code: string; name: string; group_code: string; group_type: string; status: string }>
  >([]);
  const [selectedBuId, setSelectedBuId] = useState(initialBusinessUnitId || "");
  const [loading, setLoading] = useState(true);

  // Ledger Books state (`LGB`)
  const [booksData, setBooksData] = useState<LedgerBooksListResponse | null>(null);
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState<"" | "ACTUAL" | "BUDGET">("");
  const [statusFilter, setStatusFilter] = useState<"" | "ACTIVE" | "INACTIVE">("");
  const [detailBook, setDetailBook] = useState<LedgerBookDetail | null>(null);
  const [amendBook, setAmendBook] = useState<LedgerBookSummary | null>(null);
  const [amendName, setAmendName] = useState("");
  const [amendDesc, setAmendDesc] = useState("");
  const [amendStatus, setAmendStatus] = useState<"ACTIVE" | "INACTIVE">("ACTIVE");
  const [amendComment, setAmendComment] = useState("");

  // Guided 5-step Budget Ledger Wizard
  const [wizardOpen, setWizardOpen] = useState(false);
  const [wizardStep, setWizardStep] = useState<1 | 2 | 3 | 4 | 5>(1);
  const [wizCode, setWizCode] = useState("");
  const [wizName, setWizName] = useState("");
  const [wizDesc, setWizDesc] = useState("");
  const [wizLabelCode, setWizLabelCode] = useState("");
  const [wizLabelName, setWizLabelName] = useState("");
  const [wizLabelDesc, setWizLabelDesc] = useState("");
  const [wizCustomizeSetup, setWizCustomizeSetup] = useState(false);
  const [wizSetup, setWizSetup] = useState<LedgerSetupFields>(DEFAULT_SETUP_FIELDS);
  const [wizSubmitting, setWizSubmitting] = useState(false);

  // Budget Labels state (`BGL`)
  const [labelsData, setLabelsData] = useState<BudgetLabelsResponse | null>(null);
  const [labelBookId, setLabelBookId] = useState("");
  const [labelCode, setLabelCode] = useState("");
  const [labelName, setLabelName] = useState("");
  const [labelDesc, setLabelDesc] = useState("");
  const [editingLabelId, setEditingLabelId] = useState<string | null>(null);

  // Ledger Setup state (`LES`)
  const [setupScopeBookId, setSetupScopeBookId] = useState("");
  const [setupBundle, setSetupBundle] = useState<LedgerSetupBundle | null>(null);
  const [setupForm, setSetupForm] = useState<LedgerSetupFields>(DEFAULT_SETUP_FIELDS);
  const [setupComment, setSetupComment] = useState("");

  // Dismissable Modal feedback
  const [notice, setNotice] = useState<{
    open: boolean;
    tone: "success" | "error" | "warning" | "info";
    title: string;
    message: string;
  }>({ open: false, tone: "info", title: "", message: "" });

  const showNotice = useCallback(
    (tone: "success" | "error" | "warning" | "info", title: string, message: string) => {
      setNotice({ open: true, tone, title, message });
    },
    [],
  );

  // Load authorized Business Units
  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const { data } = await ledgerAPI.listBooks();
        if (!active) return;
        const list = data.business_units || [];
        setBuOptions(list);
        if (!selectedBuId && list.length > 0) {
          setSelectedBuId(list[0].id);
        } else if (initialBusinessUnitId) {
          setSelectedBuId(initialBusinessUnitId);
        }
      } catch (err) {
        if (active) showNotice("error", "Access Error", extractApiError(err, "Unable to load Business Units."));
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [initialBusinessUnitId, showNotice]);

  const loadSectionData = useCallback(async () => {
    if (!selectedBuId) return;
    setLoading(true);
    try {
      const [bkResp, lblResp, stpResp] = await Promise.all([
        ledgerAPI.listBooks({
          business_unit_id: selectedBuId,
          search: search.trim() || undefined,
          ledger_type: typeFilter,
          status: statusFilter,
        }),
        ledgerAPI.listBudgetLabels(selectedBuId),
        ledgerAPI.getLedgerSetup(selectedBuId, setupScopeBookId || undefined),
      ]);
      setBooksData(bkResp.data);
      setLabelsData(lblResp.data);
      setSetupBundle(stpResp.data);
      const targetFields = setupScopeBookId
        ? stpResp.data.ledger_override || stpResp.data.effective
        : stpResp.data.bu_default;
      setSetupForm({
        posting_control: targetFields.posting_control,
        journal_numbering_prefix: targetFields.journal_numbering_prefix,
        allow_provisional_postings: targetFields.allow_provisional_postings,
        require_balanced_journals: targetFields.require_balanced_journals,
        period_restriction_mode: targetFields.period_restriction_mode,
        min_open_period: targetFields.min_open_period,
        max_open_period: targetFields.max_open_period,
        enforce_budget_check: targetFields.enforce_budget_check,
        allow_manual_journals: targetFields.allow_manual_journals,
        allow_import_postings: targetFields.allow_import_postings,
        require_reference: targetFields.require_reference,
        require_description: targetFields.require_description,
        reporting_visibility: targetFields.reporting_visibility,
        custom_rules_json: targetFields.custom_rules_json || {},
      });
    } catch (err) {
      showNotice("error", "Load Failed", extractApiError(err, "Failed to load Multi-Ledger data."));
    } finally {
      setLoading(false);
    }
  }, [selectedBuId, search, typeFilter, statusFilter, setupScopeBookId, showNotice]);

  useEffect(() => {
    void loadSectionData();
  }, [loadSectionData]);

  const currentBu = useMemo(
    () => buOptions.find((u) => u.id === selectedBuId) || null,
    [buOptions, selectedBuId],
  );

  // ── Guided Budget Creation Handlers ────────────────────────────────────────
  const openWizard = () => {
    const firstAvail = booksData?.available_budget_codes[0] || "";
    setWizCode(firstAvail);
    setWizName("");
    setWizDesc("");
    setWizLabelCode(firstAvail ? `BDG${firstAvail}` : "");
    setWizLabelName("");
    setWizLabelDesc("");
    setWizCustomizeSetup(false);
    setWizSetup(DEFAULT_SETUP_FIELDS);
    setWizardStep(1);
    setWizardOpen(true);
  };

  const handleWizardSubmit = async () => {
    if (!selectedBuId || !wizCode || !wizName.trim()) {
      showNotice("warning", "Validation Error", "Business Unit, Ledger Code (B-K), and Ledger Name are required.");
      return;
    }
    setWizSubmitting(true);
    try {
      const { data } = await ledgerAPI.createBudgetLedger({
        business_unit_id: selectedBuId,
        ledger_code: wizCode,
        ledger_name: wizName.trim(),
        description: wizDesc.trim(),
        label_code: wizLabelCode.trim(),
        label_name: wizLabelName.trim(),
        label_description: wizLabelDesc.trim(),
        setup_overrides: wizCustomizeSetup ? wizSetup : null,
      });
      setWizardOpen(false);
      await loadSectionData();
      showNotice(
        "success",
        `Budget Ledger ${data.ledger_code} Created`,
        `Ledger ${data.ledger_code} (${data.ledger_name}) was created in shared ledger_books for ${data.business_unit_code}.`,
      );
    } catch (err) {
      showNotice("error", "Creation Blocked", extractApiError(err, "Failed to create Budget Ledger."));
    } finally {
      setWizSubmitting(false);
    }
  };

  // ── Amend Ledger Book Handlers ─────────────────────────────────────────────
  const handleAmendSave = async () => {
    if (!amendBook) return;
    try {
      const { data } = await ledgerAPI.amendBook(amendBook.id, {
        ledger_name: amendName.trim(),
        description: amendDesc.trim(),
        status: amendStatus,
        comment: amendComment.trim(),
      });
      setAmendBook(null);
      await loadSectionData();
      showNotice("success", `Ledger ${data.ledger_code} Updated`, `Saved updates for Ledger ${data.ledger_code} (${data.status_display}).`);
    } catch (err) {
      showNotice("error", "Update Blocked", extractApiError(err, "Failed to update ledger book."));
    }
  };

  // ── Budget Label Handlers ──────────────────────────────────────────────────
  const handleSaveLabel = async () => {
    if (!selectedBuId || !labelBookId || !labelCode.trim() || !labelName.trim()) {
      showNotice("warning", "Missing Fields", "Select a Budget Ledger (B-K) and provide Label Code and Label Name.");
      return;
    }
    try {
      if (editingLabelId) {
        await ledgerAPI.amendBudgetLabel(editingLabelId, {
          ledger_book_id: labelBookId,
          label_code: labelCode.trim(),
          label_name: labelName.trim(),
          description: labelDesc.trim(),
        });
      } else {
        await ledgerAPI.createBudgetLabel({
          business_unit_id: selectedBuId,
          ledger_book_id: labelBookId,
          label_code: labelCode.trim(),
          label_name: labelName.trim(),
          description: labelDesc.trim(),
        });
      }
      setEditingLabelId(null);
      setLabelBookId("");
      setLabelCode("");
      setLabelName("");
      setLabelDesc("");
      await loadSectionData();
      showNotice("success", "Budget Label Saved", "Budget Label was saved and linked to the selected Budget Ledger.");
    } catch (err) {
      showNotice("error", "Budget Label Error", extractApiError(err, "Unable to save Budget Label."));
    }
  };

  // ── Ledger Setup Handlers ──────────────────────────────────────────────────
  const handleSaveLedgerSetup = async (clearOverride = false) => {
    if (!selectedBuId) return;
    try {
      await ledgerAPI.saveLedgerSetup({
        business_unit_id: selectedBuId,
        ledger_book_id: setupScopeBookId || null,
        clear_override: clearOverride,
        comment: setupComment.trim(),
        ...setupForm,
      });
      setSetupComment("");
      await loadSectionData();
      showNotice(
        "success",
        "Ledger Setup Updated",
        clearOverride
          ? "Reverted ledger override back to Business-Unit-wide default Ledger Setup."
          : "Saved Ledger Setup rules and period controls.",
      );
    } catch (err) {
      showNotice("error", "Ledger Setup Error", extractApiError(err, "Failed to update Ledger Setup."));
    }
  };

  return (
    <div className="space-y-5 text-xs text-[#1F1F1F]">
      <NoticeModal
        open={notice.open}
        tone={notice.tone}
        title={notice.title}
        message={notice.message}
        onClose={() => setNotice((prev) => ({ ...prev, open: false }))}
      />

      {/* Shared Canonical Header & Business Unit Selector */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#C8CDD2] pb-4">
        <div>
          <span className="text-[11px] font-semibold uppercase tracking-wider text-[#287EAD]">
            {section === "ledger-books"
              ? "General Ledger > Setup > Ledger Books (LGB)"
              : section === "budget-labels"
              ? "General Ledger > Setup > Budget Labels (BGL)"
              : "General Ledger > Setup > Ledger Setup (LES)"}
          </span>
          <h1 className="mt-0.5 text-xl font-semibold text-[#1F1F1F]">
            {section === "ledger-books"
              ? "Multi-Ledger Administration"
              : section === "budget-labels"
              ? "Budget Labels Administration"
              : "Ledger Setup Configuration"}
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="w-64">
            <CustomListbox
              ariaLabel="Select Business Unit"
              value={selectedBuId}
              placeholder="Select Business Unit..."
              options={buOptions.map((u) => ({
                value: u.id,
                label: `${u.code} — ${u.name} (${u.group_code})`,
              }))}
              onChange={(v) => {
                setSelectedBuId(v);
                setSetupScopeBookId("");
              }}
            />
          </div>
          <button
            type="button"
            onClick={() => void loadSectionData()}
            className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 font-medium hover:bg-[#F6F8FC]"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Refresh</span>
          </button>
          {section === "ledger-books" && canAdmin && (
            <button
              type="button"
              disabled={!selectedBuId || (booksData?.available_budget_codes.length || 0) === 0}
              onClick={openWizard}
              className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Create Budget Ledger</span>
            </button>
          )}
        </div>
      </div>

      {!selectedBuId ? (
        <div className="border border-dashed border-[#C8CDD2] bg-[#F8FAFC] p-10 text-center text-sm text-[#5F6368]">
          Select an authorized Business Unit to manage its Multi-Ledger configuration.
        </div>
      ) : loading && !booksData ? (
        <div className="p-10 text-center text-sm text-[#5F6368]">Loading Multi-Ledger configuration...</div>
      ) : (
        <>
          {/* ── SECTION 1: LEDGER BOOKS (`LGB`) ───────────────────────────── */}
          {section === "ledger-books" && booksData && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="relative w-64">
                    <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-[#5F6368]" />
                    <input
                      type="text"
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      placeholder="Search code, name, label..."
                      className="w-full border border-[#C8CDD2] bg-white py-1.5 pl-8 pr-2.5 text-xs focus:border-[#287EAD] focus:outline-none"
                    />
                  </div>
                  <div className="w-40">
                    <CustomListbox
                      ariaLabel="Filter Ledger Type"
                      value={typeFilter}
                      options={[
                        { value: "", label: "All Types" },
                        { value: "ACTUAL", label: "Actual (A)" },
                        { value: "BUDGET", label: "Budget (B-K)" },
                      ]}
                      onChange={(v) => setTypeFilter(v as "" | "ACTUAL" | "BUDGET")}
                    />
                  </div>
                  <div className="w-36">
                    <CustomListbox
                      ariaLabel="Filter Ledger Status"
                      value={statusFilter}
                      options={[
                        { value: "", label: "All Statuses" },
                        { value: "ACTIVE", label: "Active" },
                        { value: "INACTIVE", label: "Inactive" },
                      ]}
                      onChange={(v) => setStatusFilter(v as "" | "ACTIVE" | "INACTIVE")}
                    />
                  </div>
                </div>

                <div className="text-[11px] text-[#5F6368]">
                  Available Optional Budget Codes:{" "}
                  <strong className="font-mono text-[#1F1F1F]">
                    {booksData.available_budget_codes.length > 0
                      ? booksData.available_budget_codes.join(", ")
                      : "All B-K created"}
                  </strong>
                </div>
              </div>

              <div className="overflow-x-auto border border-[#C8CDD2] bg-white">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase tracking-wider text-[#5F6368]">
                    <tr>
                      <th className="px-4 py-2.5">Code</th>
                      <th className="px-4 py-2.5">Ledger Name</th>
                      <th className="px-4 py-2.5">Type</th>
                      <th className="px-4 py-2.5">Budget Label</th>
                      <th className="px-4 py-2.5">Status</th>
                      <th className="px-4 py-2.5">Assigned Purpose</th>
                      <th className="px-4 py-2.5 text-right">Transactions</th>
                      <th className="px-4 py-2.5">Last Modified</th>
                      <th className="px-4 py-2.5 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E3E8EF]">
                    {booksData.results.map((bk) => (
                      <tr
                        key={bk.id}
                        className={clsx(
                          "hover:bg-[#F6F8FC]/80",
                          bk.ledger_code === "A" && "bg-[#EEF6FC]/40",
                        )}
                      >
                        <td className="px-4 py-2.5 font-mono text-sm font-bold text-[#287EAD]">
                          {bk.ledger_code}
                        </td>
                        <td className="px-4 py-2.5">
                          <div className="font-medium text-[#1F1F1F]">{bk.ledger_name}</div>
                          {bk.description && (
                            <div className="max-w-xs truncate text-[11px] text-[#5F6368]">{bk.description}</div>
                          )}
                        </td>
                        <td className="px-4 py-2.5">
                          <span
                            className={clsx(
                              "font-semibold",
                              bk.ledger_type === "ACTUAL" ? "text-[#287EAD]" : "text-slate-700",
                            )}
                          >
                            {bk.ledger_type_display}
                          </span>
                        </td>
                        <td className="px-4 py-2.5">
                          {bk.budget_label ? (
                            <span>
                              <strong className="font-mono">{bk.budget_label.label_code}</strong> —{" "}
                              {bk.budget_label.label_name}
                            </span>
                          ) : (
                            <span className="text-[#5F6368]">—</span>
                          )}
                        </td>
                        <td className="px-4 py-2.5">
                          <span
                            className={clsx(
                              "font-semibold",
                              bk.status === "ACTIVE" ? "text-emerald-700" : "text-slate-500",
                            )}
                          >
                            {bk.status_display}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 text-[#444746]">{bk.assigned_purpose_summary}</td>
                        <td className="px-4 py-2.5 text-right font-mono text-[#5F6368]">
                          {bk.transaction_count}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2.5 text-[11px] text-[#5F6368]">
                          {new Date(bk.updated_at).toLocaleDateString()}
                        </td>
                        <td className="px-4 py-2.5 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={async () => {
                                try {
                                  const resp = await ledgerAPI.getBookDetail(bk.id);
                                  setDetailBook(resp.data);
                                } catch (err) {
                                  showNotice("error", "Details Error", extractApiError(err, "Unable to inspect ledger details."));
                                }
                              }}
                              className="inline-flex items-center gap-1 border border-[#C8CDD2] bg-white px-2.5 py-1 text-[11px] hover:bg-[#F6F8FC]"
                            >
                              <Eye className="h-3 w-3" />
                              <span>Details</span>
                            </button>
                            {canAdmin && (
                              <button
                                type="button"
                                onClick={() => {
                                  setAmendBook(bk);
                                  setAmendName(bk.ledger_name);
                                  setAmendDesc(bk.description);
                                  setAmendStatus(bk.status);
                                  setAmendComment("");
                                }}
                                className="inline-flex items-center gap-1 border border-[#C8CDD2] bg-white px-2.5 py-1 text-[11px] hover:bg-[#F6F8FC]"
                              >
                                <Pencil className="h-3 w-3" />
                                <span>Amend</span>
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* ── SECTION 2: BUDGET LABELS (`BGL`) ──────────────────────────── */}
          {section === "budget-labels" && labelsData && (
            <div className="space-y-4">
              {canAdmin && (
                <div className="space-y-3 border border-[#C8CDD2] bg-[#F8FAFC] p-4">
                  <div className="flex items-center gap-2 font-semibold">
                    <Tag className="h-4 w-4 text-[#287EAD]" />
                    <span>{editingLabelId ? "Amend Budget Label" : "Create & Assign Budget Label (B-K)"}</span>
                  </div>
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
                    <div>
                      <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                        Budget Ledger (B-K)
                      </label>
                      <CustomListbox
                        ariaLabel="Target Budget Ledger"
                        value={labelBookId}
                        placeholder="Select Budget Ledger..."
                        options={labelsData.available_budget_books.map((b) => ({
                          value: b.id,
                          label: `Ledger ${b.ledger_code} — ${b.ledger_name}`,
                        }))}
                        onChange={setLabelBookId}
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                        Label Code
                      </label>
                      <input
                        type="text"
                        maxLength={20}
                        value={labelCode}
                        onChange={(e) => setLabelCode(e.target.value.toUpperCase())}
                        placeholder="e.g. ORIG"
                        className="w-full border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs uppercase focus:border-[#287EAD] focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                        Label Name
                      </label>
                      <input
                        type="text"
                        maxLength={100}
                        value={labelName}
                        onChange={(e) => setLabelName(e.target.value)}
                        placeholder="e.g. Original Approved Budget"
                        className="w-full border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs focus:border-[#287EAD] focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                        Description
                      </label>
                      <input
                        type="text"
                        value={labelDesc}
                        onChange={(e) => setLabelDesc(e.target.value)}
                        placeholder="Optional purpose notes..."
                        className="w-full border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs focus:border-[#287EAD] focus:outline-none"
                      />
                    </div>
                  </div>
                  <div className="flex justify-end gap-2">
                    {editingLabelId && (
                      <button
                        type="button"
                        onClick={() => {
                          setEditingLabelId(null);
                          setLabelBookId("");
                          setLabelCode("");
                          setLabelName("");
                          setLabelDesc("");
                        }}
                        className="border border-[#C8CDD2] bg-white px-3 py-1.5 font-medium"
                      >
                        Cancel Edit
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => void handleSaveLabel()}
                      className="bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92]"
                    >
                      {editingLabelId ? "Update Label" : "Save Budget Label"}
                    </button>
                  </div>
                </div>
              )}

              <div className="overflow-x-auto border border-[#C8CDD2] bg-white">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase text-[#5F6368]">
                    <tr>
                      <th className="px-4 py-2.5">Ledger Code</th>
                      <th className="px-4 py-2.5">Label Code</th>
                      <th className="px-4 py-2.5">Label Name</th>
                      <th className="px-4 py-2.5">Description</th>
                      <th className="px-4 py-2.5">Ledger Status</th>
                      <th className="px-4 py-2.5 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E3E8EF]">
                    {labelsData.results.length === 0 ? (
                      <tr>
                        <td colSpan={6} className="px-4 py-8 text-center text-[#5F6368]">
                          No Budget Labels configured yet for {labelsData.business_unit_code}.
                        </td>
                      </tr>
                    ) : (
                      labelsData.results.map((lbl) => (
                        <tr key={lbl.id} className="hover:bg-[#F6F8FC]/70">
                          <td className="px-4 py-2.5 font-mono font-bold text-[#287EAD]">
                            Ledger {lbl.ledger_code}
                          </td>
                          <td className="px-4 py-2.5 font-mono font-semibold">{lbl.label_code}</td>
                          <td className="px-4 py-2.5 font-medium">{lbl.label_name}</td>
                          <td className="px-4 py-2.5 text-[#5F6368]">{lbl.description || "—"}</td>
                          <td className="px-4 py-2.5">
                            <span className={lbl.ledger_status === "ACTIVE" ? "text-emerald-700 font-semibold" : "text-slate-500"}>
                              {lbl.ledger_status}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 text-right">
                            {canAdmin && (
                              <button
                                type="button"
                                onClick={() => {
                                  setEditingLabelId(lbl.id);
                                  setLabelBookId(lbl.ledger_book_id);
                                  setLabelCode(lbl.label_code);
                                  setLabelName(lbl.label_name);
                                  setLabelDesc(lbl.description);
                                }}
                                className="inline-flex items-center gap-1 border border-[#C8CDD2] bg-white px-2.5 py-1 text-[11px] hover:bg-[#F6F8FC]"
                              >
                                <Pencil className="h-3 w-3" />
                                <span>Amend</span>
                              </button>
                            )}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* ── SECTION 3: LEDGER SETUP (`LES`) ───────────────────────────── */}
          {section === "ledger-setup" && setupBundle && booksData && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 border border-[#C8CDD2] bg-[#F8FAFC] p-4">
                <div>
                  <div className="flex items-center gap-2 font-semibold">
                    <Settings2 className="h-4 w-4 text-[#287EAD]" />
                    <span>Scope: {setupScopeBookId ? "Ledger-Specific Override" : "Business-Unit-Wide Default Rules"}</span>
                  </div>
                  <p className="mt-0.5 text-[#5F6368]">
                    Shared rules sit on the Business Unit default without duplication; override only when a specific ledger differs.
                    BU Effective Max Periods: <strong>{setupBundle.bu_effective_max_periods}</strong>
                  </p>
                </div>
                <div className="w-72">
                  <CustomListbox
                    ariaLabel="Ledger Setup Scope"
                    value={setupScopeBookId}
                    options={[
                      { value: "", label: `BU Default (${setupBundle.business_unit_code})` },
                      ...booksData.results.map((b) => ({
                        value: b.id,
                        label: `Override: Ledger ${b.ledger_code} — ${b.ledger_name}`,
                      })),
                    ]}
                    onChange={setSetupScopeBookId}
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4 border border-[#C8CDD2] bg-white p-5 md:grid-cols-3">
                <div>
                  <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                    Posting Control
                  </label>
                  <CustomListbox
                    ariaLabel="Posting Control"
                    disabled={!canAdmin}
                    value={setupForm.posting_control}
                    options={[
                      { value: "OPEN", label: "Open" },
                      { value: "CONTROLLED", label: "Controlled" },
                      { value: "SUSPENDED", label: "Suspended" },
                    ]}
                    onChange={(v) =>
                      setSetupForm((p) => ({ ...p, posting_control: v as LedgerSetupFields["posting_control"] }))
                    }
                  />
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                    Period Restriction Mode
                  </label>
                  <CustomListbox
                    ariaLabel="Period Restriction"
                    disabled={!canAdmin}
                    value={setupForm.period_restriction_mode}
                    options={[
                      { value: "OPEN_PERIODS_ONLY", label: "Open Periods Only" },
                      { value: "ALLOW_FUTURE_PERIODS", label: "Allow Future Periods" },
                      { value: "CLOSED", label: "Closed" },
                    ]}
                    onChange={(v) =>
                      setSetupForm((p) => ({
                        ...p,
                        period_restriction_mode: v as LedgerSetupFields["period_restriction_mode"],
                      }))
                    }
                  />
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                    Reporting Visibility
                  </label>
                  <CustomListbox
                    ariaLabel="Reporting Visibility"
                    disabled={!canAdmin}
                    value={setupForm.reporting_visibility}
                    options={[
                      { value: "STANDARD", label: "Standard Reporting" },
                      { value: "CONSOLIDATION_INCLUDED", label: "Include in Consolidation" },
                      { value: "EXCLUDED", label: "Excluded" },
                    ]}
                    onChange={(v) =>
                      setSetupForm((p) => ({
                        ...p,
                        reporting_visibility: v as LedgerSetupFields["reporting_visibility"],
                      }))
                    }
                  />
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                    Journal Number Prefix
                  </label>
                  <input
                    type="text"
                    disabled={!canAdmin}
                    maxLength={16}
                    value={setupForm.journal_numbering_prefix}
                    onChange={(e) =>
                      setSetupForm((p) => ({ ...p, journal_numbering_prefix: e.target.value.toUpperCase() }))
                    }
                    className="w-full border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs uppercase focus:border-[#287EAD] focus:outline-none"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                    Min Open Period (1..{setupBundle.bu_effective_max_periods})
                  </label>
                  <input
                    type="number"
                    disabled={!canAdmin}
                    min={1}
                    max={setupBundle.bu_effective_max_periods}
                    value={setupForm.min_open_period ?? ""}
                    onChange={(e) =>
                      setSetupForm((p) => ({
                        ...p,
                        min_open_period: e.target.value ? Number(e.target.value) : null,
                      }))
                    }
                    className="w-full border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs focus:border-[#287EAD] focus:outline-none"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                    Max Open Period (1..{setupBundle.bu_effective_max_periods})
                  </label>
                  <input
                    type="number"
                    disabled={!canAdmin}
                    min={1}
                    max={setupBundle.bu_effective_max_periods}
                    value={setupForm.max_open_period ?? ""}
                    onChange={(e) =>
                      setSetupForm((p) => ({
                        ...p,
                        max_open_period: e.target.value ? Number(e.target.value) : null,
                      }))
                    }
                    className="w-full border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs focus:border-[#287EAD] focus:outline-none"
                  />
                </div>

                <div className="grid grid-cols-2 gap-2.5 md:col-span-3 md:grid-cols-3">
                  {(
                    [
                      ["require_balanced_journals", "Require Balanced Journals"],
                      ["allow_provisional_postings", "Allow Provisional Postings"],
                      ["enforce_budget_check", "Enforce Budget Check"],
                      ["allow_manual_journals", "Allow Manual Journals"],
                      ["allow_import_postings", "Allow Import Postings"],
                      ["require_reference", "Require Source Reference"],
                      ["require_description", "Require Line Description"],
                    ] as const
                  ).map(([field, label]) => (
                    <label key={field} className="inline-flex items-center gap-2 text-xs text-[#444746]">
                      <input
                        type="checkbox"
                        disabled={!canAdmin}
                        checked={Boolean(setupForm[field])}
                        onChange={(e) => setSetupForm((p) => ({ ...p, [field]: e.target.checked }))}
                        className="accent-[#287EAD]"
                      />
                      <span>{label}</span>
                    </label>
                  ))}
                </div>
              </div>

              {canAdmin && (
                <div className="flex flex-wrap items-center justify-between gap-2 border border-[#C8CDD2] bg-[#F8FAFC] px-4 py-3">
                  <input
                    type="text"
                    value={setupComment}
                    onChange={(e) => setSetupComment(e.target.value)}
                    placeholder="Audit comment for Ledger Setup..."
                    className="min-w-[220px] flex-1 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs focus:border-[#287EAD] focus:outline-none"
                  />
                  <div className="flex items-center gap-2">
                    {setupScopeBookId && setupBundle.ledger_override && (
                      <button
                        type="button"
                        onClick={() => void handleSaveLedgerSetup(true)}
                        className="border border-[#C8CDD2] bg-white px-3 py-1.5 font-medium hover:bg-[#F6F8FC]"
                      >
                        Revert to BU Default
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => void handleSaveLedgerSetup(false)}
                      className="bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92]"
                    >
                      Save Ledger Setup
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </>
      )}

      {/* ── 5-Step Guided Budget Ledger Creation Wizard Modal ─────────────── */}
      {wizardOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4">
          <div className="flex max-h-[90vh] w-full max-w-2xl flex-col border border-[#C8CDD2] bg-white shadow-2xl">
            <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3.5">
              <div>
                <span className="text-[11px] font-semibold uppercase tracking-wider text-[#287EAD]">
                  Guided Budget Ledger Creation • Step {wizardStep} of 5
                </span>
                <h3 className="mt-0.5 text-sm font-semibold">
                  Create Budget Ledger in Shared `ledger_books`
                </h3>
              </div>
              <button type="button" onClick={() => setWizardOpen(false)}>
                <X className="h-4 w-4 text-[#5F6368]" />
              </button>
            </div>

            <div className="flex-1 space-y-4 overflow-y-auto p-5 text-xs">
              {wizardStep === 1 && (
                <div className="space-y-3">
                  <div className="font-semibold">Step 1: Confirm Target Business Unit</div>
                  <div className="border border-[#C8CDD2] bg-[#F8FAFC] p-3">
                    Business Unit: <strong>{currentBu?.code} — {currentBu?.name}</strong> ({currentBu?.group_code})
                  </div>
                  <p className="text-[#5F6368]">
                    This wizard creates a logical Budget Ledger book entry in shared <code>ledger_books</code> — no physical transaction table is generated.
                  </p>
                </div>
              )}

              {wizardStep === 2 && (
                <div className="space-y-3">
                  <div className="font-semibold">Step 2: Select Available Budget Ledger Code (B–K)</div>
                  <div className="grid grid-cols-5 gap-2">
                    {(booksData?.available_budget_codes || []).map((c) => (
                      <button
                        key={c}
                        type="button"
                        onClick={() => {
                          setWizCode(c);
                          if (!wizLabelCode) setWizLabelCode(`BDG${c}`);
                        }}
                        className={clsx(
                          "border py-2.5 font-mono text-sm font-bold",
                          wizCode === c
                            ? "border-[#287EAD] bg-[#EEF6FC] text-[#287EAD]"
                            : "border-[#C8CDD2] bg-white hover:bg-[#F6F8FC]",
                        )}
                      >
                        {c}
                      </button>
                    ))}
                  </div>
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    <div>
                      <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">Ledger Name *</label>
                      <input
                        type="text"
                        value={wizName}
                        onChange={(e) => setWizName(e.target.value)}
                        placeholder="e.g. Revised Operating Budget"
                        className="w-full border border-[#C8CDD2] px-2.5 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">Description</label>
                      <input
                        type="text"
                        value={wizDesc}
                        onChange={(e) => setWizDesc(e.target.value)}
                        placeholder="Optional ledger description..."
                        className="w-full border border-[#C8CDD2] px-2.5 py-1.5"
                      />
                    </div>
                  </div>
                </div>
              )}

              {wizardStep === 3 && (
                <div className="space-y-3">
                  <div className="font-semibold">Step 3: Configure Budget Label</div>
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    <div>
                      <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">Label Code</label>
                      <input
                        type="text"
                        maxLength={20}
                        value={wizLabelCode}
                        onChange={(e) => setWizLabelCode(e.target.value.toUpperCase())}
                        placeholder={`e.g. BDG${wizCode}`}
                        className="w-full border border-[#C8CDD2] px-2.5 py-1.5 uppercase"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">Label Name</label>
                      <input
                        type="text"
                        maxLength={100}
                        value={wizLabelName}
                        onChange={(e) => setWizLabelName(e.target.value)}
                        placeholder={wizName || "Descriptive budget purpose..."}
                        className="w-full border border-[#C8CDD2] px-2.5 py-1.5"
                      />
                    </div>
                    <div className="md:col-span-2">
                      <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">Label Description</label>
                      <input
                        type="text"
                        value={wizLabelDesc}
                        onChange={(e) => setWizLabelDesc(e.target.value)}
                        className="w-full border border-[#C8CDD2] px-2.5 py-1.5"
                      />
                    </div>
                  </div>
                </div>
              )}

              {wizardStep === 4 && (
                <div className="space-y-3">
                  <div className="font-semibold">Step 4: Ledger Setup Configuration</div>
                  <label className="inline-flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={wizCustomizeSetup}
                      onChange={(e) => setWizCustomizeSetup(e.target.checked)}
                      className="accent-[#287EAD]"
                    />
                    <span>Define ledger-specific rules (unchecked = inherit BU-wide default Ledger Setup cleanly)</span>
                  </label>
                  {wizCustomizeSetup && (
                    <div className="grid grid-cols-2 gap-3 border border-[#C8CDD2] bg-[#F8FAFC] p-3">
                      <div>
                        <label className="mb-1 block text-[11px] font-semibold">Posting Control</label>
                        <CustomListbox
                          ariaLabel="Wizard Posting Control"
                          value={wizSetup.posting_control}
                          options={[
                            { value: "OPEN", label: "Open" },
                            { value: "CONTROLLED", label: "Controlled" },
                            { value: "SUSPENDED", label: "Suspended" },
                          ]}
                          onChange={(v) =>
                            setWizSetup((p) => ({ ...p, posting_control: v as LedgerSetupFields["posting_control"] }))
                          }
                        />
                      </div>
                      <label className="inline-flex items-center gap-2 pt-5">
                        <input
                          type="checkbox"
                          checked={wizSetup.enforce_budget_check}
                          onChange={(e) => setWizSetup((p) => ({ ...p, enforce_budget_check: e.target.checked }))}
                          className="accent-[#287EAD]"
                        />
                        <span>Enforce Budget Checking</span>
                      </label>
                    </div>
                  )}
                </div>
              )}

              {wizardStep === 5 && (
                <div className="space-y-3 border border-[#C8CDD2] bg-[#F8FAFC] p-4">
                  <div className="flex items-center gap-2 font-semibold text-[#287EAD]">
                    <CheckCircle2 className="h-4 w-4" />
                    <span>Step 5: Review &amp; Save Budget Ledger</span>
                  </div>
                  <div>Business Unit: <strong>{currentBu?.code} — {currentBu?.name}</strong></div>
                  <div>Ledger Code &amp; Type: <strong className="font-mono">{wizCode}</strong> (Budget)</div>
                  <div>Ledger Name: <strong>{wizName || "(Missing name)"}</strong></div>
                  <div>Budget Label: <strong>{wizLabelCode || "None"} {wizLabelName ? `— ${wizLabelName}` : ""}</strong></div>
                  <div>Ledger Setup: <strong>{wizCustomizeSetup ? "Ledger-Specific Override" : "Inherit BU Default"}</strong></div>
                </div>
              )}
            </div>

            <div className="flex items-center justify-between border-t border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3">
              <button
                type="button"
                disabled={wizardStep === 1}
                onClick={() => setWizardStep((s) => Math.max(1, s - 1) as typeof wizardStep)}
                className="border border-[#C8CDD2] bg-white px-3.5 py-1.5 font-medium disabled:opacity-40"
              >
                Back
              </button>
              {wizardStep < 5 ? (
                <button
                  type="button"
                  onClick={() => setWizardStep((s) => Math.min(5, s + 1) as typeof wizardStep)}
                  className="bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92]"
                >
                  Next
                </button>
              ) : (
                <button
                  type="button"
                  disabled={wizSubmitting}
                  onClick={() => void handleWizardSubmit()}
                  className="bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                >
                  {wizSubmitting ? "Creating..." : "Create Budget Ledger"}
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* ── Amend Ledger Book Modal ────────────────────────────────────────── */}
      {amendBook && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4">
          <div className="w-full max-w-md border border-[#C8CDD2] bg-white shadow-xl">
            <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3">
              <h3 className="text-sm font-semibold">
                Amend Ledger {amendBook.ledger_code} ({amendBook.business_unit_code})
              </h3>
              <button type="button" onClick={() => setAmendBook(null)}>
                <X className="h-4 w-4 text-[#5F6368]" />
              </button>
            </div>
            <div className="space-y-3 p-5 text-xs">
              <div>
                <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">Ledger Name</label>
                <input
                  type="text"
                  value={amendName}
                  onChange={(e) => setAmendName(e.target.value)}
                  className="w-full border border-[#C8CDD2] px-2.5 py-1.5"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">Description</label>
                <input
                  type="text"
                  value={amendDesc}
                  onChange={(e) => setAmendDesc(e.target.value)}
                  className="w-full border border-[#C8CDD2] px-2.5 py-1.5"
                />
              </div>
              {amendBook.ledger_code !== "A" && (
                <div>
                  <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">Lifecycle Status</label>
                  <CustomListbox
                    ariaLabel="Ledger Status"
                    value={amendStatus}
                    options={[
                      { value: "ACTIVE", label: "Active" },
                      { value: "INACTIVE", label: "Inactive" },
                    ]}
                    onChange={(v) => setAmendStatus(v as "ACTIVE" | "INACTIVE")}
                  />
                </div>
              )}
              <div>
                <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">Comment</label>
                <input
                  type="text"
                  value={amendComment}
                  onChange={(e) => setAmendComment(e.target.value)}
                  className="w-full border border-[#C8CDD2] px-2.5 py-1.5"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setAmendBook(null)} className="border border-[#C8CDD2] px-3 py-1.5">
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => void handleAmendSave()}
                  className="bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92]"
                >
                  Save Changes
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ── Ledger Book Details Modal ─────────────────────────────────────── */}
      {detailBook && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4">
          <div className="flex max-h-[88vh] w-full max-w-3xl flex-col border border-[#C8CDD2] bg-white shadow-2xl">
            <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3.5">
              <div className="flex items-center gap-2">
                <BookOpen className="h-4 w-4 text-[#287EAD]" />
                <h3 className="text-sm font-semibold">
                  Ledger {detailBook.ledger_code} — {detailBook.ledger_name} ({detailBook.business_unit_code})
                </h3>
              </div>
              <button type="button" onClick={() => setDetailBook(null)}>
                <X className="h-4 w-4 text-[#5F6368]" />
              </button>
            </div>
            <div className="flex-1 space-y-4 overflow-y-auto p-5 text-xs">
              <div className="grid grid-cols-2 gap-3 border border-[#C8CDD2] bg-[#F8FAFC] p-3">
                <div>Type: <strong>{detailBook.ledger_type_display}</strong></div>
                <div>Status: <strong>{detailBook.status_display}</strong></div>
                <div>
                  Budget Label:{" "}
                  <strong>
                    {detailBook.budget_label
                      ? `${detailBook.budget_label.label_code} — ${detailBook.budget_label.label_name}`
                      : "None"}
                  </strong>
                </div>
                <div>
                  Assigned Purpose:{" "}
                  <strong>{detailBook.assigned_purposes.length ? detailBook.assigned_purposes.join(", ") : "None"}</strong>
                </div>
                <div>Posting Control: <strong>{detailBook.setup.effective.posting_control}</strong></div>
                <div>Shared Transactions Count: <strong>{detailBook.transaction_count}</strong></div>
              </div>

              <div>
                <h4 className="mb-1.5 text-[11px] font-semibold uppercase text-[#5F6368]">Ledger Audit History</h4>
                {detailBook.audit_history.length === 0 ? (
                  <div className="border border-dashed border-[#C8CDD2] p-4 text-center text-[#5F6368]">
                    No audit entries recorded for this ledger yet.
                  </div>
                ) : (
                  <div className="border border-[#C8CDD2]">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase text-[#5F6368]">
                        <tr>
                          <th className="px-3 py-1.5">Date</th>
                          <th className="px-3 py-1.5">Action</th>
                          <th className="px-3 py-1.5">Operator</th>
                          <th className="px-3 py-1.5">Description</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E3E8EF]">
                        {detailBook.audit_history.map((a) => (
                          <tr key={a.id}>
                            <td className="px-3 py-1.5 font-mono text-[11px] text-[#5F6368]">
                              {a.action_date} {a.action_time}
                            </td>
                            <td className="px-3 py-1.5 font-mono text-[#287EAD]">{a.action_code}</td>
                            <td className="px-3 py-1.5 text-[#5F6368]">{a.operator_email || "system"}</td>
                            <td className="px-3 py-1.5">{a.action_description}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
