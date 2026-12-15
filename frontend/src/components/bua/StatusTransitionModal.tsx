import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Lock, Power, ShieldAlert, Users, X } from "lucide-react";
import { clsx } from "../ui/clsx";
import {
  buaAPI,
  type BUAConnectionStatus,
  type BUADisconnectPreflight,
  type BUAPutOnlineCheck,
} from "../../services/api";
import { extractApiError } from "../../lib/buaValidation";

export interface StatusTarget {
  entityType: "DOMAIN" | "GROUP" | "BUSINESS_UNIT";
  id: string;
  code: string;
  name: string;
  currentStatus: BUAConnectionStatus;
  activeOperators: number;
}

interface StatusTransitionModalProps {
  target: StatusTarget | null;
  onClose: () => void;
  onUpdated: (message: string) => void;
}

export function StatusTransitionModal({ target, onClose, onUpdated }: StatusTransitionModalProps) {
  const [actionMode, setActionMode] = useState<"take_offline" | "put_online">(
    target?.currentStatus === "OFFLINE" ? "put_online" : "take_offline",
  );
  const [preflight, setPreflight] = useState<BUADisconnectPreflight | null>(null);
  const [onlineCheck, setOnlineCheck] = useState<BUAPutOnlineCheck | null>(null);
  const [loadingCheck, setLoadingCheck] = useState(false);

  // Take Offline options
  const [disconnectMode, setDisconnectMode] = useState<"auto" | "drain">("drain");
  const [forceDisconnect, setForceDisconnect] = useState(false);
  const [suspendIntegrations, setSuspendIntegrations] = useState(true);

  // Put Online batch selection (for Groups)
  const [selectedOnlineIds, setSelectedOnlineIds] = useState<Record<string, boolean>>({});

  const [comment, setComment] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [batchResults, setBatchResults] = useState<
    Array<{ code: string; name: string; outcome: string; detail: string }> | null
  >(null);

  const loadInspection = useCallback(async () => {
    if (!target || target.entityType === "DOMAIN") return;
    setLoadingCheck(true);
    setError("");
    try {
      if (actionMode === "take_offline") {
        const { data } = await buaAPI.getDisconnectPreflight(target.entityType, target.id);
        setPreflight(data);
        setForceDisconnect(false);
        setDisconnectMode(data.active_operators_count > 0 ? "drain" : "auto");
      } else {
        const { data } = await buaAPI.checkPutOnline(target.entityType, target.id);
        setOnlineCheck(data);
        if (data.units) {
          const initialSel: Record<string, boolean> = {};
          for (const u of data.units) {
            initialSel[u.id] = u.eligible;
          }
          setSelectedOnlineIds(initialSel);
        }
      }
    } catch (err: any) {
      setError(extractApiError(err, "Failed to inspect entity status prerequisites."));
    } finally {
      setLoadingCheck(false);
    }
  }, [target, actionMode]);

  useEffect(() => {
    setBatchResults(null);
    void loadInspection();
  }, [loadInspection]);

  if (!target || target.entityType === "DOMAIN") return null;

  const handleTakeOffline = async () => {
    setSaving(true);
    setError("");
    try {
      const { data } = await buaAPI.takeOffline(target.entityType as "GROUP" | "BUSINESS_UNIT", target.id, {
        mode: forceDisconnect ? "auto" : disconnectMode,
        force_disconnect: forceDisconnect,
        suspend_integrations: suspendIntegrations,
        comment: comment.trim(),
      });
      if (target.entityType === "GROUP" && (data.failed_count || 0) > 0) {
        setBatchResults(
          data.unit_results.map((r) => ({
            code: r.code,
            name: r.name,
            outcome: r.outcome,
            detail: r.reason,
          })),
        );
        setError(
          `Group disconnect completed with ${data.failed_count} unit failure(s). Review individual unit results below.`,
        );
      } else {
        onUpdated(
          `${target.code} (${target.name}) transitioned to ${data.entity_status.replace("_", " ")}.`,
        );
      }
    } catch (err: any) {
      setError(extractApiError(err, "Failed to take entity Offline."));
    } finally {
      setSaving(false);
    }
  };

  const handlePutOnline = async () => {
    setSaving(true);
    setError("");
    try {
      const unitIds =
        target.entityType === "GROUP"
          ? Object.entries(selectedOnlineIds)
              .filter(([, checked]) => checked)
              .map(([id]) => id)
          : undefined;

      const { data } = await buaAPI.putOnline(target.entityType as "GROUP" | "BUSINESS_UNIT", target.id, {
        business_unit_ids: unitIds,
        comment: comment.trim(),
      });

      if (target.entityType === "GROUP" && data.unit_results.some((r) => r.outcome !== "ONLINE")) {
        setBatchResults(
          data.unit_results.map((r) => ({
            code: r.code,
            name: r.name,
            outcome: r.outcome,
            detail: r.reasons.join(" ") || "Brought Online",
          })),
        );
      } else {
        onUpdated(`${target.code} (${target.name}) brought Online cleanly.`);
      }
    } catch (err: any) {
      setError(extractApiError(err, "Failed to bring entity Online."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
      <div className="flex max-h-[90vh] w-full max-w-2xl flex-col border border-[#C8CDD2] bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3.5">
          <div>
            <span className="block text-[10px] font-bold uppercase tracking-wider text-[#287EAD]">
              CONNECTION LIFECYCLE • {target.entityType.replace("_", " ")}
            </span>
            <h3 className="text-sm font-semibold text-[#1F1F1F]">
              {target.code} — {target.name}
            </h3>
          </div>
          <button type="button" onClick={onClose} className="text-[#5F6368] hover:text-[#1F1F1F]">
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Mode Switch */}
        <div className="flex border-b border-[#C8CDD2] bg-[#FAFBFD]">
          <button
            type="button"
            onClick={() => setActionMode("take_offline")}
            className={clsx(
              "flex-1 border-b-2 px-4 py-2.5 text-xs font-semibold transition-colors",
              actionMode === "take_offline"
                ? "border-[#287EAD] bg-white text-[#287EAD]"
                : "border-transparent text-[#5F6368] hover:text-[#1F1F1F]",
            )}
          >
            Take Offline / Drain Sessions
          </button>
          <button
            type="button"
            onClick={() => setActionMode("put_online")}
            className={clsx(
              "flex-1 border-b-2 px-4 py-2.5 text-xs font-semibold transition-colors",
              actionMode === "put_online"
                ? "border-[#287EAD] bg-white text-[#287EAD]"
                : "border-transparent text-[#5F6368] hover:text-[#1F1F1F]",
            )}
          >
            Put Online
          </button>
        </div>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 border border-[#E3E8EF] bg-[#FAFBFD] px-3 py-2">
            <span>
              Current Status: <strong className="text-[#1F1F1F]">{target.currentStatus}</strong>
            </span>
            <span>
              Active Operators: <strong className="text-[#1F1F1F]">{target.activeOperators}</strong>
            </span>
          </div>

          {error && (
            <div className="flex items-start gap-2 border border-red-200 bg-red-50 px-3 py-2 text-red-900">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {batchResults ? (
            <div className="space-y-3">
              <div className="font-semibold text-[#1F1F1F]">Individual Business Unit Results</div>
              <div className="overflow-x-auto border border-[#C8CDD2]">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] uppercase text-[#5F6368]">
                    <tr>
                      <th className="px-3 py-2">Code</th>
                      <th className="px-3 py-2">Name</th>
                      <th className="px-3 py-2">Outcome</th>
                      <th className="px-3 py-2">Details</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E3E8EF]">
                    {batchResults.map((r) => (
                      <tr key={r.code}>
                        <td className="px-3 py-2 font-mono font-semibold">{r.code}</td>
                        <td className="px-3 py-2">{r.name}</td>
                        <td className="px-3 py-2 font-semibold">{r.outcome}</td>
                        <td className="px-3 py-2 text-[#5F6368]">{r.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="flex justify-end pt-2">
                <button
                  type="button"
                  onClick={() => onUpdated(`Completed lifecycle operation for ${target.code}.`)}
                  className="bg-[#287EAD] px-4 py-1.5 font-semibold text-white"
                >
                  Done &amp; Refresh
                </button>
              </div>
            </div>
          ) : loadingCheck ? (
            <p className="py-6 text-center text-[#5F6368]">Inspecting sessions, locks, and preconditions...</p>
          ) : actionMode === "take_offline" && preflight ? (
            <div className="space-y-4">
              {preflight.blocking_reasons && preflight.blocking_reasons.length > 0 && (
                <div className="space-y-1 border border-amber-300 bg-amber-50 px-3 py-2 text-amber-900">
                  {preflight.blocking_reasons.map((r) => (
                    <div key={r} className="font-medium">
                      {r}
                    </div>
                  ))}
                </div>
              )}

              {/* Pre-disconnection Inspection */}
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="border border-[#E3E8EF] p-3">
                  <div className="mb-1.5 flex items-center gap-1.5 font-semibold text-[#1F1F1F]">
                    <Users className="h-3.5 w-3.5 text-[#287EAD]" />
                    Connected Operators ({preflight.active_operators_count})
                  </div>
                  {preflight.active_sessions.length === 0 ? (
                    <p className="text-[#5F6368]">No active operator sessions detected.</p>
                  ) : (
                    <ul className="space-y-1 text-[11px] text-[#444746]">
                      {preflight.active_sessions.map((s) => (
                        <li key={s.id}>
                          <strong>{s.user_email}</strong>
                          {s.business_unit_code ? ` • ${s.business_unit_code}` : ""} ({s.idle_seconds}s idle)
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div className="border border-[#E3E8EF] p-3">
                  <div className="mb-1.5 flex items-center gap-1.5 font-semibold text-[#1F1F1F]">
                    <Lock className="h-3.5 w-3.5 text-[#287EAD]" />
                    Operation Locks &amp; SSC Runtime
                  </div>
                  {preflight.active_locks.length > 0 ? (
                    <ul className="mb-2 space-y-1 text-[11px] text-red-700">
                      {preflight.active_locks.map((lk) => (
                        <li key={lk.id}>
                          Active lock: <strong>{lk.operation_type}</strong>
                          {lk.business_unit_code ? ` on ${lk.business_unit_code}` : ""}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mb-2 text-[#5F6368]">No blocking operation locks active.</p>
                  )}
                  {preflight.integrations.map((intg) => (
                    <div key={intg.integration} className="text-[11px] text-[#444746]">
                      {intg.label}: <strong>{intg.connectivity_status}</strong>
                      {intg.will_suspend && " (will be suspended)"}
                    </div>
                  ))}
                </div>
              </div>

              {preflight.group_units_breakdown && preflight.group_units_breakdown.length > 0 && (
                <div className="overflow-x-auto border border-[#C8CDD2]">
                  <table className="w-full text-left text-[11px]">
                    <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] uppercase text-[#5F6368]">
                      <tr>
                        <th className="px-3 py-1.5">Unit</th>
                        <th className="px-3 py-1.5">Current</th>
                        <th className="px-3 py-1.5">Operators</th>
                        <th className="px-3 py-1.5">State</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E3E8EF]">
                      {preflight.group_units_breakdown.map((u) => (
                        <tr key={u.id}>
                          <td className="px-3 py-1.5 font-mono font-semibold">{u.code} — {u.name}</td>
                          <td className="px-3 py-1.5">{u.status_display}</td>
                          <td className="px-3 py-1.5">{u.active_operators}</td>
                          <td className="px-3 py-1.5">{u.eligibility.replace(/_/g, " ")}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {preflight.active_operators_count > 0 && (
                <div className="space-y-2 border border-amber-300 bg-amber-50 p-3 text-amber-900">
                  <div className="flex items-center gap-1.5 font-semibold">
                    <ShieldAlert className="h-4 w-4 shrink-0" />
                    Active Operator Handling
                  </div>
                  <label className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="disconnect_strategy"
                      checked={!forceDisconnect}
                      onChange={() => {
                        setForceDisconnect(false);
                        setDisconnectMode("drain");
                      }}
                    />
                    <span>
                      <strong>Controlled Drain (Going Offline):</strong> Block new connections immediately,
                      warn connected operators, and complete Offline automatically when active sessions end.
                    </span>
                  </label>
                  <label className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="disconnect_strategy"
                      checked={forceDisconnect}
                      onChange={() => {
                        setForceDisconnect(true);
                        setDisconnectMode("auto");
                      }}
                    />
                    <span>
                      <strong>Force Disconnect:</strong> Terminate active operator sessions immediately and go Offline.
                    </span>
                  </label>
                </div>
              )}

              <label className="flex items-center gap-2 text-xs text-[#1F1F1F]">
                <input
                  type="checkbox"
                  checked={suspendIntegrations}
                  onChange={(e) => setSuspendIntegrations(e.target.checked)}
                />
                <span>Suspend active SSC runtime connections during Offline transition</span>
              </label>

              <input
                maxLength={255}
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                placeholder="Audit comment for Take Offline..."
                className="w-full border border-[#C8CDD2] px-3 py-1.5 text-xs outline-none focus:border-[#287EAD]"
              />

              <div className="flex justify-end gap-2 border-t border-[#E3E8EF] pt-3">
                <button
                  type="button"
                  onClick={onClose}
                  className="border border-[#C8CDD2] bg-white px-4 py-1.5 font-medium text-[#444746] hover:bg-[#F6F8FC]"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={saving || !preflight.can_take_offline}
                  onClick={() => void handleTakeOffline()}
                  className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                >
                  <Power className="h-3.5 w-3.5" />
                  {saving
                    ? "Processing..."
                    : preflight.active_operators_count > 0 && !forceDisconnect
                    ? "Start Going Offline Drain"
                    : "Take Offline"}
                </button>
              </div>
            </div>
          ) : actionMode === "put_online" && onlineCheck ? (
            <div className="space-y-4">
              {target.entityType === "BUSINESS_UNIT" ? (
                onlineCheck.eligible ? (
                  <div className="flex items-center gap-2 border border-emerald-200 bg-emerald-50 p-3 text-emerald-900">
                    <CheckCircle2 className="h-4 w-4 shrink-0" />
                    <span>
                      All Put Online preconditions passed (Live group Online, synchronized, lock-free, Base Currency configured).
                    </span>
                  </div>
                ) : (
                  <div className="space-y-1 border border-red-200 bg-red-50 p-3 text-red-900">
                    <div className="font-semibold">Cannot Bring Business Unit Online:</div>
                    <ul className="list-disc pl-5">
                      {(onlineCheck.reasons || []).map((r) => (
                        <li key={r}>{r}</li>
                      ))}
                    </ul>
                  </div>
                )
              ) : (
                <div className="space-y-3">
                  {onlineCheck.group_type !== "LIVE" ? (
                    <div className="border border-red-200 bg-red-50 p-3 text-red-900">
                      <strong>{onlineCheck.group_type} Group Isolated:</strong> Store and Packed Store groups cannot
                      be brought Online for normal ERP operations.
                    </div>
                  ) : target.currentStatus === "OFFLINE" ? (
                    <div className="border border-[#B7D7EA] bg-[#EEF6FC] p-3 text-[#1B4965]">
                      <strong>Bring Live Group Online:</strong> Clicking <strong>Put Group &amp; Selected Units Online</strong>{" "}
                      sets group <strong>{target.code}</strong> to <strong>Online</strong> and brings checked eligible
                      business units Online (unchecked or blocked units remain Offline).
                    </div>
                  ) : (
                    <div className="border border-[#E3E8EF] bg-[#FAFBFD] p-3 text-[#444746]">
                      Group <strong>{target.code}</strong> is already <strong>Online</strong>. Select eligible
                      Offline business units below to bring them Online.
                    </div>
                  )}

                  <div className="font-semibold text-[#1F1F1F]">
                    Contained Business Units ({(onlineCheck.units || []).length})
                  </div>
                  <div className="overflow-x-auto border border-[#C8CDD2]">
                    <table className="w-full text-left text-[11px]">
                      <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] uppercase text-[#5F6368]">
                        <tr>
                          <th className="px-3 py-1.5">Activate</th>
                          <th className="px-3 py-1.5">Unit</th>
                          <th className="px-3 py-1.5">Status</th>
                          <th className="px-3 py-1.5">Eligibility / Blocking Reason</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E3E8EF]">
                        {(onlineCheck.units || []).length === 0 ? (
                          <tr>
                            <td colSpan={4} className="px-3 py-4 text-center text-[#5F6368]">
                              No business units in this group yet. You can still bring this Live group itself Online.
                            </td>
                          </tr>
                        ) : (
                          (onlineCheck.units || []).map((u) => (
                            <tr key={u.id}>
                              <td className="px-3 py-1.5">
                                <input
                                  type="checkbox"
                                  disabled={!u.eligible}
                                  checked={Boolean(selectedOnlineIds[u.id])}
                                  onChange={(e) =>
                                    setSelectedOnlineIds((prev) => ({ ...prev, [u.id]: e.target.checked }))
                                  }
                                />
                              </td>
                              <td className="px-3 py-1.5 font-mono font-semibold">
                                {u.code} — {u.name}
                              </td>
                              <td className="px-3 py-1.5">{u.status}</td>
                              <td className="px-3 py-1.5">
                                {u.eligible ? (
                                  <span className="font-medium text-emerald-700">Eligible</span>
                                ) : (
                                  <span className="text-red-700">{u.reasons.join(" ")}</span>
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

              <input
                maxLength={255}
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                placeholder="Audit comment for Put Online..."
                className="w-full border border-[#C8CDD2] px-3 py-1.5 text-xs outline-none focus:border-[#287EAD]"
              />

              <div className="flex justify-end gap-2 border-t border-[#E3E8EF] pt-3">
                <button
                  type="button"
                  onClick={onClose}
                  className="border border-[#C8CDD2] bg-white px-4 py-1.5 font-medium text-[#444746] hover:bg-[#F6F8FC]"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={
                    saving ||
                    (target.entityType === "BUSINESS_UNIT" && !onlineCheck.eligible) ||
                    (target.entityType === "GROUP" &&
                      (onlineCheck.group_type !== "LIVE" ||
                        (target.currentStatus === "ONLINE" &&
                          !Object.values(selectedOnlineIds).some(Boolean))))
                  }
                  onClick={() => void handlePutOnline()}
                  className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                >
                  <Power className="h-3.5 w-3.5" />
                  {saving
                    ? "Activating..."
                    : target.entityType === "GROUP" && target.currentStatus === "OFFLINE"
                    ? "Put Group & Selected Units Online"
                    : target.entityType === "GROUP"
                    ? "Put Selected Units Online"
                    : "Put Online"}
                </button>
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
