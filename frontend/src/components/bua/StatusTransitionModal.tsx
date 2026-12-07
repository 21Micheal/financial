import { useState, type FormEvent } from "react";
import { AlertTriangle, X } from "lucide-react";
import { clsx } from "../ui/clsx";
import { buaAPI, type BUAConnectionStatus } from "../../services/api";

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

const STATUS_CHOICES: { value: BUAConnectionStatus; label: string; description: string }[] = [
  {
    value: "ONLINE",
    label: "Online",
    description: "Accept new operator connections and normal operations.",
  },
  {
    value: "GOING_OFFLINE",
    label: "Going Offline",
    description:
      "Reject new connections immediately; transition to Offline once active operators drain to zero.",
  },
  {
    value: "OFFLINE",
    label: "Offline",
    description: "Entity is closed and rejects all connections.",
  },
];

export function StatusTransitionModal({ target, onClose, onUpdated }: StatusTransitionModalProps) {
  const [nextStatus, setNextStatus] = useState<BUAConnectionStatus>(
    target?.currentStatus === "ONLINE" ? "GOING_OFFLINE" : "ONLINE",
  );
  const [comment, setComment] = useState("");
  const [forceDisconnect, setForceDisconnect] = useState(false);
  const [requiresConfirmation, setRequiresConfirmation] = useState(false);
  const [activeConflictCount, setActiveConflictCount] = useState(0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  if (!target) return null;

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError("");
    try {
      const { data } = await buaAPI.transitionStatus(target.entityType, target.id, {
        status: nextStatus,
        comment: comment.trim(),
        force_disconnect: forceDisconnect,
      });
      onUpdated(`${target.code} (${target.name}) status is now ${data.status_display}.`);
    } catch (err: any) {
      const resp = err.response;
      if (resp?.status === 409 && resp.data?.requires_going_offline_or_force) {
        setRequiresConfirmation(true);
        setActiveConflictCount(resp.data.active_operators || target.activeOperators);
        setError(resp.data.detail);
      } else {
        setError(resp?.data?.detail || "Failed to update connection status.");
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-[1px]">
      <div className="w-full max-w-lg border border-[#C8CDD2] bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3.5">
          <div>
            <span className="block text-[10px] font-bold uppercase tracking-wider text-[#287EAD]">
              LIFECYCLE CONTROL • {target.entityType.replace("_", " ")}
            </span>
            <h3 className="text-base font-bold text-[#182332]">
              Change Connection Status — {target.code} ({target.name})
            </h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1 text-slate-500 hover:bg-white hover:text-slate-800"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-5">
          <div className="flex items-center justify-between border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
            <span className="text-slate-600">
              Current Status: <strong className="text-[#182332]">{target.currentStatus}</strong>
            </span>
            <span className="text-slate-600">
              Active Operators: <strong className="text-[#182332]">{target.activeOperators}</strong>
            </span>
          </div>

          {error && (
            <div className="flex items-start gap-2 border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <span>{error}</span>
            </div>
          )}

          <div className="space-y-2">
            <span className="block text-xs font-semibold uppercase tracking-wide text-slate-600">
              Target Status
            </span>
            {STATUS_CHOICES.map((opt) => (
              <label
                key={opt.value}
                className={clsx(
                  "flex cursor-pointer items-start gap-2.5 border p-2.5 text-xs transition-colors",
                  nextStatus === opt.value
                    ? "border-[#287EAD] bg-[#EEF6FC]"
                    : "border-[#C8CDD2] bg-white hover:bg-slate-50",
                )}
              >
                <input
                  type="radio"
                  name="target_status"
                  value={opt.value}
                  checked={nextStatus === opt.value}
                  onChange={() => {
                    setNextStatus(opt.value);
                    setForceDisconnect(false);
                    setRequiresConfirmation(false);
                    setError("");
                  }}
                  className="mt-0.5"
                />
                <div>
                  <span className="block font-semibold text-[#182332]">{opt.label}</span>
                  <span className="text-slate-600">{opt.description}</span>
                </div>
              </label>
            ))}
          </div>

          {requiresConfirmation && nextStatus === "OFFLINE" && (
            <label className="flex items-start gap-2 border border-red-200 bg-red-50 p-3 text-xs text-red-900">
              <input
                type="checkbox"
                checked={forceDisconnect}
                onChange={(e) => setForceDisconnect(e.target.checked)}
                className="mt-0.5"
              />
              <span>
                Force disconnect <strong>{activeConflictCount}</strong> active operator session(s)
                and move straight to Offline. (Recommended alternative: choose{" "}
                <strong>Going Offline</strong>.)
              </span>
            </label>
          )}

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Audit Comment
            </span>
            <input
              type="text"
              maxLength={255}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              placeholder="Reason for status change (recorded in immutable audit log)"
              className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            />
          </label>

          <div className="flex items-center justify-end gap-2 border-t border-slate-200 pt-3">
            <button
              type="button"
              onClick={onClose}
              className="border border-[#C8CDD2] bg-white px-4 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving || (requiresConfirmation && nextStatus === "OFFLINE" && !forceDisconnect)}
              className="bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
            >
              {saving ? "Applying..." : "Apply Status"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
