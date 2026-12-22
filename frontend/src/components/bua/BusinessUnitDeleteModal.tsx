import React, { useEffect, useState } from "react";
import { AlertTriangle, ShieldAlert, Trash2, X, XCircle } from "lucide-react";
import { buaAPI, type BUADeleteAssessment } from "../../services/api";

interface Props {
  open: boolean;
  target: { id: string; code: string; name: string } | null;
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

export const BusinessUnitDeleteModal: React.FC<Props> = ({
  open,
  target,
  onClose,
  onSuccess,
  onError,
}) => {
  const [step, setStep] = useState<1 | 2>(1);
  const [assessment, setAssessment] = useState<BUADeleteAssessment | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);

  const [backupConfirmed, setBackupConfirmed] = useState(false);
  const [backupReference, setBackupReference] = useState("");
  const [confirmAck, setConfirmAck] = useState(false);
  const [confirmCode, setConfirmCode] = useState("");
  const [comment, setComment] = useState("");

  useEffect(() => {
    if (!open || !target) return;
    setStep(1);
    setAssessment(null);
    setBackupConfirmed(false);
    setBackupReference("");
    setConfirmAck(false);
    setConfirmCode("");
    setComment("");
    setLoading(true);
    buaAPI
      .assessBusinessUnitDelete(target.id)
      .then(({ data }) => setAssessment(data))
      .catch((err) => onError(extractErr(err, "Failed to run pre-deletion assessment.")))
      .finally(() => setLoading(false));
  }, [open, target?.id]);

  if (!open || !target) return null;

