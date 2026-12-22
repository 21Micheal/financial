import React, { useEffect, useState } from "react";
import { ArrowUpRight, CheckCircle2, X, XCircle } from "lucide-react";
import { buaAPI, type BUAConvertToLiveValidation, type BUAGroupNode } from "../../services/api";

interface Props {
  open: boolean;
  group: BUAGroupNode | null;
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

export const ConvertGroupToLiveModal: React.FC<Props> = ({
  open,
  group,
  onClose,
  onSuccess,
  onError,
}) => {
  const [validation, setValidation] = useState<BUAConvertToLiveValidation | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [comment, setComment] = useState("");

  useEffect(() => {
    if (!open || !group) return;
    setConfirmed(false);
    setComment("");
    setLoading(true);
    buaAPI
      .validateConvertToLive(group.id)
      .then(({ data }) => setValidation(data))
      .catch((err) => onError(extractErr(err, "Failed to validate Store-to-Live conversion.")))
      .finally(() => setLoading(false));
  }, [open, group?.id]);

  if (!open || !group) return null;

  const handleConvert = async () => {
    setBusy(true);
    try {
      const res = await buaAPI.convertStoreToLive(group.id, {
        confirm_convert: confirmed,
        comment: comment.trim(),
      });
      onSuccess(
        `Converted ${res.data.group_code} to Live (${res.data.converted_unit_count} unit(s), kept Offline).`,
      );
      onClose();
    } catch (err) {
      onError(extractErr(err, "Store-to-Live conversion failed."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="w-full max-w-2xl border border-[#C8CDD2] bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[#287EAD]">
              Convert {group.group_type_display} Group to Live
            </div>
            <h3 className="text-base font-semibold text-[#1F1F1F]">
              {group.code} — {group.name}
            </h3>
          </div>
          <button type="button" onClick={onClose} className="p-1 text-[#5F6368] hover:text-[#1F1F1F]">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-4 p-5 text-xs">
          {loading ? (
            <p className="text-[#5F6368]">Running Store-to-Live conversion safety checks...</p>
          ) : (
            validation && (
              <>
                <div className="space-y-2 border border-[#C8CDD2] p-3">
                  <div className="text-[11px] font-semibold uppercase text-[#5F6368]">
                    Pre-Conversion Integrity &amp; Synchronization Checks ({validation.group.unit_count} unit(s))
                  </div>
                  {validation.checks.map((chk) => (
                    <div key={chk.key} className="flex items-start gap-2 border-t border-[#E3E8EF] pt-2">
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

                <div className="border border-amber-200 bg-amber-50 p-3 text-[11px] text-amber-900">
                  {validation.post_conversion_note}
                </div>

                <label className="flex items-center gap-2 text-xs text-[#1F1F1F]">
                  <input
                    type="checkbox"
                    disabled={!validation.can_convert}
                    checked={confirmed}
                    onChange={(e) => setConfirmed(e.target.checked)}
                  />
                  <span>
                    Confirm converting <strong>{group.code}</strong> to a <strong>Live</strong> group (Offline).
                  </span>
                </label>

                <input
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                  placeholder="Audit comment for Store-to-Live conversion..."
                  className="w-full border border-[#C8CDD2] px-3 py-1.5 text-xs outline-none focus:border-[#287EAD]"
                />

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
                    disabled={busy || !validation.can_convert || !confirmed}
                    onClick={() => void handleConvert()}
                    className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                  >
                    <ArrowUpRight className="h-3.5 w-3.5" />
                    Convert to Live
                  </button>
                </div>
              </>
            )
          )}
        </div>
      </div>
    </div>
  );
};

export default ConvertGroupToLiveModal;
