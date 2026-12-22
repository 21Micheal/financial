import { X } from "lucide-react";
import { clsx } from "./clsx";

interface NoticeModalProps {
  open: boolean;
  tone?: "success" | "error" | "warning" | "info";
  title: string;
  message: string;
  details?: string[];
  onClose: () => void;
}

export function NoticeModal({
  open,
  tone = "info",
  title,
  message,
  details,
  onClose,
}: NoticeModalProps) {
  if (!open) return null;

  const headerTone =
    tone === "error"
      ? "border-b border-red-200 bg-red-50 text-red-900"
      : tone === "warning"
      ? "border-b border-amber-200 bg-amber-50 text-amber-900"
      : tone === "success"
      ? "border-b border-emerald-200 bg-emerald-50 text-emerald-900"
      : "border-b border-[#C8CDD2] bg-[#F6F8FC] text-[#1F1F1F]";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4"
      role="dialog"
      aria-modal="true"
    >
      <div className="w-full max-w-md border border-[#C8CDD2] bg-white shadow-xl">
        <div className={clsx("flex items-center justify-between px-5 py-3", headerTone)}>
          <h3 className="text-sm font-semibold">{title}</h3>
          <button type="button" onClick={onClose} aria-label="Close notice">
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="space-y-3 p-5 text-xs text-[#1F1F1F]">
          <p className="leading-relaxed">{message}</p>
          {details && details.length > 0 && (
            <ul className="list-disc space-y-1 pl-4 text-[11px] text-[#5F6368]">
              {details.map((d, idx) => (
                <li key={idx}>{d}</li>
              ))}
            </ul>
          )}
          <div className="flex justify-end pt-2">
            <button
              type="button"
              onClick={onClose}
              className="bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92]"
            >
              Dismiss
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
