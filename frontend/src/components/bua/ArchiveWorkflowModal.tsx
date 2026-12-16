import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  Archive,
  CheckCircle2,
  FileWarning,
  History,
  Play,
  RefreshCw,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import {
  buaAPI,
  type BUAArchiveContext,
  type BUAArchiveFailureReason,
  type BUAArchiveJob,
} from "../../services/api";
import CustomListbox from "../ui/CustomListbox";

interface Props {
  open: boolean;
  target: { id: string; code: string; name: string } | null;
  organizationId?: string;
  onClose: () => void;
  onSuccess: (msg: string) => void;
  onError: (msg: string) => void;
}

const extractErr = (err: unknown, fallback: string): string => {
  const anyErr = err as { response?: { status?: number; data?: unknown } };
  const data = anyErr?.response?.data;
  if (!data) return fallback;
  if (typeof data === "string") {
    return data.trim().startsWith("<") ? `${fallback} (HTTP ${anyErr.response?.status ?? 500})` : data.slice(0, 300);
  }
  if (typeof data === "object" && data !== null) {
    const rec = data as Record<string, unknown>;
    if (typeof rec.detail === "string") return rec.detail;
    const msgs = Object.entries(rec)
      .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(" ") : String(v)}`)
      .filter(Boolean);
    return msgs.length ? msgs.join(" | ").slice(0, 400) : fallback;
  }
  return fallback;
};

const formatCategoryTotal = (val: number | null) =>
  val === null || val === undefined ? <span className="text-[#80868B]">N/A</span> : <span className="font-mono font-semibold">{val}</span>;

export const ArchiveWorkflowModal: React.FC<Props> = ({
  open,
  target,
  organizationId,
  onClose,
  onSuccess,
  onError,
}) => {
  const [tab, setTab] = useState<"execute" | "failures" | "history">("execute");
  const [context, setContext] = useState<BUAArchiveContext | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);

  // Archive options
  const [ledgerArchive, setLedgerArchive] = useState(false);
  const [archivePeriod, setArchivePeriod] = useState("");
  const [ofArchive, setOfArchive] = useState(false);
  const [archiveCutoffDate, setArchiveCutoffDate] = useState("");
  const [switchOffAuditing, setSwitchOffAuditing] = useState(false);
  const [generateFailures, setGenerateFailures] = useState(true);
  const [comment, setComment] = useState("");

  // Delete Only (Archive BU exclusive)
  const [deleteOnlyConfirm, setDeleteOnlyConfirm] = useState(false);
  const [deleteConfirmCode, setDeleteConfirmCode] = useState("");

  // Active running job monitor
  const [activeJob, setActiveJob] = useState<BUAArchiveJob | null>(null);

  // History & Failure Reasons
  const [history, setHistory] = useState<BUAArchiveJob[]>([]);
  const [selectedHistoryJob, setSelectedHistoryJob] = useState<BUAArchiveJob | null>(null);
  const [historySearch, setHistorySearch] = useState("");
  const [historyFrom, setHistoryFrom] = useState("");
  const [historyTo, setHistoryTo] = useState("");

  const [failures, setFailures] = useState<BUAArchiveFailureReason[]>([]);
  const [txTypes, setTxTypes] = useState<string[]>([]);
  const [txTypeFilter, setTxTypeFilter] = useState("ALL");
  const [failureArchiveFilter, setFailureArchiveFilter] = useState("");
  const [activeOnlyFilter, setActiveOnlyFilter] = useState("true");

  const loadContext = async (buId: string) => {
    setLoading(true);
    try {
      const { data } = await buaAPI.getArchiveContext(buId);
      setContext(data);
    } catch (err) {
      onError(extractErr(err, "Failed to load Business Unit archive context."));
    } finally {
      setLoading(false);
    }
  };

  const loadHistory = async () => {
    if (!target) return;
    try {
      const { data } = await buaAPI.listArchiveHistory({
        organization_id: organizationId,
        bu_code: target.code,
        archive_code: historySearch.trim() || undefined,
        date_from: historyFrom || undefined,
        date_to: historyTo || undefined,
      });
      setHistory(data.results);
      if (data.results.length > 0 && !selectedHistoryJob) {
        setSelectedHistoryJob(data.results[0]);
      }
    } catch (err) {
      onError(extractErr(err, "Failed to load archive history."));
    }
  };

  const loadFailures = async () => {
    if (!target) return;
    try {
      const { data } = await buaAPI.listArchiveFailureReasons({
        organization_id: organizationId,
        bu_code: target.code,
        transaction_type: txTypeFilter !== "ALL" ? txTypeFilter : undefined,
        archive_code: failureArchiveFilter.trim() || undefined,
        active_only: activeOnlyFilter,
      });
      setFailures(data.results);
      setTxTypes(data.transaction_types);
    } catch (err) {
      onError(extractErr(err, "Failed to load archive failure reasons."));
    }
  };

  useEffect(() => {
    if (!open || !target) return;
    setTab("execute");
    setActiveJob(null);
    setDeleteOnlyConfirm(false);
    setDeleteConfirmCode("");
    setSwitchOffAuditing(false);
    setComment("");
    void loadContext(target.id);
    void loadHistory();
    void loadFailures();
  }, [open, target?.id]);

  // Poll running archive job
  useEffect(() => {
    if (!open || !activeJob) return;
    const terminal = ["COMPLETED", "COMPLETED_WITH_EXCLUSIONS", "COMPLETED_WITH_ERRORS", "FAILED", "CANCELLED"];
    if (terminal.includes(activeJob.operation_job.status)) return;
    const timer = window.setInterval(async () => {
      try {
        const { data: op } = await buaAPI.getJob(activeJob.operation_job.id);
        setActiveJob((prev) => (prev ? { ...prev, operation_job: op } : prev));
        if (terminal.includes(op.status) && target) {
          void loadContext(target.id);
          void loadHistory();
          void loadFailures();
        }
      } catch {
        // Ignore transient poll errors
      }
    }, 1500);
    return () => window.clearInterval(timer);
  }, [open, activeJob?.id, activeJob?.operation_job.status]);

  if (!open || !target) return null;

  const isArchiveBu = Boolean(context?.prerequisites.is_archive_bu);

  const handleStartArchive = async (deleteOnly: boolean) => {
    setBusy(true);
    try {
      const { data } = await buaAPI.executeArchiveJob(target.id, {
        is_delete_only: deleteOnly,
        confirm_delete_only: deleteOnly ? deleteOnlyConfirm : false,
        confirm_bu_code: deleteOnly ? deleteConfirmCode.trim().toUpperCase() : "",
        ledger_archive: deleteOnly ? false : ledgerArchive,
        archive_period: !deleteOnly && ledgerArchive && archivePeriod ? Number(archivePeriod) : null,
        order_fulfilment_archive: deleteOnly ? false : ofArchive,
        archive_cutoff_date: !deleteOnly && ofArchive && archiveCutoffDate ? archiveCutoffDate : null,
        switch_off_detail_auditing: switchOffAuditing,
        generate_failure_reasons: generateFailures,
        comment: comment.trim(),
      });
      setActiveJob(data);
      onSuccess(`${deleteOnly ? "Delete Only" : "Archive"} job ${data.archive_code} started.`);
      void loadHistory();
    } catch (err) {
      onError(extractErr(err, "Failed to start archive job."));
    } finally {
      setBusy(false);
    }
  };

  const handleCancelJob = async () => {
    if (!activeJob) return;
    setBusy(true);
    try {
      const { data } = await buaAPI.cancelArchiveJob(activeJob.id);
      setActiveJob(data);
      onSuccess(`Cancellation requested for ${data.archive_code}.`);
    } catch (err) {
      onError(extractErr(err, "Could not cancel archive job."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="flex max-h-[92vh] w-full max-w-6xl flex-col border border-[#C8CDD2] bg-white shadow-xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[#287EAD]">
              Business Unit Archiving • {isArchiveBu ? "Designated Archive BU" : "Live Business Unit"}
            </div>
            <h3 className="text-base font-semibold text-[#1F1F1F]">
              {target.code} — {target.name}
            </h3>
          </div>
          <button type="button" onClick={onClose} className="p-1 text-[#5F6368] hover:text-[#1F1F1F]">
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Tabs */}
        <div className="flex border-b border-[#C8CDD2] bg-[#FAFBFD] px-5">
          {[
            { id: "execute" as const, label: isArchiveBu ? "1. Archive BU / Delete Only" : "1. Archive Configuration", icon: Archive },
            { id: "failures" as const, label: `2. Archive Failure Reasons (${failures.length})`, icon: FileWarning },
            { id: "history" as const, label: `3. Archive History (${history.length})`, icon: History },
          ].map((t) => {
            const Icon = t.icon;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => {
                  setTab(t.id);
                  if (t.id === "history") void loadHistory();
                  if (t.id === "failures") void loadFailures();
                }}
                className={`flex items-center gap-1.5 border-b-2 px-4 py-2.5 text-xs font-semibold transition-colors ${
                  tab === t.id
                    ? "border-[#287EAD] text-[#287EAD]"
                    : "border-transparent text-[#5F6368] hover:text-[#1F1F1F]"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {t.label}
              </button>
            );
          })}
        </div>

        <div className="flex-1 overflow-y-auto p-5 text-xs">
          {loading ? (
            <p className="text-[#5F6368]">Inspecting archive pairing and prerequisites...</p>
          ) : (
            <>
              {/* TAB 1: CONFIG & EXECUTE */}
              {tab === "execute" && context && (
                <div className="space-y-4">
                  {/* Pairing & 10-Point Prerequisites */}
                  <div className="grid gap-4 lg:grid-cols-2">
                    <div className="space-y-2 border border-[#C8CDD2] bg-[#FAFBFD] p-4">
                      <div className="font-semibold uppercase tracking-wide text-[#5F6368]">
                        Archive Pairing &amp; Cutoffs
                      </div>
                      <div className="grid grid-cols-2 gap-2 text-[11px]">
                        <div>
                          <span className="text-[#5F6368]">Live Source BU:</span>{" "}
                          <strong>{context.prerequisites.live_bu?.code || "—"}</strong>
                        </div>
                        <div>
                          <span className="text-[#5F6368]">Archive Target BU:</span>{" "}
                          <strong>{context.prerequisites.archive_bu?.code || "Not Paired"}</strong>
                        </div>
                        <div>
                          <span className="text-[#5F6368]">Financial Calendar:</span>{" "}
                          <strong>
                            {context.calendar
                              ? `${context.calendar.code} (Open Period: ${context.calendar.current_open_period})`
                              : "None"}
                          </strong>
                        </div>
                        <div>
                          <span className="text-[#5F6368]">Login Date:</span>{" "}
                          <strong className="font-mono">{context.login_date}</strong>
                        </div>
                      </div>
                    </div>

                    <div className="space-y-2 border border-[#C8CDD2] bg-white p-4">
                      <div className="font-semibold uppercase tracking-wide text-[#5F6368]">
                        Installed Module Adapters
                      </div>
                      <div className="space-y-1.5 text-[11px]">
                        <div className="flex items-center justify-between">
                          <span>{context.modules.ledger_archive.label}</span>
                          <span
                            className={`border px-1.5 py-0.5 text-[10px] font-semibold ${
                              context.modules.ledger_archive.implemented
                                ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                                : "border-amber-200 bg-amber-50 text-amber-800"
                            }`}
                          >
                            {context.modules.ledger_archive.implemented ? "Available" : "Pending Phase 7"}
                          </span>
                        </div>
                        {!context.modules.ledger_archive.implemented && (
                          <div className="text-[#5F6368]">{context.modules.ledger_archive.reason}</div>
                        )}
                        <div className="flex items-center justify-between pt-1">
                          <span>{context.modules.order_fulfilment_archive.label}</span>
                          <span
                            className={`border px-1.5 py-0.5 text-[10px] font-semibold ${
                              context.modules.order_fulfilment_archive.implemented
                                ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                                : "border-amber-200 bg-amber-50 text-amber-800"
                            }`}
                          >
                            {context.modules.order_fulfilment_archive.implemented ? "Available" : "Not Implemented"}
                          </span>
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* 10 Prerequisites Table */}
                  <div className="border border-[#C8CDD2]">
                    <div className="border-b border-[#C8CDD2] bg-[#F6F8FC] px-3 py-2 text-[11px] font-semibold uppercase text-[#5F6368]">
                      Pre-Archive Safety Checks (10-Point Verification)
                    </div>
                    <div className="grid gap-1 p-3 sm:grid-cols-2">
                      {context.prerequisites.checks.map((chk) => (
                        <div key={chk.key} className="flex items-start gap-2 border border-[#E3E8EF] p-2">
                          {chk.passed ? (
                            <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
                          ) : (
                            <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-600" />
                          )}
                          <div>
                            <div className="font-semibold text-[#1F1F1F]">{chk.label}</div>
                            <div className="text-[11px] text-[#5F6368]">{chk.detail}</div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Delete Only Panel for Archive BUs OR Archive Options for Live BUs */}
                  {isArchiveBu ? (
                    <div className="space-y-3 border border-red-300 bg-red-50 p-4 text-red-900">
                      <div className="flex items-center gap-2 font-semibold">
                        <AlertTriangle className="h-4 w-4" />
                        Delete Only — Archive Business Unit Purge
                      </div>
                      <p>
                        This permanently deletes <strong>{context.business_unit.active_archived_traces}</strong>{" "}
                        archived transaction trace(s) stored in Archive Business Unit <strong>{target.code}</strong>.
                        Live Business Unit data is never touched. Archive History records remain immutable.
                      </p>
                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={deleteOnlyConfirm}
                          onChange={(e) => setDeleteOnlyConfirm(e.target.checked)}
                        />
                        <span>I confirm permanent deletion of archived transactions on {target.code}.</span>
                      </label>
                      <div className="grid gap-3 sm:grid-cols-2">
                        <input
                          value={deleteConfirmCode}
                          onChange={(e) => setDeleteConfirmCode(e.target.value.toUpperCase())}
                          placeholder={`Type '${target.code}' to confirm...`}
                          className="border border-red-300 bg-white px-3 py-1.5 font-mono text-xs text-[#1F1F1F]"
                        />
                        <input
                          value={comment}
                          onChange={(e) => setComment(e.target.value)}
                          placeholder="Audit reason for Delete Only..."
                          className="border border-red-300 bg-white px-3 py-1.5 text-xs text-[#1F1F1F]"
                        />
                      </div>
                      <div className="flex justify-end">
                        <button
                          type="button"
                          disabled={
                            busy ||
                            !context.prerequisites.can_delete_only ||
                            !deleteOnlyConfirm ||
                            deleteConfirmCode.trim().toUpperCase() !== target.code
                          }
                          onClick={() => void handleStartArchive(true)}
                          className="inline-flex items-center gap-1.5 bg-red-700 px-4 py-1.5 font-semibold text-white hover:bg-red-800 disabled:opacity-50"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          Execute Delete Only
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="space-y-3 border border-[#C8CDD2] bg-[#FAFBFD] p-4">
                      <div className="font-semibold uppercase tracking-wide text-[#5F6368]">
                        Archive Options &amp; Cutoff Controls
                      </div>
                      <div className="grid gap-4 sm:grid-cols-2">
                        <div className="space-y-2 border border-[#E3E8EF] bg-white p-3">
                          <label className="flex items-center gap-2 font-semibold">
                            <input
                              type="checkbox"
                              disabled={!context.modules.ledger_archive.implemented}
                              checked={ledgerArchive}
                              onChange={(e) => setLedgerArchive(e.target.checked)}
                            />
                            <span>Ledger Archive</span>
                          </label>
                          <input
                            type="number"
                            min={1}
                            max={999}
                            disabled={!ledgerArchive || !context.modules.ledger_archive.implemented}
                            value={archivePeriod}
                            onChange={(e) => setArchivePeriod(e.target.value)}
                            placeholder="Archive Period (< open period)"
                            className="w-full border border-[#C8CDD2] px-2.5 py-1.5 text-xs disabled:bg-[#F6F8FC]"
                          />
                        </div>
                        <div className="space-y-2 border border-[#E3E8EF] bg-white p-3">
                          <label className="flex items-center gap-2 font-semibold">
                            <input
                              type="checkbox"
                              disabled={!context.modules.order_fulfilment_archive.implemented}
                              checked={ofArchive}
                              onChange={(e) => setOfArchive(e.target.checked)}
                            />
                            <span>Order Fulfilment Archive</span>
                          </label>
                          <input
                            type="date"
                            disabled={!ofArchive || !context.modules.order_fulfilment_archive.implemented}
                            value={archiveCutoffDate}
                            onChange={(e) => setArchiveCutoffDate(e.target.value)}
                            className="w-full border border-[#C8CDD2] px-2.5 py-1.5 text-xs disabled:bg-[#F6F8FC]"
                          />
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-4">
                        <label className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            checked={generateFailures}
                            onChange={(e) => setGenerateFailures(e.target.checked)}
                          />
                          <span>Generate Archive Failure Reasons for excluded transactions</span>
                        </label>
                        {context.permissions.can_switch_off_auditing && (
                          <label className="flex items-center gap-2 text-amber-900">
                            <input
                              type="checkbox"
                              checked={switchOffAuditing}
                              onChange={(e) => setSwitchOffAuditing(e.target.checked)}
                            />
                            <span>
                              Switch Off Detailed Row Auditing (elevated; BUA Admin Audit remains active &amp; auto-restored)
                            </span>
                          </label>
                        )}
                      </div>

                      <div className="flex items-center gap-2">
                        <input
                          value={comment}
                          onChange={(e) => setComment(e.target.value)}
                          placeholder="Audit comment for Archive run..."
                          className="flex-1 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs outline-none focus:border-[#287EAD]"
                        />
                        <button
                          type="button"
                          disabled={busy || !context.prerequisites.can_archive}
                          onClick={() => void handleStartArchive(false)}
                          className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                        >
                          <Play className="h-3.5 w-3.5" />
                          Run Archive Job
                        </button>
                      </div>
                    </div>
                  )}

                  {/* Job Progress Monitor */}
                  {activeJob && (
                    <div className="space-y-2 border border-[#287EAD]/40 bg-[#F6F8FC] p-4">
                      <div className="flex items-center justify-between">
                        <div>
                          <span className="font-mono font-semibold text-[#287EAD]">{activeJob.archive_code}</span> •{" "}
                          <strong>{activeJob.operation_job.status_display}</strong> — {activeJob.operation_job.stage}
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-semibold">{activeJob.operation_job.progress_percent}%</span>
                          {!["COMPLETED", "COMPLETED_WITH_EXCLUSIONS", "FAILED", "CANCELLED"].includes(
                            activeJob.operation_job.status,
                          ) && (
                            <button
                              type="button"
                              onClick={() => void handleCancelJob()}
                              className="border border-[#C8CDD2] bg-white px-2.5 py-1 text-[11px] font-semibold"
                            >
                              Cancel
                            </button>
                          )}
                        </div>
                      </div>
                      <div className="h-2 w-full bg-[#E3E8EF]">
                        <div
                          className="h-2 bg-[#287EAD] transition-all"
                          style={{ width: `${activeJob.operation_job.progress_percent}%` }}
                        />
                      </div>
                      {activeJob.operation_job.error_details && (
                        <div className="text-[11px] text-red-700">{activeJob.operation_job.error_details}</div>
                      )}
                    </div>
                  )}
                </div>
              )}

              {/* TAB 2: ARCHIVE FAILURE REASONS */}
              {tab === "failures" && (
                <div className="space-y-3">
                  <div className="grid gap-2 border border-[#E3E8EF] bg-[#FAFBFD] p-3 sm:grid-cols-4">
                    <CustomListbox
                      ariaLabel="Transaction Type"
                      value={txTypeFilter}
                      onChange={setTxTypeFilter}
                      options={[
                        { value: "ALL", label: "All Transaction Types" },
                        ...txTypes.map((t) => ({ value: t, label: t })),
                      ]}
                    />
                    <CustomListbox
                      ariaLabel="Failure Scope"
                      value={activeOnlyFilter}
                      onChange={setActiveOnlyFilter}
                      options={[
                        { value: "true", label: "Latest Archive Run Only" },
                        { value: "false", label: "Include Historical Failures" },
                      ]}
                    />
                    <input
                      value={failureArchiveFilter}
                      onChange={(e) => setFailureArchiveFilter(e.target.value.toUpperCase())}
                      placeholder="Filter by Archive ID..."
                      className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs"
                    />
                    <button
                      type="button"
                      onClick={() => void loadFailures()}
                      className="inline-flex items-center justify-center gap-1.5 bg-[#287EAD] px-3 py-1.5 font-semibold text-white hover:bg-[#1f6a92]"
                    >
                      <RefreshCw className="h-3.5 w-3.5" />
                      Refresh
                    </button>
                  </div>

                  <div className="overflow-x-auto border border-[#C8CDD2]">
                    <table className="w-full text-left text-[11px]">
                      <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] uppercase text-[#5F6368]">
                        <tr>
                          <th className="px-3 py-2">Archive ID</th>
                          <th className="px-3 py-2">BU</th>
                          <th className="px-3 py-2">Transaction Type</th>
                          <th className="px-3 py-2">Reference / ID</th>
                          <th className="px-3 py-2">Failure Reason</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E3E8EF]">
                        {failures.length === 0 ? (
                          <tr>
                            <td colSpan={5} className="px-3 py-4 text-center text-[#5F6368]">
                              No archive failure reasons recorded for these filters.
                            </td>
                          </tr>
                        ) : (
                          failures.map((f) => (
                            <tr key={f.id}>
                              <td className="px-3 py-2 font-mono font-semibold">{f.archive_code}</td>
                              <td className="px-3 py-2 font-mono">{f.business_unit_code}</td>
                              <td className="px-3 py-2">{f.transaction_type}</td>
                              <td className="px-3 py-2 font-mono">
                                {f.transaction_reference || f.transaction_id}
                              </td>
                              <td className="px-3 py-2 text-red-700">{f.failure_reason}</td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* TAB 3: ARCHIVE HISTORY */}
              {tab === "history" && (
                <div className="space-y-3">
                  <div className="grid gap-2 border border-[#E3E8EF] bg-[#FAFBFD] p-3 sm:grid-cols-4">
                    <input
                      value={historySearch}
                      onChange={(e) => setHistorySearch(e.target.value.toUpperCase())}
                      placeholder="Search Archive ID..."
                      className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs"
                    />
                    <input
                      type="date"
                      value={historyFrom}
                      onChange={(e) => setHistoryFrom(e.target.value)}
                      className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs"
                    />
                    <input
                      type="date"
                      value={historyTo}
                      onChange={(e) => setHistoryTo(e.target.value)}
                      className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs"
                    />
                    <button
                      type="button"
                      onClick={() => void loadHistory()}
                      className="inline-flex items-center justify-center gap-1.5 bg-[#287EAD] px-3 py-1.5 font-semibold text-white hover:bg-[#1f6a92]"
                    >
                      Filter History
                    </button>
                  </div>

                  <div className="overflow-x-auto border border-[#C8CDD2]">
                    <table className="w-full text-left text-[11px]">
                      <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] uppercase text-[#5F6368]">
                        <tr>
                          <th className="px-2 py-2">Archive ID</th>
                          <th className="px-2 py-2">Live BU</th>
                          <th className="px-2 py-2">Arch BU</th>
                          <th className="px-2 py-2">Mode / Cutoffs</th>
                          <th className="px-2 py-2 text-right">Ledger</th>
                          <th className="px-2 py-2 text-right">SO</th>
                          <th className="px-2 py-2 text-right">PO</th>
                          <th className="px-2 py-2 text-right">Mov</th>
                          <th className="px-2 py-2 text-right">BL Imp</th>
                          <th className="px-2 py-2 text-right">Pick</th>
                          <th className="px-2 py-2 text-right">PInv</th>
                          <th className="px-2 py-2 text-right">PReq</th>
                          <th className="px-2 py-2 text-right">Rec</th>
                          <th className="px-2 py-2 text-right">RecNt</th>
                          <th className="px-2 py-2 text-right">SInv</th>
                          <th className="px-2 py-2">Result</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E3E8EF]">
                        {history.length === 0 ? (
                          <tr>
                            <td colSpan={16} className="px-3 py-4 text-center text-[#5F6368]">
                              No Archive History records found.
                            </td>
                          </tr>
                        ) : (
                          history.map((h) => (
                            <tr
                              key={h.id}
                              onClick={() => setSelectedHistoryJob(h)}
                              className={`cursor-pointer ${
                                selectedHistoryJob?.id === h.id ? "bg-[#287EAD]/10" : "hover:bg-[#FAFBFD]"
                              }`}
                            >
                              <td className="px-2 py-2 font-mono font-semibold text-[#287EAD]">{h.archive_code}</td>
                              <td className="px-2 py-2 font-mono">{h.live_bu_code}</td>
                              <td className="px-2 py-2 font-mono">{h.archive_bu_code}</td>
                              <td className="px-2 py-2">
                                {h.is_delete_only
                                  ? "Delete Only"
                                  : [
                                      h.ledger_archive_requested ? `Ledger P${h.archive_period}` : null,
                                      h.order_fulfilment_archive_requested ? `OF ${h.archive_cutoff_date}` : null,
                                    ]
                                      .filter(Boolean)
                                      .join(" • ") || "—"}
                              </td>
                              <td className="px-2 py-2 text-right">{formatCategoryTotal(h.ledger_total)}</td>
                              <td className="px-2 py-2 text-right">{formatCategoryTotal(h.sales_order_total)}</td>
                              <td className="px-2 py-2 text-right">{formatCategoryTotal(h.purchase_order_total)}</td>
                              <td className="px-2 py-2 text-right">{formatCategoryTotal(h.movement_order_total)}</td>
                              <td className="px-2 py-2 text-right">{formatCategoryTotal(h.business_line_import_total)}</td>
                              <td className="px-2 py-2 text-right">{formatCategoryTotal(h.picking_list_total)}</td>
                              <td className="px-2 py-2 text-right">{formatCategoryTotal(h.purchase_invoice_total)}</td>
                              <td className="px-2 py-2 text-right">{formatCategoryTotal(h.purchase_requisition_total)}</td>
                              <td className="px-2 py-2 text-right">{formatCategoryTotal(h.receipt_total)}</td>
                              <td className="px-2 py-2 text-right">{formatCategoryTotal(h.receipt_note_total)}</td>
                              <td className="px-2 py-2 text-right">{formatCategoryTotal(h.sales_invoice_total)}</td>
                              <td className="px-2 py-2">{h.operation_job.status_display}</td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>

                  {selectedHistoryJob && (
                    <div className="border border-[#C8CDD2] bg-[#FAFBFD] p-3 text-[11px]">
                      <div className="font-semibold text-[#1F1F1F]">
                        Archive Detail: {selectedHistoryJob.archive_code}
                      </div>
                      <div className="mt-1 grid gap-2 sm:grid-cols-3">
                        <div>Initiated By: <strong>{selectedHistoryJob.requested_by_email}</strong></div>
                        <div>Exclusions/Failures: <strong>{selectedHistoryJob.failure_count}</strong></div>
                        <div>Audit Restored: <strong>{selectedHistoryJob.audit_restored_verified ? "Verified" : "Pending"}</strong></div>
                      </div>
                      {selectedHistoryJob.comment && (
                        <div className="mt-1 text-[#5F6368]">Comment: {selectedHistoryJob.comment}</div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};

export default ArchiveWorkflowModal;
