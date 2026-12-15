import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Eye,
  GitCompare,
  Play,
  RefreshCw,
  ShieldCheck,
  X,
} from "lucide-react";
import {
  buaAPI,
  type BUASyncConflictItem,
  type BUASyncJob,
  type BUASyncObjectResult,
  type BUASyncResolution,
  type BUASyncStatus,
} from "../../services/api";
import CustomListbox from "../ui/CustomListbox";

interface Props {
  open: boolean;
  target: {
    entityType: "GROUP" | "BUSINESS_UNIT";
    id: string;
    code: string;
    name: string;
    groupType?: string;
  } | null;
  onClose: () => void;
  onSuccess: (message: string) => void;
  onError: (message: string) => void;
}

const RESOLUTION_LABELS: Record<BUASyncResolution, string> = {
  UNRESOLVED: "Unresolved",
  USE_TARGET: "Use Target (Overwrite Target with Source)",
  USE_SOURCE: "Use Source (Retain Target Record)",
  CREATE_NEW: "Create New",
  CREATE_IN_TARGET: "Create in Target",
  MAP_TO_EXISTING: "Map to Existing",
  IGNORE: "Ignore",
};

const RESOLUTION_HELP: Record<BUASyncResolution, string> = {
  UNRESOLVED: "Requires an administrator decision before synchronization can complete.",
  USE_TARGET:
    "Overwrites the existing Target Domain record using the Source / Packed record fields.",
  USE_SOURCE:
    "Retains the existing Target Domain record untouched and aligns the Business Unit reference to it.",
  CREATE_NEW:
    "Creates a new Target Domain record using the Target template and remaps BU/child references to the new code.",
  CREATE_IN_TARGET:
    "Creates the missing record in the Target Domain (allowed only when the record does not yet exist in Target).",
  MAP_TO_EXISTING:
    "Remaps the source BU and child references to an existing Target Domain record.",
  IGNORE:
    "Excludes an optional, unreferenced record from synchronization (blocked for mandatory records).",
};

