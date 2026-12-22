import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, ArrowUpRight, Save } from "lucide-react";
import CustomListbox from "../ui/CustomListbox";
import { NoticeModal } from "../ui/NoticeModal";
import {
  ledgerAPI,
  type BUABusinessUnitDetail,
  type LedgerAssignmentsResponse,
} from "../../services/api";
import { extractApiError } from "../../lib/buaValidation";

interface Props {
  bu: BUABusinessUnitDetail;
  canAdmin: boolean;
  onSaved: () => Promise<void>;
}

export function LedgerAssignmentsTab({ bu, canAdmin, onSaved }: Props) {
  const navigate = useNavigate();
  const [data, setData] = useState<LedgerAssignmentsResponse | null>(null);
  const [primary, setPrimary] = useState("");
  const [purchase, setPurchase] = useState("");
  const [revenue, setRevenue] = useState("");
  const [comment, setComment] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<{
    open: boolean;
    tone: "success" | "error";
    title: string;
    message: string;
  }>({ open: false, tone: "success", title: "", message: "" });

  const loadAssignments = useCallback(async () => {
    setLoading(true);
    try {
      const resp = await ledgerAPI.getAssignments(bu.id);
      setData(resp.data);
      setPrimary(resp.data.primary_budget_ledger || "");
      setPurchase(resp.data.purchase_commitment_ledger || "");
      setRevenue(resp.data.expected_revenue_ledger || "");
    } catch (err) {
      setNotice({
        open: true,
        tone: "error",
        title: "Failed to Load Ledger Assignments",
        message: extractApiError(err, "Unable to inspect business unit ledger assignments."),
      });
    } finally {
      setLoading(false);
    }
  }, [bu.id]);

  useEffect(() => {
    void loadAssignments();
  }, [loadAssignments]);

  const activeLedgers = (data?.eligible_budget_ledgers || []).filter((l) => l.status === "ACTIVE");
  const ledgerOptions = [
    { value: "", label: "Not Assigned" },
    ...activeLedgers.map((l) => ({
      value: l.ledger_code,
      label: `Ledger ${l.ledger_code} — ${l.label_name || l.ledger_name}`,
    })),
  ];

  const handleSave = async () => {
    setSaving(true);
    try {
      const resp = await ledgerAPI.saveAssignments(bu.id, {
        primary_budget_ledger: primary,
        purchase_commitment_ledger: purchase,
        expected_revenue_ledger: revenue,
        comment: comment.trim() || "Updated Business Unit Ledger Assignments",
      });
      setData(resp.data);
      setComment("");
      await onSaved();
      setNotice({
        open: true,
        tone: "success",
        title: "Ledger Assignments Saved",
        message: `Updated budget ledger assignments for Business Unit ${bu.code}.`,
      });
    } catch (err) {
      setNotice({
        open: true,
        tone: "error",
        title: "Ledger Assignment Blocked",
        message: extractApiError(err, "Failed to update budget ledger assignments."),
      });
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return <div className="p-6 text-xs text-[#5F6368]">Loading Ledger Assignments...</div>;
  }

  const slotWarnings = [
    data?.slot_details.primary_budget.warning,
    data?.slot_details.purchase_commitment.warning,
    data?.slot_details.expected_revenue.warning,
  ].filter(Boolean) as string[];

  return (
    <div className="space-y-5 p-6 text-xs text-[#1F1F1F]">
      <NoticeModal
        open={notice.open}
        tone={notice.tone}
        title={notice.title}
        message={notice.message}
        onClose={() => setNotice((prev) => ({ ...prev, open: false }))}
      />

      <div className="flex flex-wrap items-center justify-between gap-3 border border-[#C8CDD2] bg-[#F8FAFC] p-4">
        <div>
          <h3 className="text-sm font-semibold">Business Unit Ledger Assignments (LGA)</h3>
          <p className="mt-0.5 text-[#5F6368]">
            Assign active Budget Ledgers (<strong>B–K</strong>) from{" "}
            <button
              type="button"
              onClick={() => navigate(`/gl/setup/ledger-books?business_unit_id=${bu.id}`)}
              className="inline-flex items-center gap-0.5 font-semibold text-[#287EAD] hover:underline"
            >
              <span>General Ledger &gt; Setup &gt; Ledger Books (LGB)</span>
              <ArrowUpRight className="h-3 w-3" />
            </button>
            . Ledger A (Actual) cannot be selected as a budget ledger.
          </p>
        </div>
        <div className="text-[#5F6368]">
          Active Budget Ledgers in {bu.code}: <strong>{activeLedgers.length}</strong>
        </div>
      </div>

      {slotWarnings.length > 0 && (
        <div className="space-y-1 border border-red-300 bg-red-50 p-3 text-red-800">
          <div className="flex items-center gap-1.5 font-semibold">
            <AlertTriangle className="h-4 w-4" />
            <span>Affected Ledger Assignment Warning</span>
          </div>
          {slotWarnings.map((w, i) => (
            <p key={i} className="pl-5 text-[11px]">{w}</p>
          ))}
        </div>
      )}

      {activeLedgers.length === 0 && (
        <div className="border border-amber-300 bg-amber-50 p-3 text-amber-900">
          This Business Unit currently has only <strong>Ledger A (Actual)</strong>. Create optional Budget Ledgers
          (B–K) in <strong>General Ledger &gt; Setup &gt; Ledger Books</strong> before assigning budget roles.
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 border border-[#C8CDD2] bg-white p-4 md:grid-cols-3">
        <div>
          <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
            Primary Budget Ledger (B–K)
          </label>
          <CustomListbox
            ariaLabel="Primary Budget Ledger Assignment"
            disabled={!canAdmin}
            value={primary}
            options={ledgerOptions}
            onChange={setPrimary}
          />
          <p className="mt-1 text-[11px] text-[#5F6368]">
            Used for budget checking and over-expenditure controls.
          </p>
        </div>

        <div>
          <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
            Purchase Commitment Ledger (≠ Primary)
          </label>
          <CustomListbox
            ariaLabel="Purchase Commitment Ledger Assignment"
            disabled={!canAdmin}
            value={purchase}
            options={ledgerOptions}
            onChange={setPurchase}
          />
          <p className="mt-1 text-[11px] text-[#5F6368]">
            Must differ from Primary Budget Ledger.
          </p>
        </div>

        <div>
          <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
            Expected Revenue Ledger (≠ Primary)
          </label>
          <CustomListbox
            ariaLabel="Expected Revenue Ledger Assignment"
            disabled={!canAdmin}
            value={revenue}
            options={ledgerOptions}
            onChange={setRevenue}
          />
          <p className="mt-1 text-[11px] text-[#5F6368]">
            Must differ from Primary Budget Ledger.
          </p>
        </div>
      </div>

      {canAdmin && (
        <div className="flex flex-wrap items-center justify-between gap-3 border border-[#C8CDD2] bg-[#F8FAFC] px-4 py-3">
          <input
            type="text"
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="Audit comment for ledger assignment update..."
            className="min-w-[240px] flex-1 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs focus:border-[#287EAD] focus:outline-none"
          />
          <button
            type="button"
            disabled={saving}
            onClick={() => void handleSave()}
            className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" />
            <span>{saving ? "Saving..." : "Save Ledger Assignments"}</span>
          </button>
        </div>
      )}
    </div>
  );
}
