import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Package,
  Play,
  ShieldCheck,
  X,
  XCircle,
} from "lucide-react";
import {
  buaAPI,
  type BUABusinessUnitNode,
  type BUAGroupNode,
  type BUAPackManifest,
  type BUAPackValidationResponse,
} from "../../services/api";
import CustomListbox from "../ui/CustomListbox";

interface Props {
  open: boolean;
  target: {
    entityType: "GROUP" | "BUSINESS_UNIT";
    sourceGroup: BUAGroupNode;
    initialUnit?: BUABusinessUnitNode;
  } | null;
  storeGroups: BUAGroupNode[];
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

export const PackWorkflowModal: React.FC<Props> = ({
  open,
  target,
  storeGroups,
  organizationId,
  onClose,
  onSuccess,
  onError,
}) => {
  const [tab, setTab] = useState<"pack" | "manifests">("pack");
  const [selectedBuIds, setSelectedBuIds] = useState<string[]>([]);
  const [targetGroupId, setTargetGroupId] = useState("");
  const [suppressTransactions, setSuppressTransactions] = useState(false);
  const [reportingBackupSet, setReportingBackupSet] = useState(false);
  const [comment, setComment] = useState("");

  const [validation, setValidation] = useState<BUAPackValidationResponse | null>(null);
  const [activeManifest, setActiveManifest] = useState<BUAPackManifest | null>(null);
  const [manifests, setManifests] = useState<BUAPackManifest[]>([]);
  const [busy, setBusy] = useState(false);

  const loadManifests = async () => {
    try {
      const { data } = await buaAPI.listPackManifests({ organization_id: organizationId });
      setManifests(data.results);
    } catch {
      // Ignore
    }
  };

  useEffect(() => {
    if (!open || !target) return;
    setTab("pack");
    setValidation(null);
    setActiveManifest(null);
    setSuppressTransactions(false);
    setReportingBackupSet(false);
    setComment("");
    const eligibleSrc = target.sourceGroup.business_units || [];
    if (target.initialUnit) {
      setSelectedBuIds([target.initialUnit.id]);
    } else {
      setSelectedBuIds(eligibleSrc.map((u) => u.id));
    }
    const defaultDest =
      storeGroups.find((g) => g.group_type === "PACKED_STORE")?.id || storeGroups[0]?.id || "";
    setTargetGroupId(defaultDest);
    void loadManifests();
  }, [open, target?.sourceGroup.id, target?.initialUnit?.id]);

  // Poll active pack job if background thread is running
  useEffect(() => {
    if (!open || !activeManifest) return;
    const st = activeManifest.operation_job.status;
    if (["COMPLETED", "FAILED", "CANCELLED"].includes(st)) return;
    const timer = window.setInterval(async () => {
      try {
        const { data: op } = await buaAPI.getJob(activeManifest.operation_job.id);
        setActiveManifest((prev) => (prev ? { ...prev, operation_job: op } : prev));
        if (["COMPLETED", "FAILED", "CANCELLED"].includes(op.status)) {
          void loadManifests();
        }
      } catch {
        // Ignore
      }
    }, 1200);
    return () => window.clearInterval(timer);
  }, [open, activeManifest?.id, activeManifest?.operation_job.status]);

  if (!open || !target) return null;

  const sourceUnits = target.sourceGroup.business_units || [];

  const handleValidate = async () => {
    if (!targetGroupId || selectedBuIds.length === 0) return;
    setBusy(true);
    try {
      const { data } = await buaAPI.validatePack({
        source_group_id: target.sourceGroup.id,
        source_bu_ids: selectedBuIds,
        target_group_id: targetGroupId,
        suppress_transactions: suppressTransactions,
        reporting_backup_set: reportingBackupSet,
      });
      setValidation(data);
    } catch (err) {
      onError(extractErr(err, "Pack validation failed."));
    } finally {
      setBusy(false);
    }
  };

  const handleExecutePack = async () => {
    if (!targetGroupId || selectedBuIds.length === 0) return;
    setBusy(true);
    try {
      const { data } = await buaAPI.executePack({
        source_group_id: target.sourceGroup.id,
        source_bu_ids: selectedBuIds,
        target_group_id: targetGroupId,
        suppress_transactions: suppressTransactions,
        reporting_backup_set: reportingBackupSet,
        comment: comment.trim(),
      });
      setActiveManifest(data);
      onSuccess(`Pack job ${data.pack_code} queued into ${data.target_group_code}.`);
      void loadManifests();
    } catch (err) {
      onError(extractErr(err, "Failed to start Pack operation."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="flex max-h-[92vh] w-full max-w-5xl flex-col border border-[#C8CDD2] bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[#287EAD]">
              Pack Business Unit(s) • Source Group: {target.sourceGroup.code}
            </div>
            <h3 className="text-base font-semibold text-[#1F1F1F]">
              {target.initialUnit
                ? `Pack ${target.initialUnit.code} — ${target.initialUnit.name}`
                : `Pack Units from ${target.sourceGroup.name}`}
            </h3>
          </div>
          <button type="button" onClick={onClose} className="p-1 text-[#5F6368] hover:text-[#1F1F1F]">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex border-b border-[#C8CDD2] bg-[#FAFBFD] px-5">
          {[
            { id: "pack" as const, label: "1. Pack Configuration & Execute" },
            { id: "manifests" as const, label: `2. Pack Manifests (${manifests.length})` },
          ].map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => {
                setTab(t.id);
                if (t.id === "manifests") void loadManifests();
              }}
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

        <div className="flex-1 overflow-y-auto p-5 text-xs">
          {tab === "pack" ? (
            <div className="space-y-4">
              {storeGroups.length === 0 ? (
                <div className="border border-amber-300 bg-amber-50 p-4 text-amber-900">
                  No <strong>Store</strong> or <strong>Packed Store</strong> groups exist in this Domain yet. Create a
                  Store or Packed Store group first before packing.
                </div>
              ) : (
                <>
                  <div className="grid gap-4 lg:grid-cols-2">
                    {/* Source Unit Selection (Single Group only) */}
                    <div className="space-y-2 border border-[#C8CDD2] bg-[#FAFBFD] p-4">
                      <div className="font-semibold uppercase tracking-wide text-[#5F6368]">
                        Source Live Units ({selectedBuIds.length} / {sourceUnits.length} selected)
                      </div>
                      <div className="max-h-44 space-y-1 overflow-y-auto border border-[#E3E8EF] bg-white p-2">
                        {sourceUnits.map((u) => (
                          <label key={u.id} className="flex items-center justify-between gap-2 py-1">
                            <span className="flex items-center gap-2">
                              <input
                                type="checkbox"
                                checked={selectedBuIds.includes(u.id)}
                                onChange={(e) => {
                                  setValidation(null);
                                  setSelectedBuIds((prev) =>
                                    e.target.checked ? [...prev, u.id] : prev.filter((id) => id !== u.id),
                                  );
                                }}
                              />
                              <span className="font-mono font-semibold">{u.code}</span> — {u.name}
                            </span>
                            {u.synchronisation_required && (
                              <span className="text-[10px] font-semibold text-amber-700">Sync Needed</span>
                            )}
                          </label>
                        ))}
                      </div>
                    </div>

                    {/* Destination & Pack Options */}
                    <div className="space-y-3 border border-[#C8CDD2] bg-[#FAFBFD] p-4">
                      <label className="block">
                        <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                          Destination Store / Packed Store Group *
                        </span>
                        <CustomListbox
                          ariaLabel="Destination Store or Packed Store Group"
                          value={targetGroupId}
                          onChange={(val) => {
                            setTargetGroupId(val);
                            setValidation(null);
                          }}
                          options={storeGroups.map((g) => ({
                            value: g.id,
                            label: `${g.code} — ${g.name} (${g.group_type_display} • ${g.business_unit_count}/100)`,
                          }))}
                        />
                      </label>

                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={suppressTransactions}
                          onChange={(e) => {
                            setSuppressTransactions(e.target.checked);
                            setValidation(null);
                          }}
                        />
                        <span>
                          <strong>Suppress Transactions</strong> (configuration &amp; static data only)
                        </span>
                      </label>

                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={reportingBackupSet}
                          onChange={(e) => {
                            setReportingBackupSet(e.target.checked);
                            setValidation(null);
                          }}
                        />
                        <span>
                          <strong>Reporting Backup Set</strong> (capture reporting metadata snapshot in manifest)
                        </span>
                      </label>

                      <input
                        value={comment}
                        onChange={(e) => setComment(e.target.value)}
                        placeholder="Pack audit comment / transfer purpose..."
                        className="w-full border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs outline-none focus:border-[#287EAD]"
                      />
                    </div>
                  </div>

                  {/* Validation Actions & Results */}
                  <div className="flex items-center justify-between border border-[#E3E8EF] bg-white p-3">
                    <span className="text-[#5F6368]">
                      Logical PostgreSQL snapshot &amp; non-overwriting Store packing. Source Live units stay intact;
                      packed copies start <strong>Offline</strong> and require Synchronization before Live promotion.
                    </span>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={busy || !targetGroupId || selectedBuIds.length === 0}
                        onClick={() => void handleValidate()}
                        className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 font-semibold text-[#1F1F1F] hover:bg-[#F6F8FC] disabled:opacity-50"
                      >
                        <ShieldCheck className="h-3.5 w-3.5 text-[#287EAD]" />
                        Validate Pack
                      </button>
                      <button
                        type="button"
                        disabled={busy || !targetGroupId || selectedBuIds.length === 0 || (validation ? !validation.valid : false)}
                        onClick={() => void handleExecutePack()}
                        className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                      >
                        <Play className="h-3.5 w-3.5" />
                        Execute Pack
                      </button>
                    </div>
                  </div>

                  {validation && (
                    <div
                      className={`space-y-2 border p-4 ${
                        validation.valid
                          ? "border-emerald-300 bg-emerald-50 text-emerald-900"
                          : "border-red-300 bg-red-50 text-red-900"
                      }`}
                    >
                      <div className="flex items-center gap-2 font-semibold">
                        {validation.valid ? (
                          <CheckCircle2 className="h-4 w-4 text-emerald-700" />
                        ) : (
                          <XCircle className="h-4 w-4 text-red-700" />
                        )}
                        {validation.valid
                          ? `Ready to pack ${validation.source_units.length} unit(s) into ${validation.target_group.code} (${validation.target_group.group_type_display})`
                          : "Pack Validation Blocked"}
                      </div>
                      {validation.issues.map((iss, i) => (
                        <div key={i} className="text-[11px]">
                          • {iss}
                        </div>
                      ))}
                      {validation.warnings.map((w, i) => (
                        <div key={i} className="flex items-center gap-1 text-[11px] text-amber-800">
                          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                          <span>{w}</span>
                        </div>
                      ))}
                    </div>
                  )}

                  {activeManifest && (
                    <div className="space-y-2 border border-[#287EAD]/40 bg-[#F6F8FC] p-4">
                      <div className="flex items-center justify-between">
                        <div>
                          <span className="font-mono font-semibold text-[#287EAD]">{activeManifest.pack_code}</span> •{" "}
                          <strong>{activeManifest.operation_job.status_display}</strong> —{" "}
                          {activeManifest.operation_job.stage}
                        </div>
                        <span className="font-mono font-semibold">
                          {activeManifest.operation_job.progress_percent}%
                        </span>
                      </div>
                      <div className="h-2 w-full bg-[#E3E8EF]">
                        <div
                          className="h-2 bg-[#287EAD] transition-all"
                          style={{ width: `${activeManifest.operation_job.progress_percent}%` }}
                        />
                      </div>
                      {activeManifest.operation_job.error_details && (
                        <div className="text-[11px] text-red-700">{activeManifest.operation_job.error_details}</div>
                      )}
                    </div>
                  )}
                </>
              )}
            </div>
          ) : (
            <div className="overflow-x-auto border border-[#C8CDD2]">
              <table className="w-full text-left text-[11px]">
                <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] uppercase text-[#5F6368]">
                  <tr>
                    <th className="px-3 py-2">Pack ID</th>
                    <th className="px-3 py-2">Source</th>
                    <th className="px-3 py-2">Destination</th>
                    <th className="px-3 py-2">Options</th>
                    <th className="px-3 py-2 text-right">Copied / Skipped</th>
                    <th className="px-3 py-2">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E3E8EF]">
                  {manifests.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-3 py-6 text-center text-[#5F6368]">
                        <Package className="mx-auto mb-1 h-5 w-5 text-[#287EAD]" />
                        No Pack Manifests recorded yet.
                      </td>
                    </tr>
                  ) : (
                    manifests.map((m) => (
                      <tr key={m.id}>
                        <td className="px-3 py-2 font-mono font-semibold text-[#287EAD]">{m.pack_code}</td>
                        <td className="px-3 py-2">
                          <span className="font-mono">{m.source_group_code}</span> ({m.source_bu_codes.join(", ")})
                        </td>
                        <td className="px-3 py-2">
                          <span className="font-mono">{m.target_group_code}</span> ({m.target_group_type_display})
                        </td>
                        <td className="px-3 py-2">
                          {m.suppress_transactions ? "Suppress Tx" : "Include Tx Lineage"}
                          {m.reporting_backup_set ? " • Reporting Set" : ""}
                        </td>
                        <td className="px-3 py-2 text-right font-mono">
                          {m.objects_copied} / {m.objects_skipped}
                        </td>
                        <td className="px-3 py-2">{m.operation_job.status_display}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export default PackWorkflowModal;
