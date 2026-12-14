import { useState, type FormEvent } from "react";
import { AlertTriangle, CheckCircle2, X } from "lucide-react";
import { buaAPI, type BUAGroupNode } from "../../services/api";
import { extractApiError } from "../../lib/buaValidation";

interface Props {
  group: BUAGroupNode;
  onClose: () => void;
  onRenamed: (msg: string) => void;
}

export function GroupRenameModal({ group, onClose, onRenamed }: Props) {
  const [newName, setNewName] = useState(group.name);
  const [comment, setComment] = useState("");
  const [step, setStep] = useState<"edit" | "confirm">("edit");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const trimmed = newName.trim();

  const handleProceed = (e: FormEvent) => {
    e.preventDefault();
    setError("");
    if (!trimmed) {
      setError("New Business Unit Group Name is required.");
      return;
    }
    if (trimmed === group.name) {
      setError("Enter a different Business Unit Group Name before proceeding.");
      return;
    }
    setStep("confirm");
  };

  const handleConfirmSave = async () => {
    setSubmitting(true);
    setError("");
    try {
      const { data } = await buaAPI.renameGroup(group.id, {
        new_name: trimmed,
        comment: comment.trim(),
      });
      onRenamed(`Renamed group ${data.code} from "${group.name}" to "${data.name}".`);
    } catch (err: any) {
      setError(extractApiError(err, "Failed to rename Business Unit Group."));
      setStep("edit");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
      <div className="w-full max-w-md border border-[#C8CDD2] bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3.5">
          <div>
            <h3 className="text-sm font-semibold text-[#1F1F1F]">Amend Group Name</h3>
            <p className="text-xs text-[#5F6368]">
              Group Code: <strong className="font-mono">{group.code}</strong> ({group.group_type_display})
            </p>
          </div>
          <button type="button" onClick={onClose} className="text-[#5F6368] hover:text-[#1F1F1F]">
            <X className="h-4 w-4" />
          </button>
        </div>

        {step === "edit" ? (
          <form onSubmit={handleProceed} className="space-y-4 p-5 text-sm">
            {error && <p className="text-xs font-medium text-red-700">{error}</p>}

            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                Current Business Unit Group Name
              </span>
              <input
                disabled
                value={group.name}
                className="w-full border border-[#C8CDD2] bg-[#F6F8FC] px-3 py-2 text-sm text-[#5F6368]"
              />
            </label>

            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                New Business Unit Group Name *
              </span>
              <input
                required
                autoFocus
                maxLength={150}
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="Enter new group name"
                className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
              />
            </label>

            <label className="block text-xs">
              <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                Audit Comment
              </span>
              <input
                maxLength={255}
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                placeholder="Reason for group rename"
                className="w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]"
              />
            </label>

            <div className="flex justify-end gap-2 border-t border-[#E3E8EF] pt-3">
              <button
                type="button"
                onClick={onClose}
                className="border border-[#C8CDD2] bg-white px-4 py-1.5 text-xs font-medium text-[#444746] hover:bg-[#F6F8FC]"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92]"
              >
                Review Rename
              </button>
            </div>
          </form>
        ) : (
          <div className="space-y-4 p-5 text-xs text-[#1F1F1F]">
            <div className="flex items-start gap-2.5 border border-amber-300 bg-amber-50 p-3 text-amber-900">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <div className="space-y-1">
                <p className="font-semibold">Confirm Business Unit Group Rename</p>
                <p>
                  Renaming <strong>{group.name}</strong> to <strong>{trimmed}</strong> updates only
                  the group label.
                </p>
              </div>
            </div>

            <ul className="space-y-1.5 text-[#444746]">
              <li className="flex items-center gap-1.5">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-700" />
                Group primary identifier and code (<strong className="font-mono">{group.code}</strong>) stay unchanged.
              </li>
              <li className="flex items-center gap-1.5">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-700" />
                All <strong>{group.business_unit_count}</strong> attached business unit(s) remain linked.
              </li>
              <li className="flex items-center gap-1.5">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-700" />
                Previous and new group names will be permanently recorded in BUA Audit History.
              </li>
            </ul>

            <div className="flex justify-end gap-2 border-t border-[#E3E8EF] pt-3">
              <button
                type="button"
                disabled={submitting}
                onClick={() => setStep("edit")}
                className="border border-[#C8CDD2] bg-white px-4 py-1.5 text-xs font-medium text-[#444746] hover:bg-[#F6F8FC]"
              >
                Back
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={() => void handleConfirmSave()}
                className="bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
              >
                {submitting ? "Renaming..." : "Confirm Group Rename"}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
