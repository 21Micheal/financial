import { useEffect, useState } from "react";
import { AlertTriangle, ArrowRightLeft, CheckCircle2, X } from "lucide-react";
import CustomListbox from "../ui/CustomListbox";
import {
  buaAPI,
  type BUABusinessUnitNode,
  type BUAGroupNode,
  type BUAMoveValidationResult,
} from "../../services/api";
import { extractApiError } from "../../lib/buaValidation";

interface Props {
  unit: BUABusinessUnitNode;
  groups: BUAGroupNode[];
  onClose: () => void;
  onMoved: (msg: string) => void;
}

export function BusinessUnitMoveModal({ unit, groups, onClose, onMoved }: Props) {
  const destinationOptions = groups.filter((g) => g.id !== unit.group_id);
  const [destGroupId, setDestGroupId] = useState(destinationOptions[0]?.id || "");
  const [validation, setValidation] = useState<BUAMoveValidationResult | null>(null);
  const [validating, setValidating] = useState(false);
  const [step, setStep] = useState<"select" | "confirm">("select");
  const [comment, setComment] = useState("");
  const [moving, setMoving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    const runValidation = async () => {
      setValidating(true);
      setError("");
      try {
        const { data } = await buaAPI.validateMoveBu(unit.id, destGroupId || undefined);
        if (!cancelled) setValidation(data);
      } catch (err: any) {
        if (!cancelled) setError(extractApiError(err, "Failed to validate Business Unit move."));
      } finally {
        if (!cancelled) setValidating(false);
      }
    };
    void runValidation();
    return () => {
      cancelled = true;
    };
  }, [unit.id, destGroupId]);

  const handleConfirmMove = async () => {
    if (!destGroupId) return;
    setMoving(true);
    setError("");
    try {
      const { data } = await buaAPI.moveBu(unit.id, {
        destination_group_id: destGroupId,
        comment: comment.trim(),
      });
      onMoved(
        `Moved ${data.business_unit.code} (${data.business_unit.name}) to ${data.business_unit.business_unit_group} (status: Offline).`,
      );
    } catch (err: any) {
      setError(extractApiError(err, "Failed to move Business Unit."));
      setStep("select");
    } finally {
      setMoving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
      <div className="w-full max-w-lg border border-[#C8CDD2] bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3.5">
          <div className="flex items-center gap-2">
            <ArrowRightLeft className="h-4 w-4 text-[#287EAD]" />
            <div>
              <h3 className="text-sm font-semibold text-[#1F1F1F]">
                Move Business Unit — {unit.code} ({unit.name})
              </h3>
              <p className="text-xs text-[#5F6368]">
                Current Group: <strong>{unit.business_unit_group}</strong> ({unit.group_type_display})
              </p>
            </div>
          </div>
          <button type="button" onClick={onClose} className="text-[#5F6368] hover:text-[#1F1F1F]">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-4 p-5 text-xs">
          {error && <p className="font-semibold text-red-700">{error}</p>}

          {step === "select" ? (
            <>
              <div>
                <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                  Destination Business Unit Group *
                </span>
                {destinationOptions.length === 0 ? (
                  <p className="border border-amber-300 bg-amber-50 p-3 text-amber-900">
                    No other Business Unit Groups exist in this Domain. Create another group first.
                  </p>
                ) : (
                  <CustomListbox
                    ariaLabel="Destination Business Unit Group"
                    className="w-full"
                    value={destGroupId}
                    onChange={(val) => setDestGroupId(val)}
                    options={destinationOptions.map((g) => ({
                      value: g.id,
                      label: `${g.name} (${g.group_type_display} • ${g.business_unit_count}/${g.max_business_units})`,
                    }))}
                  />
                )}
              </div>

              {validating ? (
                <p className="text-[#5F6368]">Running pre-move validation checks...</p>
              ) : validation ? (
                <div className="space-y-2.5">
                  {validation.blocking_reasons.length > 0 && (
                    <div className="space-y-1 border border-red-200 bg-red-50 p-3 text-red-900">
                      <div className="flex items-center gap-1.5 font-semibold">
                        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                        Move Blocked — Preconditions Not Met
                      </div>
                      <ul className="list-disc pl-5">
                        {validation.blocking_reasons.map((r) => (
                          <li key={r}>{r}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {validation.warnings.length > 0 && (
                    <div className="space-y-1 border border-amber-300 bg-amber-50 p-3 text-amber-900">
                      <div className="font-semibold">Destination Impact &amp; Consequences</div>
                      <ul className="list-disc pl-5">
                        {validation.warnings.map((w) => (
                          <li key={w}>{w}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {validation.eligible && (
                    <div className="flex items-center gap-1.5 font-medium text-emerald-700">
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Preconditions met (Offline, 0 active sessions, Synchronized, Lock-free, Capacity OK).
                    </div>
                  )}
                </div>
              ) : null}

              <label className="block">
                <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                  Audit Comment
                </span>
                <input
                  maxLength={255}
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                  placeholder="Reason for moving Business Unit"
                  className="w-full border border-[#C8CDD2] px-3 py-1.5 text-sm outline-none focus:border-[#287EAD]"
                />
              </label>

              <div className="flex justify-end gap-2 border-t border-[#E3E8EF] pt-3">
                <button
                  type="button"
                  onClick={onClose}
                  className="border border-[#C8CDD2] bg-white px-4 py-1.5 font-medium text-[#444746] hover:bg-[#F6F8FC]"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={!validation?.eligible || !destGroupId}
                  onClick={() => setStep("confirm")}
                  className="bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                >
                  Review Move Summary
                </button>
              </div>
            </>
          ) : (
            <>
              <div className="space-y-2 border border-[#C8CDD2] bg-[#FAFBFD] p-3">
                <div className="font-semibold text-[#1F1F1F]">Confirm Business Unit Move</div>
                <div className="grid grid-cols-2 gap-2 text-[#444746]">
                  <div>
                    <span className="block text-[10px] uppercase text-[#5F6368]">Source Group</span>
                    <strong>{validation?.source_group.name}</strong> ({validation?.source_group.group_type_display})
                  </div>
                  <div>
                    <span className="block text-[10px] uppercase text-[#5F6368]">Destination Group</span>
                    <strong>{validation?.destination_group?.name}</strong> ({validation?.destination_group?.group_type_display})
                  </div>
                </div>
                <p className="pt-1 text-[#5F6368]">
                  Business Unit <strong>{unit.code}</strong> identity and financial history remain intact;
                  connection status remains <strong>Offline</strong> after the move.
                </p>
              </div>

              <div className="flex justify-end gap-2 border-t border-[#E3E8EF] pt-3">
                <button
                  type="button"
                  disabled={moving}
                  onClick={() => setStep("select")}
                  className="border border-[#C8CDD2] bg-white px-4 py-1.5 font-medium text-[#444746] hover:bg-[#F6F8FC]"
                >
                  Back
                </button>
                <button
                  type="button"
                  disabled={moving}
                  onClick={() => void handleConfirmMove()}
                  className="bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                >
                  {moving ? "Moving..." : "Confirm & Move Business Unit"}
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
