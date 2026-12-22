import { useNavigate } from "react-router-dom";
import { ArrowUpRight, CheckCircle2, Clock, MinusCircle, RefreshCw, ShieldAlert, XCircle } from "lucide-react";
import { clsx } from "../ui/clsx";
import type { SetupReadinessResponse, SetupReadinessTask } from "../../services/api";

interface Props {
  readiness: SetupReadinessResponse | null;
  onSelectLocalTab: (tabId: string) => void;
  onRefresh: () => Promise<void>;
}

const STATUS_BADGE: Record<
  SetupReadinessTask["status"],
  { label: string; cls: string; icon: typeof CheckCircle2 }
> = {
  COMPLETED: { label: "Completed", cls: "text-emerald-700", icon: CheckCircle2 },
  IN_PROGRESS: { label: "In Progress", cls: "text-[#287EAD]", icon: Clock },
  NOT_STARTED: { label: "Not Started", cls: "text-amber-800", icon: Clock },
  OPTIONAL: { label: "Optional", cls: "text-slate-600", icon: MinusCircle },
  BLOCKED: { label: "Blocked", cls: "text-red-700", icon: ShieldAlert },
  FAILED: { label: "Failed", cls: "text-red-700", icon: XCircle },
};

export function SetupReadinessTab({ readiness, onSelectLocalTab, onRefresh }: Props) {
  const navigate = useNavigate();

  if (!readiness) {
    return (
      <div className="p-6 text-xs text-[#5F6368]">
        Setup readiness assessment is not available yet.
      </div>
    );
  }

  const openTaskRoute = (task: SetupReadinessTask) => {
    const buPrefix = `/bua/units/${readiness.business_unit_id}/setup`;
    if (task.canonical_route.startsWith(buPrefix)) {
      const url = new URL(task.canonical_route, window.location.origin);
      const targetTab = url.searchParams.get("tab") || "header";
      onSelectLocalTab(targetTab);
      return;
    }
    navigate(task.canonical_route);
  };

  const counts = readiness.summary_counts;

  return (
    <div className="space-y-5 p-6 text-xs text-[#1F1F1F]">
      {/* Overall vs Declared Form Readiness Banner */}
      <div className="flex flex-wrap items-center justify-between gap-4 border border-[#C8CDD2] bg-[#F8FAFC] p-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-sm font-semibold">Business Unit Setup Readiness Dashboard</span>
            <span
              className={clsx(
                "font-semibold",
                readiness.operational_ready ? "text-emerald-700" : "text-amber-800",
              )}
            >
              Operational Readiness: {readiness.operational_ready ? "Ready for Financial Operations" : "Pending Dependencies / Offline"}
            </span>
          </div>
          <p className="text-[#5F6368]">
            Forms Saved Status: <strong>{readiness.declared_setup_status}</strong> • Configuration Dependencies Validated:{" "}
            <strong>{readiness.configuration_ready ? "Yes" : "No"}</strong> • Mandatory Outstanding:{" "}
            <strong className={counts.mandatory_outstanding > 0 ? "text-red-700" : "text-emerald-700"}>
              {counts.mandatory_outstanding}
            </strong>
          </p>
        </div>

        <button
          type="button"
          onClick={() => void onRefresh()}
          className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 font-medium hover:bg-[#F6F8FC]"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          <span>Recalculate Readiness</span>
        </button>
      </div>

      {/* 7 Readiness Domain Indicators */}
      <div>
        <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-[#5F6368]">
          Readiness Domains
        </h3>
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
          {Object.entries(readiness.readiness_domains).map(([key, dom]) => {
            const tone =
              dom.status === "COMPLETED"
                ? "border-emerald-300 bg-emerald-50/40 text-emerald-800"
                : dom.status === "BLOCKED" || dom.status === "FAILED"
                ? "border-red-300 bg-red-50/40 text-red-800"
                : dom.status === "OPTIONAL"
                ? "border-[#C8CDD2] bg-white text-slate-600"
                : "border-amber-300 bg-amber-50/40 text-amber-800";
            return (
              <div key={key} className={clsx("border p-3", tone)}>
                <div className="text-[11px] font-medium text-[#5F6368]">{dom.name}</div>
                <div className="mt-1 text-xs font-semibold">{dom.status.replace("_", " ")}</div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Summary Bar */}
      <div className="flex flex-wrap gap-5 border border-[#C8CDD2] bg-white px-4 py-2.5 text-[11px] text-[#5F6368]">
        <span>Total Tasks: <strong className="text-[#1F1F1F]">{counts.total}</strong></span>
        <span className="text-emerald-700">Completed: <strong>{counts.completed}</strong></span>
        <span className="text-[#287EAD]">In Progress: <strong>{counts.in_progress}</strong></span>
        <span className="text-amber-800">Not Started: <strong>{counts.not_started}</strong></span>
        <span>Optional: <strong>{counts.optional}</strong></span>
        <span className={counts.blocked + counts.failed > 0 ? "text-red-700" : ""}>
          Blocked / Failed: <strong>{counts.blocked + counts.failed}</strong>
        </span>
      </div>

      {/* 15-Task Dependency Checklist (Links contextually to Canonical Functions) */}
      <div className="overflow-x-auto border border-[#C8CDD2] bg-white">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase tracking-wider text-[#5F6368]">
            <tr>
              <th className="px-4 py-2.5">Setup Dependency</th>
              <th className="px-4 py-2.5">Requirement</th>
              <th className="px-4 py-2.5">Status</th>
              <th className="px-4 py-2.5">Current Evaluation</th>
              <th className="px-4 py-2.5 text-right">Canonical Function</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#E3E8EF]">
            {readiness.tasks.map((task) => {
              const badge = STATUS_BADGE[task.status];
              const Icon = badge.icon;
              return (
                <tr key={task.key} className="hover:bg-[#F6F8FC]/60">
                  <td className="px-4 py-2.5 font-medium text-[#1F1F1F]">{task.title}</td>
                  <td className="px-4 py-2.5 text-[11px] text-[#5F6368]">{task.requirement}</td>
                  <td className="px-4 py-2.5">
                    <span className={clsx("inline-flex items-center gap-1 font-semibold", badge.cls)}>
                      <Icon className="h-3.5 w-3.5" />
                      <span>{badge.label}</span>
                    </span>
                  </td>
                  <td className="px-4 py-2.5 text-[#444746]">{task.detail}</td>
                  <td className="px-4 py-2.5 text-right">
                    <button
                      type="button"
                      onClick={() => openTaskRoute(task)}
                      className="inline-flex items-center gap-1 border border-[#C8CDD2] bg-white px-2.5 py-1 text-[11px] font-medium text-[#287EAD] hover:bg-[#EEF6FC]"
                    >
                      <span className="font-mono font-bold">{task.function_code}</span>
                      <ArrowUpRight className="h-3 w-3" />
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