  const handleConfirmDelete = async () => {
    setBusy(true);
    try {
      const { data } = await buaAPI.confirmBusinessUnitDelete(target.id, {
        confirm_code: confirmCode.trim().toUpperCase(),
        confirm_acknowledge: confirmAck,
        backup_confirmed: backupConfirmed,
        backup_reference: backupReference.trim(),
        comment: comment.trim(),
      });
      onSuccess(
        `Deleted Business Unit ${data.deleted_bu_code} (Backup Ref: ${data.backup_reference}). Audit history preserved.`,
      );
      onClose();
    } catch (err) {
      onError(extractErr(err, "Business unit deletion failed."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4">
      <div className="flex max-h-[92vh] w-full max-w-3xl flex-col border border-[#C8CDD2] bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-red-50 px-5 py-3">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-red-700">
              Controlled Business Unit Deletion • Step {step} of 2
            </div>
            <h3 className="text-base font-semibold text-[#1F1F1F]">
              {target.code} — {target.name}
            </h3>
          </div>
          <button type="button" onClick={onClose} className="p-1 text-[#5F6368] hover:text-[#1F1F1F]">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 text-xs">
          {loading ? (
            <p className="text-[#5F6368]">Running pre-deletion dependency &amp; safety assessment...</p>
          ) : (
            assessment && (
              <>
                {step === 1 ? (
                  <div className="space-y-4">
                    {assessment.blockers.length > 0 && (
                      <div className="space-y-2 border border-red-300 bg-red-50 p-3 text-red-900">
                        <div className="flex items-center gap-1.5 font-semibold">
                          <XCircle className="h-4 w-4 shrink-0" />
                          Deletion Blocked ({assessment.blockers.length} critical safeguard(s))
                        </div>
                        {assessment.blockers.map((b) => (
                          <div key={b.key} className="border-t border-red-200 pt-1.5">
                            <div className="font-semibold">{b.label}</div>
                            <div className="text-[11px]">{b.detail}</div>
                          </div>
                        ))}
                      </div>
                    )}

                    {assessment.warnings.length > 0 && (
                      <div className="space-y-1.5 border border-amber-300 bg-amber-50 p-3 text-amber-900">
                        <div className="flex items-center gap-1.5 font-semibold">
                          <AlertTriangle className="h-4 w-4 shrink-0" />
                          Warnings &amp; Downstream Effects
                        </div>
                        {assessment.warnings.map((w) => (
                          <div key={w.key} className="text-[11px]">
                            <strong>{w.label}:</strong> {w.detail}
                          </div>
                        ))}
                      </div>
                    )}

                    <div className="grid gap-3 sm:grid-cols-2">
                      <div className="border border-[#C8CDD2] bg-[#FAFBFD] p-3">
                        <div className="mb-1.5 font-semibold uppercase text-[#5F6368]">
                          Objects Cleaned on Delete
                        </div>
                        <ul className="space-y-1 text-[11px] text-[#1F1F1F]">
                          <li>Direct User Access Grants: <strong>{assessment.internal_dependencies.user_access_grants}</strong></li>
                          <li>Default BU User Preferences Detached: <strong>{assessment.internal_dependencies.user_defaults}</strong></li>
                          <li>BU-Scoped Accounts: <strong>{assessment.internal_dependencies.bu_account_references}</strong></li>
                          <li>Address Links: <strong>{assessment.internal_dependencies.address_links}</strong></li>
                          <li>BUN Configuration: <strong>{assessment.internal_dependencies.has_bun_config ? "Yes" : "No"}</strong></li>
                        </ul>
                      </div>
                      <div className="border border-[#C8CDD2] bg-[#FAFBFD] p-3">
                        <div className="mb-1.5 font-semibold uppercase text-[#5F6368]">
                          Durable History Retained Permanently
                        </div>
                        <ul className="space-y-1 text-[11px] text-[#1F1F1F]">
                          <li>BUA Audit Log Entries: <strong>{assessment.preserved_history.bua_audit_logs}</strong></li>
                          <li>Archive Job Records: <strong>{assessment.preserved_history.archive_jobs}</strong></li>
                          <li>Sync Job Records: <strong>{assessment.preserved_history.sync_jobs}</strong></li>
                          <li>Pack Manifests: <strong>{assessment.preserved_history.pack_manifests}</strong></li>
                        </ul>
                      </div>
                    </div>

                    <div className="border border-[#C8CDD2]">
                      <div className="border-b border-[#C8CDD2] bg-[#F6F8FC] px-3 py-1.5 text-[11px] font-semibold uppercase text-[#5F6368]">
                        ERP Module Dependency Adapters
                      </div>
                      <div className="divide-y divide-[#E3E8EF]">
                        {assessment.module_dependencies.map((m) => (
                          <div key={m.module_key} className="flex items-center justify-between px-3 py-2 text-[11px]">
                            <div>
                              <div className="font-semibold text-[#1F1F1F]">{m.module_label}</div>
                              <div className="text-[#5F6368]">{m.detail}</div>
                            </div>
                            <span
                              className={`border px-1.5 py-0.5 text-[10px] font-semibold ${
                                m.blocking
                                  ? "border-red-200 bg-red-50 text-red-700"
                                  : m.implemented
                                  ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                                  : "border-slate-200 bg-slate-50 text-slate-600"
                              }`}
                            >
                              {m.blocking ? "BLOCKED" : m.implemented ? `Ready (${m.count ?? 0})` : "Not Installed"}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>

                    <div className="flex justify-end gap-2 border-t border-[#E3E8EF] pt-3">
                      <button
                        type="button"
                        onClick={onClose}
                        className="border border-[#C8CDD2] bg-white px-3.5 py-1.5 font-medium text-[#444746]"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        disabled={!assessment.can_delete}
                        onClick={() => setStep(2)}
                        className="bg-red-700 px-4 py-1.5 font-semibold text-white hover:bg-red-800 disabled:opacity-50"
                      >
                        Continue to Backup &amp; Confirmation
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="space-y-4">
                    <div className="flex items-start gap-2 border border-red-300 bg-red-50 p-3 text-red-900">
                      <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
                      <div>
                        <strong>Irreversible Business Unit Deletion:</strong> Deleting{" "}
                        <strong>
                          {target.code} — {target.name}
                        </strong>{" "}
                        removes the unit from group <strong>{assessment.business_unit.group_code}</strong> while
                        retaining full immutable BUA History.
                      </div>
                    </div>

                    <div className="space-y-3 border border-[#C8CDD2] bg-[#FAFBFD] p-4">
                      <label className="block">
                        <span className="mb-1 block font-semibold uppercase text-[#5F6368]">
                          Mandatory Backup Reference / Snapshot ID *
                        </span>
                        <input
                          value={backupReference}
                          onChange={(e) => setBackupReference(e.target.value)}
                          placeholder="e.g. BK-20261222-PREDELETE"
                          className="w-full border border-[#C8CDD2] bg-white px-3 py-1.5 font-mono text-xs outline-none focus:border-red-700"
                        />
                      </label>

                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={backupConfirmed}
                          onChange={(e) => setBackupConfirmed(e.target.checked)}
                        />
                        <span>
                          I verify a verified backup or Packed Store snapshot has been captured prior to deletion.
                        </span>
                      </label>

                      <label className="block">
                        <span className="mb-1 block font-semibold uppercase text-[#5F6368]">
                          Type exact Business Unit Code &lsquo;{target.code}&rsquo; to confirm *
                        </span>
                        <input
                          value={confirmCode}
                          onChange={(e) => setConfirmCode(e.target.value.toUpperCase())}
                          placeholder={target.code}
                          className="w-full border border-[#C8CDD2] bg-white px-3 py-1.5 font-mono text-xs uppercase outline-none focus:border-red-700"
                        />
                      </label>

                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={confirmAck}
                          onChange={(e) => setConfirmAck(e.target.checked)}
                        />
                        <span>
                          I acknowledge this permanently deletes Business Unit <strong>{target.code}</strong>.
                        </span>
                      </label>

                      <input
                        value={comment}
                        onChange={(e) => setComment(e.target.value)}
                        placeholder="Deletion reason / change ticket reference..."
                        className="w-full border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs outline-none focus:border-[#287EAD]"
                      />
                    </div>

                    <div className="flex justify-between border-t border-[#E3E8EF] pt-3">
                      <button
                        type="button"
                        onClick={() => setStep(1)}
                        className="border border-[#C8CDD2] bg-white px-3.5 py-1.5 font-medium text-[#444746]"
                      >
                        Back to Assessment
                      </button>
                      <button
                        type="button"
                        disabled={
                          busy ||
                          !backupConfirmed ||
                          !backupReference.trim() ||
                          !confirmAck ||
                          confirmCode.trim().toUpperCase() !== target.code
                        }
                        onClick={() => void handleConfirmDelete()}
                        className="inline-flex items-center gap-1.5 bg-red-700 px-4 py-1.5 font-semibold text-white hover:bg-red-800 disabled:opacity-50"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                        Permanently Delete Business Unit
                      </button>
                    </div>
                  </div>
                )}
              </>
            )
          )}
        </div>
      </div>
    </div>
  );
};

export default BusinessUnitDeleteModal;