const extractErr = (err: unknown, fallback: string): string => {
  const anyErr = err as { response?: { status?: number; data?: unknown } };
  const data = anyErr?.response?.data;
  if (!data) return fallback;
  if (typeof data === "string") {
    return data.trim().startsWith("<")
      ? `${fallback} (HTTP ${anyErr.response?.status ?? 500})`
      : data.slice(0, 300);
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

const statusBadge = (st: BUASyncStatus | BUASyncObjectResult) => {
  switch (st) {
    case "COMPLETED":
    case "PASSED":
    case "RESOLVED":
      return "border-emerald-200 bg-emerald-50 text-emerald-700";
    case "FAILED_VALIDATION":
    case "FAILED_SYNCHRONIZATION":
    case "FAILED":
      return "border-red-200 bg-red-50 text-red-700";
    case "READY_FOR_SYNCHRONIZATION":
      return "border-[#287EAD]/30 bg-[#287EAD]/10 text-[#287EAD]";
    default:
      return "border-amber-200 bg-amber-50 text-amber-800";
  }
};

export const SyncWorkflowModal: React.FC<Props> = ({
  open,
  target,
  onClose,
  onSuccess,
  onError,
}) => {
  const [recentJobs, setRecentJobs] = useState<BUASyncJob[]>([]);
  const [activeJob, setActiveJob] = useState<BUASyncJob | null>(null);
  const [conflicts, setConflicts] = useState<BUASyncConflictItem[]>([]);
  const [selectedConflictId, setSelectedConflictId] = useState<string>("");
  const [tab, setTab] = useState<"summary" | "conflicts" | "execute">("summary");

  const [targetMode, setTargetMode] = useState<"DOMAIN" | "PACKED_SNAPSHOT">("DOMAIN");
  const [comment, setComment] = useState("");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);

  // Filters & bulk resolution
  const [filterObject, setFilterObject] = useState("ALL");
  const [filterMandatory, setFilterMandatory] = useState("ALL");
  const [filterResolution, setFilterResolution] = useState("ALL");
  const [filterValidation, setFilterValidation] = useState("ALL");
  const [filterSearch, setFilterSearch] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [bulkResolution, setBulkResolution] = useState<BUASyncResolution>("USE_SOURCE");
  const [bulkPreview, setBulkPreview] = useState<{
    eligible_count: number;
    rejected_count: number;
    items: Array<{ record_code: string; eligible: boolean; validation_message: string }>;
  } | null>(null);

  // Single item draft edits
  const [itemResolution, setItemResolution] = useState<BUASyncResolution>("UNRESOLVED");
  const [mappedTargetCode, setMappedTargetCode] = useState("");
  const [newTargetCode, setNewTargetCode] = useState("");

  // Final execution preview
  const [finalPreview, setFinalPreview] = useState<{
    can_execute?: boolean;
    unresolved_count?: number;
    failed_count?: number;
    planned_actions?: Array<{
      id: string;
      object_type: string;
      business_unit_code: string;
      record_code: string;
      resolution: string;
      mapped_target_code: string;
      new_target_code: string;
    }>;
  } | null>(null);

  const loadConflicts = async (jobId: string) => {
    try {
      const { data } = await buaAPI.listSyncConflicts(jobId, {
        object_type: filterObject !== "ALL" ? filterObject : undefined,
        is_mandatory: filterMandatory !== "ALL" ? filterMandatory : undefined,
        resolution: filterResolution !== "ALL" ? filterResolution : undefined,
        validation_result: filterValidation !== "ALL" ? filterValidation : undefined,
        search: filterSearch.trim() || undefined,
      });
      setConflicts(data.items);
      if (data.items.length > 0) {
        const keep = data.items.find((i) => i.id === selectedConflictId) || data.items[0];
        setSelectedConflictId(keep.id);
        setItemResolution(keep.resolution);
        setMappedTargetCode(keep.mapped_target_code || "");
        setNewTargetCode(keep.new_target_code || "");
      } else {
        setSelectedConflictId("");
      }
    } catch (err) {
      onError(extractErr(err, "Failed to load synchronization conflicts."));
    }
  };

  useEffect(() => {
    if (!open || !target) return;
    setActiveJob(null);
    setConflicts([]);
    setFinalPreview(null);
    setBulkPreview(null);
    setSelectedIds([]);
    setTab("summary");
    setTargetMode(target.groupType === "PACKED_STORE" ? "PACKED_SNAPSHOT" : "DOMAIN");
    setLoading(true);
    buaAPI
      .listSyncJobs({ entity_type: target.entityType, entity_id: target.id })
      .then(({ data }) => {
        setRecentJobs(data.jobs);
        const resumable = data.jobs.find((j) => j.sync_status !== "COMPLETED");
        if (resumable) {
          setActiveJob(resumable);
          void loadConflicts(resumable.id);
        }
      })
      .catch((err) => onError(extractErr(err, "Failed to load existing sync jobs.")))
      .finally(() => setLoading(false));
  }, [open, target?.id]);

  useEffect(() => {
    if (activeJob) {
      void loadConflicts(activeJob.id);
    }
  }, [filterObject, filterMandatory, filterResolution, filterValidation]);

  if (!open || !target) return null;

  const selectedItem = conflicts.find((c) => c.id === selectedConflictId) || null;

  const handleSelectConflict = (c: BUASyncConflictItem) => {
    setSelectedConflictId(c.id);
    setItemResolution(c.resolution);
    setMappedTargetCode(c.mapped_target_code || "");
    setNewTargetCode(c.new_target_code || "");
  };

  const handleAnalyze = async () => {
    setBusy(true);
    setFinalPreview(null);
    try {
      const { data } = await buaAPI.analyzeSync({
        entity_type: target.entityType,
        entity_id: target.id,
        target_mode: targetMode,
        comment: comment.trim() || undefined,
      });
      setActiveJob(data);
      setRecentJobs((prev) => [data, ...prev.filter((p) => p.id !== data.id)]);
      await loadConflicts(data.id);
      setTab("summary");
      onSuccess(`Synchronization analysis ready for ${target.code}.`);
    } catch (err) {
      onError(extractErr(err, "Synchronization analysis failed."));
    } finally {
      setBusy(false);
    }
  };

  const handleValidate = async () => {
    if (!activeJob) return;
    setBusy(true);
    try {
      const { data } = await buaAPI.validateSyncJob(activeJob.id, comment.trim());
      setActiveJob(data);
      await loadConflicts(data.id);
      if (data.sync_status === "FAILED_VALIDATION") {
        onError("Validation failed for one or more objects. Inspect unresolved or invalid items.");
      } else {
        onSuccess("Synchronization object validation completed.");
      }
    } catch (err) {
      onError(extractErr(err, "Validation failed."));
    } finally {
      setBusy(false);
    }
  };

  const handleSaveSingleResolution = async () => {
    if (!activeJob || !selectedItem) return;
    setBusy(true);
    try {
      const { data } = await buaAPI.resolveSyncConflict(activeJob.id, selectedItem.id, {
        resolution: itemResolution,
        mapped_target_code: mappedTargetCode.trim().toUpperCase(),
        new_target_code: newTargetCode.trim().toUpperCase(),
        comment: comment.trim(),
      });
      setActiveJob(data.job);
      await loadConflicts(data.job.id);
      onSuccess(`Saved resolution '${itemResolution}' on ${selectedItem.record_code}.`);
    } catch (err) {
      onError(extractErr(err, "Failed to save conflict resolution."));
    } finally {
      setBusy(false);
    }
  };

  const handleBulkResolve = async (dryRun: boolean) => {
    if (!activeJob) return;
    setBusy(true);
    try {
      const { data } = await buaAPI.bulkResolveSyncConflicts(activeJob.id, {
        item_ids: selectedIds.length ? selectedIds : undefined,
        filters: selectedIds.length
          ? undefined
          : {
              object_type: filterObject,
              is_mandatory: filterMandatory,
              resolution: filterResolution,
              validation_result: filterValidation,
            },
        resolution: bulkResolution,
        dry_run: dryRun,
        comment: comment.trim(),
      });
      if (dryRun) {
        setBulkPreview({
          eligible_count: data.eligible_count,
          rejected_count: data.rejected_count,
          items: data.items,
        });
      } else {
        setBulkPreview(null);
        setSelectedIds([]);
        setActiveJob(data.job);
        await loadConflicts(data.job.id);
        onSuccess(`Bulk-resolved ${data.eligible_count} conflict item(s).`);
      }
    } catch (err) {
      onError(extractErr(err, "Bulk resolution failed."));
    } finally {
      setBusy(false);
    }
  };

  const handlePreviewFinal = async () => {
    if (!activeJob) return;
    setBusy(true);
    try {
      const { data } = await buaAPI.executeSyncJob(activeJob.id, {
        preview_only: true,
        comment: comment.trim(),
      });
      setActiveJob(data.job);
      setFinalPreview({
        can_execute: data.can_execute,
        unresolved_count: data.unresolved_count,
        failed_count: data.failed_count,
        planned_actions: data.planned_actions || [],
      });
      setTab("execute");
    } catch (err) {
      onError(extractErr(err, "Failed to run final validation preview."));
    } finally {
      setBusy(false);
    }
  };

  const handleExecuteSync = async () => {
    if (!activeJob) return;
    setBusy(true);
    try {
      const { data } = await buaAPI.executeSyncJob(activeJob.id, {
        preview_only: false,
        comment: comment.trim(),
      });
      setActiveJob(data.job);
      await loadConflicts(data.job.id);
      setTab("execute");
      onSuccess(`Synchronization completed for ${target.code}.`);
    } catch (err) {
      onError(extractErr(err, "Synchronization execution failed."));
    } finally {
      setBusy(false);
    }
  };

  const allSelected = conflicts.length > 0 && selectedIds.length === conflicts.length;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="flex max-h-[92vh] w-full max-w-6xl flex-col border border-[#C8CDD2] bg-white shadow-xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[#287EAD]">
              Business Unit Synchronization • {target.entityType === "GROUP" ? "Group Batch" : "Business Unit"}
            </div>
            <div className="flex items-center gap-2">
              <h3 className="text-base font-semibold text-[#1F1F1F]">
                {target.code} — {target.name}
              </h3>
              {activeJob && (
                <span
                  className={`border px-2 py-0.5 text-[10px] font-semibold uppercase ${statusBadge(
                    activeJob.sync_status,
                  )}`}
                >
                  {activeJob.sync_status_display}
                </span>
              )}
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1 text-[#5F6368] hover:text-[#1F1F1F]"
            aria-label="Close synchronization dialog"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Analysis Launcher / Job Switcher Bar */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E3E8EF] bg-white px-5 py-3 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <CustomListbox
              ariaLabel="Target comparison mode"
              className="w-52"
              value={targetMode}
              onChange={(val) => setTargetMode(val as "DOMAIN" | "PACKED_SNAPSHOT")}
              options={[
                { value: "DOMAIN", label: "Target: Organization Domain" },
                { value: "PACKED_SNAPSHOT", label: "Target: Packed Store Snapshot" },
              ]}
            />
            <input
              maxLength={255}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              placeholder="Audit comment (optional)..."
              className="w-56 border border-[#C8CDD2] px-2.5 py-1.5 text-xs outline-none focus:border-[#287EAD]"
            />
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleAnalyze()}
              className="inline-flex items-center gap-1.5 bg-[#287EAD] px-3 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              {activeJob ? "New Analysis" : "Analyze Synchronization"}
            </button>
          </div>

          {recentJobs.length > 0 && (
            <div className="flex items-center gap-2">
              <span className="text-[11px] font-semibold text-[#5F6368]">Saved Job:</span>
              <CustomListbox
                ariaLabel="Resume saved synchronization job"
                className="w-64"
                value={activeJob?.id || ""}
                placeholder="Select sync job..."
                onChange={(jobId) => {
                  const found = recentJobs.find((j) => j.id === jobId) || null;
                  setActiveJob(found);
                  setFinalPreview(null);
                  if (found) void loadConflicts(found.id);
                }}
                options={recentJobs.map((j) => ({
                  value: j.id,
                  label: `${j.sync_status_display} • ${j.unresolved_count} unresolved`,
                }))}
              />
            </div>
          )}
        </div>

        {/* Navigation Tabs */}
        {activeJob && (
          <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#FAFBFD] px-5">
            <div className="flex">
              {[
                { id: "summary" as const, label: "1. Synchronization Summary" },
                {
                  id: "conflicts" as const,
                  label: `2. Conflict Resolution (${activeJob.unresolved_count} unresolved / ${activeJob.total_conflicts})`,
                },
                { id: "execute" as const, label: "3. Final Validation & Execute" },
              ].map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setTab(t.id)}
                  className={`border-b-2 px-4 py-2.5 text-xs font-semibold transition-colors ${
                    tab === t.id
                      ? "border-[#287EAD] text-[#287EAD]"
                      : "border-transparent text-[#5F6368] hover:text-[#1F1F1F]"
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>

            <div className="flex items-center gap-2 py-1.5 text-xs">
              <button
                type="button"
                disabled={busy || activeJob.sync_status === "COMPLETED"}
                onClick={() => void handleValidate()}
                className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1 font-semibold text-[#1F1F1F] hover:bg-[#F6F8FC] disabled:opacity-50"
              >
                <ShieldCheck className="h-3.5 w-3.5 text-[#287EAD]" />
                Validate
              </button>
              <button
                type="button"
                disabled={busy || activeJob.sync_status === "COMPLETED"}
                onClick={() => void handlePreviewFinal()}
                className="inline-flex items-center gap-1.5 bg-[#287EAD] px-3 py-1 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
              >
                <Eye className="h-3.5 w-3.5" />
                Final Validation Preview
              </button>
            </div>
          </div>
        )}

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 text-xs">
          {loading ? (
            <p className="text-[#5F6368]">Loading synchronization history...</p>
          ) : !activeJob ? (
            <div className="border border-[#E3E8EF] bg-[#FAFBFD] p-6 text-center text-[#5F6368]">
              <GitCompare className="mx-auto mb-2 h-8 w-8 text-[#287EAD]" />
              <p className="font-semibold text-[#1F1F1F]">
                No synchronization analysis loaded for {target.code}.
              </p>
              <p className="mt-1">
                Click <strong>Analyze Synchronization</strong> above to compare master/reference records against{" "}
                {targetMode === "PACKED_SNAPSHOT" ? "the Packed Store snapshot" : "the organization Domain"}.
              </p>
            </div>
          ) : (
            <>
              {/* TAB 1: SUMMARY */}
              {tab === "summary" && (
                <div className="space-y-4">
                  <div className="overflow-x-auto border border-[#C8CDD2]">
                    <table className="w-full text-left text-[11px]">
                      <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] uppercase text-[#5F6368]">
                        <tr>
                          <th className="px-3 py-2">Object</th>
                          <th className="px-2 py-2 text-right">Total</th>
                          <th className="px-2 py-2 text-right">Reserved</th>
                          <th className="px-2 py-2 text-right">Ignored</th>
                          <th className="px-2 py-2 text-right">Created Src</th>
                          <th className="px-2 py-2 text-right">Map Exist</th>
                          <th className="px-2 py-2 text-right">Map New</th>
                          <th className="px-2 py-2 text-right">Target Used</th>
                          <th className="px-2 py-2 text-right">Overwritten</th>
                          <th className="px-2 py-2 text-right">Refreshed</th>
                          <th className="px-2 py-2 text-right">Unresolved</th>
                          <th className="px-3 py-2">Result</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E3E8EF]">
                        {activeJob.object_summaries.map((s) => (
                          <tr key={s.id} className="hover:bg-[#FAFBFD]">
                            <td className="px-3 py-2 font-semibold text-[#1F1F1F]">{s.object_label}</td>
                            <td className="px-2 py-2 text-right font-mono">{s.total}</td>
                            <td className="px-2 py-2 text-right font-mono">{s.reserved}</td>
                            <td className="px-2 py-2 text-right font-mono">{s.ignored}</td>
                            <td className="px-2 py-2 text-right font-mono">{s.created_using_source}</td>
                            <td className="px-2 py-2 text-right font-mono">{s.map_to_existing}</td>
                            <td className="px-2 py-2 text-right font-mono">{s.mapped_to_new_name}</td>
                            <td className="px-2 py-2 text-right font-mono">{s.target_used}</td>
                            <td className="px-2 py-2 text-right font-mono">{s.target_overwritten}</td>
                            <td className="px-2 py-2 text-right font-mono">{s.target_refreshed}</td>
                            <td className="px-2 py-2 text-right font-mono font-semibold text-amber-800">
                              {s.unresolved}
                            </td>
                            <td className="px-3 py-2">
                              <span
                                className={`inline-block border px-1.5 py-0.5 text-[10px] font-semibold uppercase ${statusBadge(
                                  s.validation_result,
                                )}`}
                              >
                                {s.validation_result_display}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {activeJob.unit_results.length > 0 && (
                    <div className="border border-[#C8CDD2] p-3">
                      <div className="mb-2 font-semibold uppercase tracking-wide text-[#5F6368]">
                        Included Business Units ({activeJob.unit_results.length})
                      </div>
                      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                        {activeJob.unit_results.map((u) => (
                          <div
                            key={u.id}
                            className="flex items-center justify-between border border-[#E3E8EF] bg-[#FAFBFD] px-3 py-2"
                          >
                            <div>
                              <span className="font-mono font-semibold">{u.code}</span> — {u.name}
                            </div>
                            <span
                              className={`text-[10px] font-semibold ${
                                u.ready || u.synchronized ? "text-emerald-700" : "text-amber-800"
                              }`}
                            >
                              {u.synchronized
                                ? "Synchronized"
                                : u.ready
                                ? "Clean / Ready"
                                : `${u.unresolved_count ?? 0} unresolved`}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* TAB 2: CONFLICT RESOLUTION */}
              {tab === "conflicts" && (
                <div className="space-y-4">
                  {/* Filters */}
                  <div className="grid gap-2 border border-[#E3E8EF] bg-[#FAFBFD] p-3 md:grid-cols-5">
                    <CustomListbox
                      ariaLabel="Filter by Object"
                      value={filterObject}
                      onChange={setFilterObject}
                      options={[
                        { value: "ALL", label: "All Objects" },
                        ...activeJob.object_summaries.map((s) => ({
                          value: s.object_type,
                          label: s.object_label,
                        })),
                      ]}
                    />
                    <CustomListbox
                      ariaLabel="Filter by Mandatory"
                      value={filterMandatory}
                      onChange={setFilterMandatory}
                      options={[
                        { value: "ALL", label: "Mandatory: All" },
                        { value: "true", label: "Mandatory Only" },
                        { value: "false", label: "Optional Only" },
                      ]}
                    />
                    <CustomListbox
                      ariaLabel="Filter by Resolution"
                      value={filterResolution}
                      onChange={setFilterResolution}
                      options={[
                        { value: "ALL", label: "Resolution: All" },
                        ...Object.entries(RESOLUTION_LABELS).map(([k, v]) => ({ value: k, label: v })),
                      ]}
                    />
                    <CustomListbox
                      ariaLabel="Filter by Validation Result"
                      value={filterValidation}
                      onChange={setFilterValidation}
                      options={[
                        { value: "ALL", label: "Result: All" },
                        { value: "VERIFICATION_REQUIRED", label: "Verification Required" },
                        { value: "RESOLVED", label: "Resolved" },
                        { value: "FAILED", label: "Failed" },
                        { value: "PASSED", label: "Passed" },
                      ]}
                    />
                    <div className="flex gap-1">
                      <input
                        value={filterSearch}
                        onChange={(e) => setFilterSearch(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") void loadConflicts(activeJob.id);
                        }}
                        placeholder="Search code..."
                        className="w-full border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs outline-none focus:border-[#287EAD]"
                      />
                      <button
                        type="button"
                        onClick={() => void loadConflicts(activeJob.id)}
                        className="border border-[#C8CDD2] bg-white px-2.5 py-1 font-semibold hover:bg-[#F6F8FC]"
                      >
                        Go
                      </button>
                    </div>
                  </div>

                  {/* Bulk Resolution Bar */}
                  {conflicts.length > 0 && activeJob.sync_status !== "COMPLETED" && (
                    <div className="flex flex-wrap items-center justify-between gap-2 border border-[#C8CDD2] bg-[#F6F8FC] p-2.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-[#1F1F1F]">
                          Bulk Action ({selectedIds.length ? `${selectedIds.length} checked` : "All filtered items"}):
                        </span>
                        <CustomListbox
                          ariaLabel="Bulk resolution choice"
                          className="w-64"
                          value={bulkResolution}
                          onChange={(v) => setBulkResolution(v as BUASyncResolution)}
                          options={[
                            { value: "USE_SOURCE", label: RESOLUTION_LABELS.USE_SOURCE },
                            { value: "USE_TARGET", label: RESOLUTION_LABELS.USE_TARGET },
                            { value: "CREATE_IN_TARGET", label: RESOLUTION_LABELS.CREATE_IN_TARGET },
                            { value: "IGNORE", label: RESOLUTION_LABELS.IGNORE },
                            { value: "UNRESOLVED", label: RESOLUTION_LABELS.UNRESOLVED },
                          ]}
                        />
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleBulkResolve(true)}
                          className="border border-[#C8CDD2] bg-white px-2.5 py-1 font-semibold text-[#1F1F1F] hover:bg-white/80"
                        >
                          Preview Bulk
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleBulkResolve(false)}
                          className="bg-[#287EAD] px-3 py-1 font-semibold text-white hover:bg-[#1f6a92]"
                        >
                          Set Resolution
                        </button>
                      </div>
                      {bulkPreview && (
                        <div className="text-[11px] font-semibold">
                          Preview: <span className="text-emerald-700">{bulkPreview.eligible_count} eligible</span>
                          {bulkPreview.rejected_count > 0 && (
                            <span className="ml-2 text-red-700">{bulkPreview.rejected_count} blocked</span>
                          )}
                        </div>
                      )}
                    </div>
                  )}

                  {conflicts.length === 0 ? (
                    <div className="border border-emerald-200 bg-emerald-50 p-4 text-emerald-800">
                      No matching conflict records found. All objects align with Target expectations.
                    </div>
                  ) : (
                    <div className="grid gap-4 lg:grid-cols-[1.15fr_1fr]">
                      {/* Conflicts Table */}
                      <div className="max-h-[420px] overflow-y-auto border border-[#C8CDD2]">
                        <table className="w-full text-left text-[11px]">
                          <thead className="sticky top-0 border-b border-[#C8CDD2] bg-[#F6F8FC] uppercase text-[#5F6368]">
                            <tr>
                              <th className="px-2 py-2">
                                <input
                                  type="checkbox"
                                  checked={allSelected}
                                  onChange={(e) =>
                                    setSelectedIds(e.target.checked ? conflicts.map((c) => c.id) : [])
                                  }
                                />
                              </th>
                              <th className="px-2 py-2">BU / Object</th>
                              <th className="px-2 py-2">Code</th>
                              <th className="px-2 py-2">Resolution</th>
                              <th className="px-2 py-2">Result</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-[#E3E8EF]">
                            {conflicts.map((c) => (
                              <tr
                                key={c.id}
                                onClick={() => handleSelectConflict(c)}
                                className={`cursor-pointer ${
                                  selectedConflictId === c.id ? "bg-[#287EAD]/10" : "hover:bg-[#FAFBFD]"
                                }`}
                              >
                                <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                                  <input
                                    type="checkbox"
                                    checked={selectedIds.includes(c.id)}
                                    onChange={(e) =>
                                      setSelectedIds((prev) =>
                                        e.target.checked ? [...prev, c.id] : prev.filter((id) => id !== c.id),
                                      )
                                    }
                                  />
                                </td>
                                <td className="px-2 py-2">
                                  <div className="font-semibold text-[#1F1F1F]">{c.object_label}</div>
                                  <div className="text-[10px] text-[#5F6368]">
                                    BU {c.business_unit_code}{" "}
                                    {c.is_mandatory && <span className="font-semibold text-amber-700">• Mandatory</span>}
                                  </div>
                                </td>
                                <td className="px-2 py-2 font-mono font-semibold">{c.record_code}</td>
                                <td className="px-2 py-2">{c.resolution}</td>
                                <td className="px-2 py-2">
                                  <span
                                    className={`inline-block border px-1.5 py-0.5 text-[10px] font-semibold ${statusBadge(
                                      c.validation_result,
                                    )}`}
                                  >
                                    {c.validation_result}
                                  </span>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>

                      {/* Inspector & Resolver */}
                      {selectedItem && (
                        <div className="space-y-3 border border-[#C8CDD2] bg-[#FAFBFD] p-4">
                          <div className="flex items-start justify-between border-b border-[#E3E8EF] pb-2">
                            <div>
                              <div className="text-[11px] font-semibold uppercase text-[#287EAD]">
                                {selectedItem.object_label} • BU {selectedItem.business_unit_code}
                              </div>
                              <div className="font-mono text-sm font-semibold text-[#1F1F1F]">
                                {selectedItem.record_code}
                              </div>
                            </div>
                            <span
                              className={`border px-2 py-0.5 text-[10px] font-semibold ${statusBadge(
                                selectedItem.validation_result,
                              )}`}
                            >
                              {selectedItem.validation_result_display}
                            </span>
                          </div>

                          {selectedItem.validation_message && (
                            <div className="text-[11px] text-[#444746]">{selectedItem.validation_message}</div>
                          )}

                          {/* Field-level Diff */}
                          <div>
                            <div className="mb-1 text-[11px] font-semibold uppercase text-[#5F6368]">
                              Field Differences ({selectedItem.diff_fields.length})
                            </div>
                            <div className="overflow-x-auto border border-[#E3E8EF] bg-white">
                              <table className="w-full text-left text-[11px]">
                                <thead className="border-b border-[#E3E8EF] bg-[#F6F8FC] text-[#5F6368]">
                                  <tr>
                                    <th className="px-2 py-1">Field</th>
                                    <th className="px-2 py-1">Source (BU / Packed)</th>
                                    <th className="px-2 py-1">Target (Domain)</th>
                                  </tr>
                                </thead>
                                <tbody className="divide-y divide-[#E3E8EF]">
                                  {selectedItem.diff_fields.map((d, idx) => (
                                    <tr key={idx}>
                                      <td className="px-2 py-1 font-mono font-semibold">{d.field}</td>
                                      <td className="px-2 py-1 text-amber-800">{String(d.source ?? "—")}</td>
                                      <td className="px-2 py-1 text-[#287EAD]">{String(d.target ?? "—")}</td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          </div>

                          {/* Children Preview */}
                          {selectedItem.children_preview.length > 0 && (
                            <div>
                              <div className="mb-1 text-[11px] font-semibold uppercase text-[#5F6368]">
                                Related Child References ({selectedItem.children_preview.length})
                              </div>
                              <div className="space-y-1 border border-[#E3E8EF] bg-white p-2 text-[11px]">
                                {selectedItem.children_preview.map((ch, i) => (
                                  <div key={i} className="font-mono text-[#444746]">
                                    {Object.entries(ch)
                                      .map(([k, v]) => `${k}: ${String(v)}`)
                                      .join(" • ")}
                                  </div>
                                ))}
                              </div>
                            </div>
                          )}

                          {/* Resolution Decision */}
                          {activeJob.sync_status !== "COMPLETED" && (
                            <div className="space-y-2 border-t border-[#E3E8EF] pt-3">
                              <label className="block">
                                <span className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                                  Resolution Decision
                                </span>
                                <CustomListbox
                                  ariaLabel="Select item resolution"
                                  value={itemResolution}
                                  onChange={(v) => setItemResolution(v as BUASyncResolution)}
                                  options={Object.entries(RESOLUTION_LABELS).map(([k, label]) => ({
                                    value: k,
                                    label,
                                  }))}
                                />
                              </label>
                              <p className="border border-[#E3E8EF] bg-white p-2 text-[11px] text-[#444746]">
                                {RESOLUTION_HELP[itemResolution]}
                              </p>

                              {itemResolution === "MAP_TO_EXISTING" && (
                                <label className="block">
                                  <span className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                                    Existing Target Record Code *
                                  </span>
                                  {selectedItem.available_target_codes.length > 0 ? (
                                    <CustomListbox
                                      ariaLabel="Map to existing target code"
                                      value={mappedTargetCode}
                                      placeholder="Select existing target code..."
                                      onChange={setMappedTargetCode}
                                      options={selectedItem.available_target_codes.map((code) => ({
                                        value: code,
                                        label: code,
                                      }))}
                                    />
                                  ) : (
                                    <input
                                      value={mappedTargetCode}
                                      onChange={(e) => setMappedTargetCode(e.target.value.toUpperCase())}
                                      placeholder="Target code..."
                                      className="w-full border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs uppercase"
                                    />
                                  )}
                                </label>
                              )}

                              {itemResolution === "CREATE_NEW" && (
                                <label className="block">
                                  <span className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                                    New Target Record Code *
                                  </span>
                                  <input
                                    value={newTargetCode}
                                    onChange={(e) => setNewTargetCode(e.target.value.toUpperCase())}
                                    placeholder="e.g. USD2"
                                    className="w-full border border-[#C8CDD2] bg-white px-2.5 py-1.5 font-mono text-xs uppercase outline-none focus:border-[#287EAD]"
                                  />
                                </label>
                              )}

                              <div className="flex justify-end pt-1">
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => void handleSaveSingleResolution()}
                                  className="bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                                >
                                  Save Resolution
                                </button>
                              </div>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}

              {/* TAB 3: EXECUTE & COMPLETION REPORT */}
              {tab === "execute" && (
                <div className="space-y-4">
                  {activeJob.sync_status === "COMPLETED" ? (
                    <div className="space-y-3 border border-emerald-300 bg-emerald-50 p-4 text-emerald-900">
                      <div className="flex items-center gap-2 font-semibold">
                        <CheckCircle2 className="h-4 w-4" />
                        Synchronization Completed Successfully
                      </div>
                      <p>
                        Applied{" "}
                        <strong>{activeJob.completion_report?.actions_applied_count ?? 0}</strong> reference
                        action(s).
                      </p>
                      {activeJob.completion_report?.applied_actions &&
                        activeJob.completion_report.applied_actions.length > 0 && (
                          <div className="overflow-x-auto border border-emerald-200 bg-white text-[#1F1F1F]">
                            <table className="w-full text-left text-[11px]">
                              <thead className="border-b border-[#E3E8EF] bg-[#F6F8FC] text-[#5F6368]">
                                <tr>
                                  <th className="px-3 py-1.5">BU</th>
                                  <th className="px-3 py-1.5">Object</th>
                                  <th className="px-3 py-1.5">Record</th>
                                  <th className="px-3 py-1.5">Resolution</th>
                                  <th className="px-3 py-1.5">Outcome</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-[#E3E8EF]">
                                {activeJob.completion_report.applied_actions.map((a, idx) => (
                                  <tr key={idx}>
                                    <td className="px-3 py-1.5 font-mono">{a.business_unit_code}</td>
                                    <td className="px-3 py-1.5">{a.object_type}</td>
                                    <td className="px-3 py-1.5 font-mono font-semibold">{a.record_code}</td>
                                    <td className="px-3 py-1.5">{a.resolution}</td>
                                    <td className="px-3 py-1.5 font-mono text-emerald-700">
                                      {a.action} ({a.code})
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        )}
                    </div>
                  ) : (
                    <div className="space-y-3 border border-[#C8CDD2] p-4">
                      <div className="flex items-center justify-between">
                        <div>
                          <div className="font-semibold text-[#1F1F1F]">
                            Final Pre-Synchronization Check &amp; Preview
                          </div>
                          <p className="text-[#5F6368]">
                            Rechecks mandatory references, target uniqueness, and parent-child remapping before atomic
                            execution.
                          </p>
                        </div>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handlePreviewFinal()}
                          className="border border-[#C8CDD2] bg-white px-3 py-1.5 font-semibold text-[#1F1F1F] hover:bg-[#F6F8FC]"
                        >
                          Refresh Final Preview
                        </button>
                      </div>

                      {activeJob.unresolved_count > 0 || activeJob.any_failed ? (
                        <div className="flex items-start gap-2 border border-amber-300 bg-amber-50 p-3 text-amber-900">
                          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                          <div>
                            Cannot execute synchronization yet: <strong>{activeJob.unresolved_count}</strong>{" "}
                            unresolved item(s) and <strong>{activeJob.any_failed ? "validation errors" : "0 errors"}</strong>{" "}
                            remain. Resolve items in Tab 2 and run Validate.
                          </div>
                        </div>
                      ) : (
                        <div className="border border-emerald-200 bg-emerald-50 p-3 text-emerald-800">
                          All validation checks passed with zero unresolved conflicts. Ready to synchronize atomically.
                        </div>
                      )}

                      {finalPreview?.planned_actions && finalPreview.planned_actions.length > 0 && (
                        <div className="max-h-60 overflow-y-auto border border-[#E3E8EF]">
                          <table className="w-full text-left text-[11px]">
                            <thead className="border-b border-[#E3E8EF] bg-[#F6F8FC] text-[#5F6368]">
                              <tr>
                                <th className="px-3 py-1.5">BU</th>
                                <th className="px-3 py-1.5">Object</th>
                                <th className="px-3 py-1.5">Record</th>
                                <th className="px-3 py-1.5">Action</th>
                                <th className="px-3 py-1.5">Target Code</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-[#E3E8EF]">
                              {finalPreview.planned_actions.map((pa) => (
                                <tr key={pa.id}>
                                  <td className="px-3 py-1.5 font-mono">{pa.business_unit_code}</td>
                                  <td className="px-3 py-1.5">{pa.object_type}</td>
                                  <td className="px-3 py-1.5 font-mono font-semibold">{pa.record_code}</td>
                                  <td className="px-3 py-1.5">{pa.resolution}</td>
                                  <td className="px-3 py-1.5 font-mono">
                                    {pa.new_target_code || pa.mapped_target_code || pa.record_code}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}

                      <div className="flex justify-end pt-2">
                        <button
                          type="button"
                          disabled={busy || !activeJob.can_execute}
                          onClick={() => void handleExecuteSync()}
                          className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-2 font-semibold text-white hover:bg-[#1f6a92] disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          <Play className="h-3.5 w-3.5" />
                          Confirm &amp; Execute Synchronization
                        </button>
                      </div>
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

export default SyncWorkflowModal;
