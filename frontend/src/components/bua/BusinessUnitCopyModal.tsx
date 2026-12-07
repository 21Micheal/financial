import { useState, type FormEvent } from "react";
import { AlertTriangle, X } from "lucide-react";
import {
  buaAPI,
  type BUABusinessUnitDetail,
  type BUABusinessUnitNode,
  type BUAGroupNode,
} from "../../services/api";
import { extractApiError, normalizeBUCode, validateBUCode } from "../../lib/buaValidation";

interface BusinessUnitCopyModalProps {
  units: BUABusinessUnitNode[];
  groups: BUAGroupNode[];
  initialSourceUnitId?: string;
  onClose: () => void;
  onCopied: (bu: BUABusinessUnitDetail) => void;
}

export function BusinessUnitCopyModal({
  units,
  groups,
  initialSourceUnitId,
  onClose,
  onCopied,
}: BusinessUnitCopyModalProps) {
  const initialSource = units.find((u) => u.id === initialSourceUnitId) || units[0];
  const defaultDestGroup =
    groups.find((g) => g.group_type === "STORE" && g.business_unit_count < g.max_business_units) ||
    groups.find((g) => g.business_unit_count < g.max_business_units) ||
    groups[0];

  const [sourceBuId, setSourceBuId] = useState(initialSource?.id || "");
  const [destGroupId, setDestGroupId] = useState(defaultDestGroup?.id || "");
  const [newCode, setNewCode] = useState(
    defaultDestGroup?.group_type !== "LIVE" && initialSource ? initialSource.code : "",
  );
  const [newName, setNewName] = useState(initialSource ? `${initialSource.name} (Copy)` : "");
  const [newDescription, setNewDescription] = useState(
    initialSource ? `Copy of ${initialSource.code} — ${initialSource.name}` : "",
  );
  const [copyConfig, setCopyConfig] = useState(true);
  const [copyTxData, setCopyTxData] = useState(false);
  const [comment, setComment] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const destGroup = groups.find((g) => g.id === destGroupId);
  const codeError = newCode ? validateBUCode(newCode) : null;
  const destFull = destGroup != null && destGroup.business_unit_count >= destGroup.max_business_units;

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const errCode = validateBUCode(newCode);
    if (errCode) {
      setError(errCode);
      return;
    }
    setSaving(true);
    setError("");
    try {
      const { data } = await buaAPI.copyBusinessUnit({
        source_business_unit_id: sourceBuId,
        destination_group_id: destGroupId,
        new_code: normalizeBUCode(newCode),
        new_name: newName.trim() || newDescription.trim(),
        new_description: newDescription.trim() || newName.trim(),
        copy_configuration: copyConfig,
        copy_transaction_data: copyTxData,
        comment: comment.trim(),
      });
      onCopied(data);
    } catch (err: any) {
      setError(extractApiError(err, "Failed to copy Business Unit."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
      <div className="w-full max-w-xl border border-[#C8CDD2] bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F7F8] px-5 py-3.5">
          <div>
            <span className="block text-[10px] font-bold uppercase tracking-wider text-[#287EAD]">
              CONTROLLED COPY WORKFLOW
            </span>
            <h3 className="text-base font-bold text-[#182332]">Copy Business Unit</h3>
          </div>
          <button type="button" onClick={onClose} className="text-slate-500 hover:text-slate-800">
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-5">
          {error && (
            <div className="flex items-start gap-2 border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                Source Business Unit *
              </span>
              <select
                required
                value={sourceBuId}
                onChange={(e) => setSourceBuId(e.target.value)}
                className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
              >
                {units.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.code} — {u.name} ({u.group_type_display})
                  </option>
                ))}
              </select>
            </label>

            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                Destination Group *
              </span>
              <select
                required
                value={destGroupId}
                onChange={(e) => setDestGroupId(e.target.value)}
                className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
              >
                {groups.map((g) => {
                  const full = g.business_unit_count >= g.max_business_units;
                  return (
                    <option key={g.id} value={g.id} disabled={full}>
                      {g.name} ({g.group_type_display}) — {g.business_unit_count}/{g.max_business_units}
                      {full ? " [FULL]" : ""}
                    </option>
                  );
                })}
              </select>
            </label>
          </div>

          {destGroup && destGroup.group_type !== "LIVE" && (
            <div className="border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              Destination is a <strong>{destGroup.group_type_display}</strong> environment: you may
              reuse an existing Live Business Unit code, and the copy remains isolated from
              operational ERP modules.
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-3">
            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                New BU Code *
              </span>
              <input
                required
                maxLength={3}
                value={newCode}
                onChange={(e) => setNewCode(e.target.value.toUpperCase())}
                placeholder="e.g. FIN"
                className="w-full border border-[#C8CDD2] px-3 py-2 font-mono text-sm uppercase outline-none focus:border-[#287EAD]"
              />
              {codeError && <span className="mt-0.5 block text-[11px] text-red-600">{codeError}</span>}
            </label>

            <label className="block text-xs sm:col-span-2">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                New BU Name *
              </span>
              <input
                required
                maxLength={150}
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
              />
            </label>
          </div>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              New Description
            </span>
            <input
              value={newDescription}
              onChange={(e) => setNewDescription(e.target.value)}
              className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            />
          </label>

          <div className="space-y-2 border border-[#C8CDD2] bg-slate-50 p-3 text-xs">
            <span className="block font-bold uppercase tracking-wider text-slate-600">
              Copy Scope Options
            </span>
            <label className="flex items-start gap-2">
              <input
                type="checkbox"
                checked={copyConfig}
                onChange={(e) => setCopyConfig(e.target.checked)}
                className="mt-0.5"
              />
              <span>
                <strong>Copy Configuration</strong> — language, SSC configuration, and Data Access
                assignment (without copying posted ledger activity).
              </span>
            </label>
            <label className="flex items-start gap-2">
              <input
                type="checkbox"
                checked={copyTxData}
                onChange={(e) => setCopyTxData(e.target.checked)}
                className="mt-0.5"
              />
              <span>
                <strong>Copy Transaction Data</strong> — include historical transaction markers /
                records from the source business unit.
              </span>
            </label>
          </div>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Audit Comment
            </span>
            <input
              maxLength={255}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              placeholder="Purpose of business unit copy"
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
              disabled={saving || Boolean(codeError) || destFull || !sourceBuId || !destGroupId}
              className="bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
            >
              {saving ? "Copying..." : "Execute Copy"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
