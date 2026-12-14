import { useState, type FormEvent } from "react";
import { AlertTriangle, X } from "lucide-react";
import { clsx } from "../ui/clsx";
import { buaAPI, type BUAGroupNode, type BUAGroupType } from "../../services/api";
import { extractApiError } from "../../lib/buaValidation";

interface GroupFormModalProps {
  organizationId: string;
  domainName: string;
  group?: BUAGroupNode | null;
  onClose: () => void;
  onSaved: (message: string) => void;
}

const GROUP_TYPE_OPTIONS: { value: BUAGroupType; label: string; desc: string }[] = [
  {
    value: "LIVE",
    label: "Live",
    desc: "Active business units used for normal financial and operational ERP modules.",
  },
  {
    value: "STORE",
    label: "Store",
    desc: "Copied or restored business units; allows duplicate Live codes and is blocked from operational modules.",
  },
  {
    value: "PACKED_STORE",
    label: "Packed Store",
    desc: "Store environment that also retains a Domain reference-data snapshot for transfer/templates.",
  },
];

export function GroupFormModal({
  organizationId,
  domainName,
  group,
  onClose,
  onSaved,
}: GroupFormModalProps) {
  const isEdit = Boolean(group);
  const [code, setCode] = useState(group?.code || "");
  const [name, setName] = useState(group?.name || "");
  const [groupType, setGroupType] = useState<BUAGroupType>(group?.group_type || "LIVE");
  const [languageDesc, setLanguageDesc] = useState(group?.language_description || "English");
  const [sscActive, setSscActive] = useState(group?.ssc_active ?? false);
  const [comment, setComment] = useState("");
  const [confirmRequired, setConfirmRequired] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    const trimmedName = name.trim();
    if (!trimmedName) {
      setError("Group Name is required.");
      return;
    }

    if (isEdit && group) {
      const nameChanged = trimmedName !== group.name;
      const typeChanged = groupType !== group.group_type;
      const otherChanged =
        typeChanged ||
        (languageDesc.trim() || "English") !== group.language_description ||
        sscActive !== group.ssc_active;

      if (!nameChanged && !otherChanged) {
        onClose();
        return;
      }

      if ((nameChanged || typeChanged) && !confirmRequired) {
        setConfirmRequired(true);
        return;
      }

      setSaving(true);
      try {
        if (nameChanged && !otherChanged) {
          await buaAPI.renameGroup(group.id, {
            new_name: trimmedName,
            comment: comment.trim(),
          });
        } else {
          await buaAPI.amendGroup(group.id, {
            name: trimmedName,
            group_type: groupType,
            language_description: languageDesc.trim() || "English",
            ssc_active: sscActive,
            comment: comment.trim(),
          });
        }
        onSaved(`Amended Business Unit Group '${trimmedName}'.`);
      } catch (err: any) {
        setError(extractApiError(err, "Failed to amend Business Unit Group."));
        setConfirmRequired(false);
      } finally {
        setSaving(false);
      }
      return;
    }

    setSaving(true);
    try {
      await buaAPI.createGroup({
        organization_id: organizationId,
        code: code.trim().toUpperCase(),
        name: trimmedName,
        group_type: groupType,
        language_description: languageDesc.trim() || "English",
        ssc_active: sscActive,
        comment: comment.trim(),
      });
      onSaved(`Created ${groupType.replace("_", " ")} group '${trimmedName}'.`);
    } catch (err: any) {
      setError(extractApiError(err, "Failed to save Business Unit Group."));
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
              {domainName}
            </span>
            <h3 className="text-base font-bold text-[#182332]">
              {isEdit ? `Amend Group — ${group?.code}` : "Create Business Unit Group"}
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
          {error && (
            <div className="flex items-start gap-2 border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
                Group Code *
              </span>
              <input
                required
                disabled={isEdit}
                maxLength={20}
                value={code}
                onChange={(e) => setCode(e.target.value.toUpperCase())}
                placeholder="e.g. LIVE-CORE"
                className="w-full border border-[#C8CDD2] px-3 py-2 font-mono text-sm uppercase outline-none focus:border-[#287EAD] disabled:bg-slate-100 disabled:text-slate-500"
              />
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
              Group Name *
            </span>
            <input
              required
              maxLength={150}
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                setConfirmRequired(false);
              }}
              placeholder="e.g. Core Live Operations"
              className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            />
          </label>

          <div className="space-y-1.5">
            <span className="block text-xs font-semibold uppercase tracking-wide text-slate-600">
              Group Type *
            </span>
            {GROUP_TYPE_OPTIONS.map((opt) => (
              <label
                key={opt.value}
                className={clsx(
                  "flex cursor-pointer items-start gap-2.5 border p-2.5 text-xs transition-colors",
                  groupType === opt.value
                    ? "border-[#287EAD] bg-[#EEF6FC]"
                    : "border-[#C8CDD2] bg-white hover:bg-slate-50",
                )}
              >
                <input
                  type="radio"
                  name="group_type"
                  value={opt.value}
                  checked={groupType === opt.value}
                  onChange={() => {
                    setGroupType(opt.value);
                    setConfirmRequired(false);
                  }}
                  className="mt-0.5"
                />
                <div>
                  <span className="block font-semibold text-[#182332]">{opt.label}</span>
                  <span className="text-slate-600">{opt.desc}</span>
                </div>
              </label>
            ))}
          </div>

          <label className="flex items-center gap-2 text-xs text-[#182332]">
            <input
              type="checkbox"
              checked={sscActive}
              onChange={(e) => setSscActive(e.target.checked)}
            />
            <span>Enable SSC configuration flag (connectivity verified separately)</span>
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Audit Comment
            </span>
            <input
              maxLength={255}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              placeholder="Reason for group creation or amendment"
              className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
            />
          </label>

          {confirmRequired && group && (
            <div className="border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              <strong>Confirm Group Amendment:</strong> Primary identifier and code{" "}
              <code className="font-mono">{group.code}</code> remain unchanged, and all{" "}
              <strong>{group.business_unit_count}</strong> attached business unit(s) stay linked.
              {groupType !== group.group_type && (
                <span>
                  {" "}Changing group type to <strong>{groupType}</strong> updates operational module isolation for attached units.
                </span>
              )}
            </div>
          )}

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
              disabled={saving}
              className="bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
            >
              {saving
                ? "Saving..."
                : isEdit
                ? confirmRequired
                  ? "Confirm & Save Group"
                  : "Save Amendments"
                : "Create Group"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
