import { useState, type FormEvent } from "react";
import { AlertTriangle, X } from "lucide-react";
import { buaAPI, type BUABusinessUnitDetail, type BUAGroupNode } from "../../services/api";
import { extractApiError, normalizeBUCode, validateBUCode } from "../../lib/buaValidation";

interface BusinessUnitCreateModalProps {
  groups: BUAGroupNode[];
  initialGroupId?: string;
  onClose: () => void;
  onCreated: (bu: BUABusinessUnitDetail) => void;
}

export function BusinessUnitCreateModal({
  groups,
  initialGroupId,
  onClose,
  onCreated,
}: BusinessUnitCreateModalProps) {
  const defaultGroup =
    groups.find((g) => g.id === initialGroupId) ||
    groups.find((g) => g.business_unit_count < g.max_business_units) ||
    groups[0];

  const [groupId, setGroupId] = useState(defaultGroup?.id || "");
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [languageDesc, setLanguageDesc] = useState("English");
  const [sscActive, setSscActive] = useState(false);
  const [comment, setComment] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const selectedGroup = groups.find((g) => g.id === groupId);
  const codeError = code ? validateBUCode(code) : null;
  const groupAtLimit =
    selectedGroup != null && selectedGroup.business_unit_count >= selectedGroup.max_business_units;

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const validationErr = validateBUCode(code);
    if (validationErr) {
      setError(validationErr);
      return;
    }
    if (groupAtLimit) {
      setError("Selected Business Unit Group has reached the 100-business-unit limit.");
      return;
    }

    setSaving(true);
    setError("");
    try {
      const { data } = await buaAPI.createBusinessUnit({
        group_id: groupId,
        code: normalizeBUCode(code),
        name: name.trim() || description.trim(),
        description: description.trim() || name.trim(),
        language_description: languageDesc.trim() || "English",
        ssc_active: sscActive,
        comment: comment.trim(),
      });
      onCreated(data);
    } catch (err: any) {
      setError(extractApiError(err, "Failed to create Business Unit."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
      <div className="w-full max-w-lg border border-[#C8CDD2] bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F7F8] px-5 py-3.5">
          <div>
            <span className="block text-[10px] font-bold uppercase tracking-wider text-[#287EAD]">
              INITIAL CREATION → BUSINESS UNIT SETUP
            </span>
            <h3 className="text-base font-bold text-[#182332]">Create Business Unit</h3>
          </div>
          <button type="button" onClick={onClose} className="text-slate-500 hover:text-slate-800">
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-5">
          <div className="border border-[#9ECAE8] bg-[#EEF6FC] px-3 py-2 text-xs text-[#0B3B60]">
            New business units start in <strong>Draft</strong> setup readiness and{" "}
            <strong>Offline</strong> connection status, then proceed to Business Unit Setup.
          </div>

          {error && (
            <div className="flex items-start gap-2 border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Business Unit Group *
            </span>
            <select
              required
              value={groupId}
              onChange={(e) => setGroupId(e.target.value)}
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

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                Business Unit Code *
              </span>
              <input
                required
                maxLength={3}
                value={code}
                onChange={(e) => setCode(e.target.value.toUpperCase())}
                placeholder="e.g. FIN"
                className="w-full border border-[#C8CDD2] px-3 py-2 font-mono text-sm uppercase outline-none focus:border-[#287EAD]"
              />
              <span className="mt-1 block text-[11px] text-slate-500">
                3 chars, starts with A–Z, ZZZ reserved.
              </span>
              {codeError && <span className="mt-0.5 block text-[11px] text-red-600">{codeError}</span>}
            </label>

            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                Language
              </span>
              <input
                value={languageDesc}
                onChange={(e) => setLanguageDesc(e.target.value)}
                className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
              />
            </label>
          </div>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Business Unit Name *
            </span>
            <input
              required
              maxLength={150}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Regional Finance Entity"
              className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            />
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Business Unit Description *
            </span>
            <textarea
              required
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Operating entity description and purpose"
              className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            />
          </label>

          <label className="flex items-center gap-2 text-xs text-[#182332]">
            <input
              type="checkbox"
              checked={sscActive}
              onChange={(e) => setSscActive(e.target.checked)}
            />
            <span>SSC Active (configuration flag)</span>
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Audit Comment
            </span>
            <input
              maxLength={255}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              placeholder="Reason for creating business unit"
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
              disabled={saving || Boolean(codeError) || groupAtLimit || !groupId}
              className="bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
            >
              {saving ? "Creating..." : "Create & Open Setup →"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
