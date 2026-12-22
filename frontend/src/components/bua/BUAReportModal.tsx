import { useCallback, useEffect, useState } from "react";
import { Download, FileSpreadsheet, FileText, Printer, X } from "lucide-react";
import { clsx } from "../ui/clsx";
import { extractApiError } from "../../lib/buaValidation";
import { buaAPI, type BUAReportPayload } from "../../services/api";

export interface ReportTargetSpec {
  organizationId?: string;
  scopeType: "DOMAIN" | "GROUP" | "BUSINESS_UNIT";
  groupId?: string;
  businessUnitId?: string;
  groupType?: string;
  statusFilter?: string;
  label: string;
}

interface Props {
  open: boolean;
  target: ReportTargetSpec | null;
  onClose: () => void;
}

export function BUAReportModal({ open, target, onClose }: Props) {
  const [report, setReport] = useState<BUAReportPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [downloading, setDownloading] = useState<"pdf" | "xlsx" | null>(null);
  const [error, setError] = useState("");

  const fetchPreview = useCallback(async () => {
    if (!open || !target) return;
    setLoading(true);
    setError("");
    try {
      const { data } = await buaAPI.getReport({
        organization_id: target.organizationId,
        scope_type: target.scopeType,
        group_id: target.groupId,
        business_unit_id: target.businessUnitId,
        group_type: target.groupType && target.groupType !== "ALL" ? target.groupType : undefined,
        status: target.statusFilter && target.statusFilter !== "ALL" ? target.statusFilter : undefined,
      });
      setReport(data);
    } catch (err) {
      setError(extractApiError(err, "Unable to generate Business Unit Administration report."));
      setReport(null);
    } finally {
      setLoading(false);
    }
  }, [open, target]);

  useEffect(() => {
    void fetchPreview();
  }, [fetchPreview]);

  if (!open || !target) return null;

  const handleExport = async (fmt: "pdf" | "xlsx") => {
    setDownloading(fmt);
    setError("");
    try {
      const resp = await buaAPI.downloadReport(fmt, {
        organization_id: target.organizationId,
        scope_type: target.scopeType,
        group_id: target.groupId,
        business_unit_id: target.businessUnitId,
        group_type: target.groupType && target.groupType !== "ALL" ? target.groupType : undefined,
        status: target.statusFilter && target.statusFilter !== "ALL" ? target.statusFilter : undefined,
      });
      const blob = new Blob([resp.data], {
        type:
          fmt === "pdf"
            ? "application/pdf"
            : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      const code = (report?.organization.code || "bua").toLowerCase();
      a.download = `bua-report-${code}.${fmt}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(extractApiError(err, `Failed to export ${fmt.toUpperCase()} report.`));
    } finally {
      setDownloading(null);
    }
  };

  const handlePrint = () => {
    if (!report) return;
    const printWin = window.open("", "_blank", "width=1100,height=800");
    if (!printWin) {
      window.print();
      return;
    }
    const esc = (v: unknown) =>
      String(v ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;");

    const groupRowsHtml = report.groups
      .map(
        (g) => `
        <tr>
          <td>${esc(g.code)}</td>
          <td>${esc(g.name)}</td>
          <td>${esc(g.group_type_display)}</td>
          <td>${esc(g.status_display)}</td>
          <td>${g.authorized_unit_count} / ${g.max_business_units}</td>
          <td>${g.sync_required ? "Yes" : "No"}</td>
          <td>${g.active_operators}</td>
        </tr>`,
      )
      .join("");

    const buRowsHtml = report.business_units
      .map(
        (u) => `
        <tr>
          <td><strong>${esc(u.code)}</strong></td>
          <td>${esc(u.name)}</td>
          <td>${esc(u.group_code)}</td>
          <td>${esc(u.group_type_display)}</td>
          <td>${esc(u.status_display)}</td>
          <td>${esc(u.setup_status_display)}</td>
          <td>${esc(u.v1_currency_code)}</td>
          <td>${esc(u.v3_summary)}</td>
          <td>${esc(u.active_ledgers)}</td>
          <td>${esc(u.report_models)}</td>
          <td>${esc(u.data_access_group)}</td>
          <td>${esc(u.last_action_code)}</td>
        </tr>`,
      )
      .join("");

    printWin.document.write(`<!DOCTYPE html>
<html>
<head>
<title>${esc(report.report_title)} — ${esc(report.organization.code)}</title>
<style>
  body { font-family: Arial, sans-serif; color: #1F1F1F; margin: 24px; font-size: 11px; }
  h1 { font-size: 18px; margin: 0 0 4px; color: #287EAD; }
  .meta { color: #5F6368; margin-bottom: 14px; font-size: 11px; }
  .summary { display: flex; gap: 20px; border: 1px solid #C8CDD2; padding: 10px 14px; background: #F8FAFC; margin-bottom: 18px; }
  h2 { font-size: 12px; text-transform: uppercase; letter-spacing: 0.04em; margin: 16px 0 6px; color: #444746; }
  table { width: 100%; border-collapse: collapse; margin-bottom: 16px; }
  th, td { border: 1px solid #DDE3EA; padding: 6px 8px; text-align: left; }
  th { background: #F6F8FC; font-size: 10px; text-transform: uppercase; color: #5F6368; }
  @media print { @page { size: landscape; margin: 12mm; } }
</style>
</head>
<body>
  <h1>${esc(report.report_title)}</h1>
  <div class="meta">
    Organization: <strong>${esc(report.organization.name)} (${esc(report.organization.code)})</strong> &bull;
    Domain: <strong>${esc(report.domain.name)}</strong> &bull;
    Scope: <strong>${esc(report.scope_label)}</strong> &bull;
    Generated: ${esc(report.generated_at)} by ${esc(report.generated_by)}
  </div>
  <div class="summary">
    <div>Groups: <strong>${report.summary.group_count}</strong></div>
    <div>Authorized Business Units: <strong>${report.summary.business_unit_count}</strong></div>
    <div>Live: <strong>${report.summary.live_units}</strong></div>
    <div>Store / Packed Store: <strong>${report.summary.store_units}</strong></div>
    <div>Online: <strong>${report.summary.online_units}</strong></div>
    <div>Sync Needed: <strong>${report.summary.sync_needed_units}</strong></div>
  </div>
  <h2>Business Unit Groups</h2>
  <table>
    <thead><tr><th>Code</th><th>Name</th><th>Type</th><th>Status</th><th>Units</th><th>Sync Needed</th><th>Operators</th></tr></thead>
    <tbody>${groupRowsHtml}</tbody>
  </table>
  <h2>Authorized Business Units Configuration</h2>
  <table>
    <thead><tr><th>BU</th><th>Name</th><th>Group</th><th>Type</th><th>Status</th><th>Setup</th><th>V1 CCY</th><th>Value 3</th><th>Ledgers</th><th>Report Models</th><th>DAG</th><th>Last Action</th></tr></thead>
    <tbody>${buRowsHtml}</tbody>
  </table>
</body>
</html>`);
    printWin.document.close();
    printWin.focus();
    printWin.print();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4">
      <div className="flex max-h-[92vh] w-full max-w-6xl flex-col border border-[#C8CDD2] bg-white shadow-2xl">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3.5">
          <div>
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[#287EAD]">
              Business Unit Administration Report Preview
            </span>
            <h2 className="mt-0.5 text-base font-semibold text-[#1F1F1F]">
              {target.label}
            </h2>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={!report || loading}
              onClick={handlePrint}
              className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1F1F] hover:bg-[#EDEDED] disabled:opacity-40"
            >
              <Printer className="h-3.5 w-3.5" />
              <span>Print</span>
            </button>
            <button
              type="button"
              disabled={!report || Boolean(downloading)}
              onClick={() => void handleExport("pdf")}
              className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1F1F] hover:bg-[#EDEDED] disabled:opacity-40"
            >
              <FileText className="h-3.5 w-3.5 text-red-700" />
              <span>{downloading === "pdf" ? "Exporting PDF..." : "Export PDF"}</span>
            </button>
            <button
              type="button"
              disabled={!report || Boolean(downloading)}
              onClick={() => void handleExport("xlsx")}
              className="inline-flex items-center gap-1.5 bg-[#287EAD] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-40"
            >
              {downloading === "xlsx" ? (
                <Download className="h-3.5 w-3.5 animate-pulse" />
              ) : (
                <FileSpreadsheet className="h-3.5 w-3.5" />
              )}
              <span>{downloading === "xlsx" ? "Exporting Excel..." : "Export Excel (.xlsx)"}</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              className="border border-[#C8CDD2] bg-white p-1.5 text-[#5F6368] hover:bg-[#EDEDED]"
              aria-label="Close report"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto p-5 text-xs text-[#1F1F1F]">
          {error && (
            <div className="border border-red-300 bg-red-50 px-4 py-3 text-red-800">{error}</div>
          )}

          {loading ? (
            <div className="py-16 text-center text-sm text-[#5F6368]">
              Generating authorized Business Unit Administration report...
            </div>
          ) : report ? (
            <>
              <div className="grid grid-cols-1 gap-2 border border-[#C8CDD2] bg-[#F8FAFC] p-4 md:grid-cols-3">
                <div>Organization: <strong>{report.organization.name} ({report.organization.code})</strong></div>
                <div>Domain: <strong>{report.domain.name}</strong></div>
                <div>Scope: <strong>{report.scope_label}</strong></div>
                <div>Language: <strong>{report.domain.language}</strong></div>
                <div>Generated By: <strong>{report.generated_by}</strong></div>
                <div>Timestamp: <strong>{new Date(report.generated_at).toLocaleString()}</strong></div>
              </div>

              <div className="flex flex-wrap gap-6 border border-[#C8CDD2] bg-white px-4 py-2.5 text-[11px] text-[#5F6368]">
                <span>Groups: <strong className="text-[#1F1F1F]">{report.summary.group_count}</strong></span>
                <span>Authorized BUs: <strong className="text-[#1F1F1F]">{report.summary.business_unit_count}</strong></span>
                <span>Live: <strong className="text-emerald-700">{report.summary.live_units}</strong></span>
                <span>Store / Packed: <strong className="text-[#287EAD]">{report.summary.store_units}</strong></span>
                <span>Online: <strong className="text-emerald-700">{report.summary.online_units}</strong></span>
                <span>Sync Needed: <strong className={report.summary.sync_needed_units > 0 ? "text-amber-800" : ""}>{report.summary.sync_needed_units}</strong></span>
              </div>

              {/* Authorized Groups */}
              <div>
                <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-[#5F6368]">
                  Authorized Business Unit Groups ({report.groups.length})
                </h3>
                <div className="overflow-x-auto border border-[#C8CDD2]">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase text-[#5F6368]">
                      <tr>
                        <th className="px-3 py-2">Code</th>
                        <th className="px-3 py-2">Name</th>
                        <th className="px-3 py-2">Type</th>
                        <th className="px-3 py-2">Status</th>
                        <th className="px-3 py-2">Authorized / Cap</th>
                        <th className="px-3 py-2">Sync</th>
                        <th className="px-3 py-2">Operators</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E3E8EF]">
                      {report.groups.map((g) => (
                        <tr key={g.id}>
                          <td className="px-3 py-2 font-mono font-bold text-[#287EAD]">{g.code}</td>
                          <td className="px-3 py-2 font-medium">{g.name}</td>
                          <td className="px-3 py-2">{g.group_type_display}</td>
                          <td className="px-3 py-2">{g.status_display}</td>
                          <td className="px-3 py-2 font-mono">{g.authorized_unit_count} / {g.max_business_units}</td>
                          <td className="px-3 py-2">{g.sync_required ? "Sync Needed" : "In Sync"}</td>
                          <td className="px-3 py-2">{g.active_operators}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* Authorized Business Units */}
              <div>
                <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-[#5F6368]">
                  Authorized Business Units Configuration ({report.business_units.length})
                </h3>
                <div className="overflow-x-auto border border-[#C8CDD2]">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase text-[#5F6368]">
                      <tr>
                        <th className="px-3 py-2">BU</th>
                        <th className="px-3 py-2">Name / Lookup</th>
                        <th className="px-3 py-2">Group</th>
                        <th className="px-3 py-2">Status / Setup</th>
                        <th className="px-3 py-2">Currencies (Pivot / V1 / V3)</th>
                        <th className="px-3 py-2">Optional V4/V5/Memo</th>
                        <th className="px-3 py-2">Ledgers (Active / Budget)</th>
                        <th className="px-3 py-2">Report Models</th>
                        <th className="px-3 py-2">Data Access &amp; SSC</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E3E8EF]">
                      {report.business_units.map((u) => (
                        <tr key={u.id} className="hover:bg-[#F6F8FC]/60">
                          <td className="px-3 py-2 font-mono font-bold text-[#287EAD]">{u.code}</td>
                          <td className="px-3 py-2">
                            <div className="font-medium">{u.name}</div>
                            {u.lookup_code && <div className="font-mono text-[10px] text-[#5F6368]">Lookup: {u.lookup_code}</div>}
                          </td>
                          <td className="px-3 py-2">
                            <div>{u.group_code}</div>
                            <div className="text-[10px] text-[#5F6368]">{u.group_type_display}</div>
                          </td>
                          <td className="px-3 py-2">
                            <div className={clsx("font-semibold", u.status === "ONLINE" ? "text-emerald-700" : "text-slate-600")}>
                              {u.status_display}
                            </div>
                            <div className="text-[10px] text-[#5F6368]">{u.setup_status_display}</div>
                          </td>
                          <td className="px-3 py-2 text-[11px]">
                            <div>{u.pivot_currency} • V1: <strong>{u.v1_currency_code}</strong></div>
                            <div className="text-[#5F6368]">V3: {u.v3_summary}</div>
                          </td>
                          <td className="px-3 py-2 font-mono text-[11px] text-[#5F6368]">
                            {[
                              u.v4_enabled ? "V4" : null,
                              u.v5_enabled ? "V5" : null,
                              u.memo_enabled ? "Memo" : null,
                            ]
                              .filter(Boolean)
                              .join(", ") || "None"}
                          </td>
                          <td className="px-3 py-2 text-[11px]">
                            <div>Active: <strong>{u.active_ledgers}</strong></div>
                            <div className="text-[#5F6368]">
                              P:{u.primary_budget_ledger} • PC:{u.purchase_commitment_ledger} • ER:{u.expected_revenue_ledger}
                            </div>
                          </td>
                          <td className="px-3 py-2 font-mono text-[11px]">{u.report_models}</td>
                          <td className="px-3 py-2 text-[11px]">
                            <div>{u.data_access_group}</div>
                            <div className="text-[#5F6368]">SSC: {u.ssc_active ? u.ssc_connectivity : "Disabled"}</div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}
