import { useCallback, useState } from "react";
import { AlertTriangle, CheckCircle2, Info, X } from "lucide-react";
import { clsx } from "./clsx";

export type ToastType = "success" | "info" | "warning" | "error";

export interface ToastItem {
  id: string;
  type: ToastType;
  message: string;
}

export function useToast(durationMs = 4500) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const push = useCallback(
    (message: string, type: ToastType = "success") => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      setToasts((prev) => [...prev.slice(-3), { id, type, message }]);
      window.setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
      }, durationMs);
    },
    [durationMs],
  );

  return { toasts, push, dismiss };
}

const TOAST_STYLE: Record<ToastType, { box: string; icon: typeof Info; iconCls: string }> = {
  success: {
    box: "border-emerald-200 bg-white text-[#1F1F1F] shadow-lg",
    icon: CheckCircle2,
    iconCls: "text-emerald-600",
  },
  info: {
    box: "border-[#9ECAE8] bg-white text-[#1F1F1F] shadow-lg",
    icon: Info,
    iconCls: "text-[#287EAD]",
  },
  warning: {
    box: "border-amber-200 bg-white text-[#1F1F1F] shadow-lg",
    icon: AlertTriangle,
    iconCls: "text-amber-600",
  },
  error: {
    box: "border-red-200 bg-white text-[#1F1F1F] shadow-lg",
    icon: AlertTriangle,
    iconCls: "text-red-600",
  },
};

export function ToastContainer({
  toasts,
  onDismiss,
}: {
  toasts: ToastItem[];
  onDismiss: (id: string) => void;
}) {
  if (toasts.length === 0) return null;

  return (
    <div
      aria-live="polite"
      className="pointer-events-none fixed right-4 top-4 z-[80] flex w-full max-w-sm flex-col gap-2"
    >
      {toasts.map((t) => {
        const cfg = TOAST_STYLE[t.type];
        const Icon = cfg.icon;
        return (
          <div
            key={t.id}
            role="status"
            className={clsx(
              "pointer-events-auto flex items-start gap-2.5 border px-3.5 py-3 text-xs",
              cfg.box,
            )}
          >
            <Icon className={clsx("mt-0.5 h-4 w-4 shrink-0", cfg.iconCls)} />
            <span className="flex-1 leading-relaxed">{t.message}</span>
            <button
              type="button"
              onClick={() => onDismiss(t.id)}
              className="text-[#5F6368] hover:text-[#1F1F1F]"
              aria-label="Dismiss notification"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
