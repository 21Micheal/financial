import { useState } from "react";
import { Lock, Plus, ShieldCheck, Trash2, Unlock, UserPlus } from "lucide-react";
import CustomListbox from "../ui/CustomListbox";
import { extractApiError } from "../../lib/buaValidation";
import {
  buaAPI,
  type BUABusinessUnitDetail,
  type BUADataAccessContext,
  type BUADataAccessGroup,
} from "../../services/api";

interface DataAccessTabProps {
  bu: BUABusinessUnitDetail;
  dataAccess: BUADataAccessContext;
  canAdmin: boolean;
  onRefreshSetup: () => Promise<void>;
  onUpdateDataAccess: (next: BUADataAccessContext) => void;
  onToast: (message: string, type: "success" | "info" | "warning" | "error") => void;
}

const LOCK_TYPE_OPTIONS = [
  { value: "BACKUP", label: "Backup" },
  { value: "RESTORE", label: "Restore" },
  { value: "ARCHIVE", label: "Archive" },
  { value: "COPY", label: "Copy" },
  { value: "PACK", label: "Pack" },
  { value: "SYNCHRONIZE", label: "Synchronize" },
  { value: "SETUP_MIGRATION", label: "Setup Migration" },
];

export function DataAccessTab({
  bu,
  dataAccess,
  canAdmin,
  onRefreshSetup,
  onUpdateDataAccess,
  onToast,
}: DataAccessTabProps) {
  const [selectedDagId, setSelectedDagId] = useState<string>(
    dataAccess.assigned_data_access_group_id || dataAccess.data_access_groups[0]?.id || "",
  );
  const [showCreateDag, setShowCreateDag] = useState(false);
  const [dagCode, setDagCode] = useState("");
  const [dagName, setDagName] = useState("");
  const [dagDesc, setDagDesc] = useState("");

  const [memberUserId, setMemberUserId] = useState("");
  const [grantUserId, setGrantUserId] = useState("");
  const [grantReadOnly, setGrantReadOnly] = useState(false);

  const [lockType, setLockType] = useState("BACKUP");
  const [lockNotes, setLockNotes] = useState("");

  const [checkUserId, setCheckUserId] = useState(dataAccess.organization_users[0]?.id || "");
  const [checkWrite, setCheckWrite] = useState(true);
  const [checkResult, setCheckResult] = useState<{
    allowed: boolean;
    read_only?: boolean;
    reasons?: string[];
    via?: string[];
  } | null>(null);

  const [busy, setBusy] = useState(false);

  const activeDag: BUADataAccessGroup | undefined = dataAccess.data_access_groups.find(
    (d) => d.id === selectedDagId,
  );
  const selectedGrantCandidate = dataAccess.organization_users.find((u) => u.id === grantUserId);
  const grantCandidateIsAuditor = selectedGrantCandidate?.role === "auditor";

  const handleAssignBuDag = async (dagId: string) => {
    setBusy(true);
    try {
      const { data } = await buaAPI.updateBuAccess(bu.id, {
        data_access_group_id: dagId || null,
        comment: dagId ? "Assigned Business Unit Data Access Group" : "Cleared Business Unit Data Access Group",
      });
      onUpdateDataAccess(data);
      if (dagId) setSelectedDagId(dagId);
      await onRefreshSetup();
      onToast(
        dagId
          ? `Assigned Data Access Group to ${bu.code}.`
          : `Cleared Data Access Group restriction from ${bu.code}.`,
        "success",
      );
    } catch (err: any) {
      onToast(extractApiError(err, "Failed to update Data Access Group assignment."), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleCreateDag = async () => {
    if (!dagCode.trim() || !dagName.trim()) return;
    setBusy(true);
    try {
      const { data } = await buaAPI.createDataAccessGroup({
        organization_id: bu.organization_id,
        code: dagCode.trim().toUpperCase(),
        name: dagName.trim(),
        description: dagDesc.trim(),
      });
      setDagCode("");
      setDagName("");
      setDagDesc("");
      setShowCreateDag(false);
      setSelectedDagId(data.id);
      await onRefreshSetup();
      onToast(`Created Data Access Group '${data.code}'.`, "success");
    } catch (err: any) {
      onToast(extractApiError(err, "Failed to create Data Access Group."), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleToggleDagActive = async (dag: BUADataAccessGroup) => {
    setBusy(true);
    try {
      await buaAPI.updateDataAccessGroup(dag.id, { is_active: !dag.is_active });
      await onRefreshSetup();
      onToast(
        `${dag.code} is now ${!dag.is_active ? "Active" : "Inactive"}.`,
        "success",
      );
    } catch (err: any) {
      onToast(extractApiError(err, "Failed to update Data Access Group status."), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleAddDagMember = async () => {
    if (!activeDag || !memberUserId) return;
    setBusy(true);
    try {
      await buaAPI.addDagMember(activeDag.id, { user_id: memberUserId });
      setMemberUserId("");
      await onRefreshSetup();
      onToast(`Added user to Data Access Group '${activeDag.code}'.`, "success");
    } catch (err: any) {
      onToast(extractApiError(err, "Failed to add member."), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleRemoveDagMember = async (dagId: string, userId: string, email: string) => {
    setBusy(true);
    try {
      await buaAPI.removeDagMember(dagId, userId);
      await onRefreshSetup();
      onToast(`Removed ${email} from Data Access Group.`, "info");
    } catch (err: any) {
      onToast(extractApiError(err, "Failed to remove member."), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleGrantDirectUser = async () => {
    if (!grantUserId) return;
    setBusy(true);
    try {
      const { data } = await buaAPI.updateBuAccess(bu.id, {
        user_id: grantUserId,
        read_only: grantCandidateIsAuditor ? true : grantReadOnly,
      });
      onUpdateDataAccess(data);
      setGrantUserId("");
      setGrantReadOnly(false);
      onToast(`Granted direct Business Unit access on ${bu.code}.`, "success");
    } catch (err: any) {
      onToast(extractApiError(err, "Failed to grant user access."), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleRevokeDirectUser = async (userId: string, email: string) => {
    setBusy(true);
    try {
      const { data } = await buaAPI.revokeBuUserAccess(bu.id, userId);
      onUpdateDataAccess(data);
      onToast(`Revoked direct access for ${email} on ${bu.code}.`, "info");
    } catch (err: any) {
      onToast(extractApiError(err, "Failed to revoke direct access."), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleAcquireLock = async () => {
    setBusy(true);
    try {
      await buaAPI.acquireLock(bu.id, { operation_type: lockType, notes: lockNotes.trim() });
      setLockNotes("");
      await onRefreshSetup();
      onToast(`Acquired exclusive ${lockType} lock on ${bu.code}.`, "warning");
    } catch (err: any) {
      onToast(extractApiError(err, "Failed to acquire operation lock."), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleReleaseLock = async (lockId: string) => {
    setBusy(true);
    try {
      await buaAPI.releaseLock(lockId, "Released via Data Access panel");
      await onRefreshSetup();
      onToast(`Released operation lock on ${bu.code}.`, "success");
    } catch (err: any) {
      onToast(extractApiError(err, "Failed to release operation lock."), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleVerifySSC = async () => {
    setBusy(true);
    try {
      const { data } = await buaAPI.controlSSC(bu.id, { action: "check" });
      await onRefreshSetup();
      onToast(`SSC connectivity check result: ${data.ssc_connectivity_display}.`, "info");
    } catch (err: any) {
      onToast(extractApiError(err, "SSC connectivity check failed."), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleCheckAccess = async () => {
    setBusy(true);
    try {
      const { data } = await buaAPI.checkModuleAccess(bu.id, {
        user_id: checkUserId || undefined,
        write: checkWrite,
      });
      setCheckResult(data);
    } catch (err: any) {
      onToast(extractApiError(err, "Failed to evaluate module access."), "error");
    } finally {
      setBusy(false);
    }
  };

  const assignedMembersIds = new Set((activeDag?.members || []).map((m) => m.user_id));

  return (
    <div className="space-y-6 p-6">
      {/* 9.1 Business Unit Data Access Group Assignment & Domain DAG Management */}
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="space-y-4 border border-[#C8CDD2] bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2">
            <div>
              <h3 className="text-sm font-bold text-[#182332]">Business Unit Data Access Group</h3>
              <p className="text-xs text-slate-600">
                Assign a Domain Data Access Group to restrict operational access on {bu.code}.
              </p>
            </div>
            {canAdmin && (
              <button
                type="button"
                onClick={() => setShowCreateDag((v) => !v)}
                className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#287EAD] hover:underline"
              >
                <Plus className="h-3 w-3" />
                Create Data Access Group
              </button>
            )}
          </div>

          <div className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-slate-600">
              Assigned Data Access Group
            </span>
            <CustomListbox
              ariaLabel="Assigned Data Access Group"
              disabled={!canAdmin || busy}
              value={dataAccess.assigned_data_access_group_id || ""}
              onChange={(val) => void handleAssignBuDag(val)}
              options={[
                { value: "", label: "None (Explicit user grants or role-based admin access)" },
                ...dataAccess.data_access_groups.map((dag) => ({
                  value: dag.id,
                  label: `${dag.code} — ${dag.name}${dag.is_active ? "" : " [Inactive]"} (${dag.members.length} members)`,
                })),
              ]}
            />
          </div>

          {showCreateDag && (
            <div className="space-y-2 border border-[#C8CDD2] bg-[#F6F8FC] p-3 text-xs">
              <span className="block font-semibold text-[#287EAD]">New Domain Data Access Group</span>
              <div className="grid gap-2 sm:grid-cols-2">
                <input
                  maxLength={32}
                  placeholder="Code (e.g. DAG-FIN)"
                  value={dagCode}
                  onChange={(e) => setDagCode(e.target.value.toUpperCase())}
                  className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 font-mono uppercase outline-none focus:border-[#287EAD]"
                />
                <input
                  maxLength={150}
                  placeholder="Group Name"
                  value={dagName}
                  onChange={(e) => setDagName(e.target.value)}
                  className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 outline-none focus:border-[#287EAD]"
                />
              </div>
              <input
                placeholder="Description (optional)"
                value={dagDesc}
                onChange={(e) => setDagDesc(e.target.value)}
                className="w-full border border-[#C8CDD2] bg-white px-2.5 py-1.5 outline-none focus:border-[#287EAD]"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowCreateDag(false)}
                  className="border border-[#C8CDD2] bg-white px-3 py-1"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={busy || !dagCode.trim() || !dagName.trim()}
                  onClick={() => void handleCreateDag()}
                  className="bg-[#287EAD] px-3 py-1 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                >
                  Create Group
                </button>
              </div>
            </div>
          )}

          {/* Manage Members of Selected Domain DAG */}
          <div className="border-t border-slate-100 pt-3 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                Inspect / Manage DAG Members
              </span>
              {activeDag && canAdmin && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleToggleDagActive(activeDag)}
                  className={`text-[11px] font-semibold hover:underline ${
                    activeDag.is_active ? "text-emerald-700" : "text-amber-700"
                  }`}
                >
                  {activeDag.is_active ? "Active (Click to Disable)" : "Inactive (Click to Enable)"}
                </button>
              )}
            </div>

            <CustomListbox
              ariaLabel="Inspect Data Access Group"
              value={selectedDagId}
              onChange={setSelectedDagId}
              placeholder="Select a Data Access Group to manage members..."
              options={dataAccess.data_access_groups.map((d) => ({
                value: d.id,
                label: `${d.code} — ${d.name} (${d.members.length} members)`,
              }))}
            />

            {activeDag && (
              <>
                {canAdmin && (
                  <div className="flex gap-2">
                    <CustomListbox
                      ariaLabel="Select member to add"
                      className="flex-1"
                      value={memberUserId}
                      onChange={setMemberUserId}
                      placeholder="Add organization user..."
                      options={dataAccess.organization_users
                        .filter((u) => !assignedMembersIds.has(u.id))
                        .map((u) => ({
                          value: u.id,
                          label: `${u.email} (${u.role})`,
                        }))}
                    />
                    <button
                      type="button"
                      disabled={busy || !memberUserId}
                      onClick={() => void handleAddDagMember()}
                      className="inline-flex items-center gap-1 bg-[#287EAD] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                    >
                      <UserPlus className="h-3.5 w-3.5" />
                      Add
                    </button>
                  </div>
                )}

                {activeDag.members.length === 0 ? (
                  <p className="text-xs text-slate-500">No members in {activeDag.code} yet.</p>
                ) : (
                  <div className="divide-y divide-slate-200 border border-[#C8CDD2]">
                    {activeDag.members.map((m) => (
                      <div key={m.id} className="flex items-center justify-between px-3 py-2 text-xs">
                        <div>
                          <span className="font-medium text-[#182332]">{m.email}</span>
                          <span className="ml-2 text-slate-500">{m.role}</span>
                        </div>
                        {canAdmin && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void handleRemoveDagMember(activeDag.id, m.user_id, m.email)}
                            className="text-red-600 hover:text-red-800"
                            title="Remove member"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </>
            )}
          </div>
        </section>

        {/* 9.2 Per-Business-Unit Direct User Grants */}
        <section className="space-y-4 border border-[#C8CDD2] bg-white p-4">
          <div className="border-b border-slate-200 pb-2">
            <h3 className="text-sm font-bold text-[#182332]">Direct User Authorizations ({bu.code})</h3>
            <p className="text-xs text-slate-600">
              Grant explicit per-Business-Unit access for <code className="font-mono">financial_user</code> or{" "}
              <code className="font-mono">auditor</code> accounts in this organization.
            </p>
          </div>

          {canAdmin && (
            <div className="space-y-2 border border-[#C8CDD2] bg-[#F6F8FC] p-3 text-xs">
              <div className="grid gap-2 sm:grid-cols-[1fr_auto]">
                <CustomListbox
                  ariaLabel="Grant Direct User"
                  value={grantUserId}
                  onChange={setGrantUserId}
                  placeholder="Select organization user..."
                  options={dataAccess.organization_users.map((u) => ({
                    value: u.id,
                    label: `${u.email} (${u.role})`,
                  }))}
                />
                <button
                  type="button"
                  disabled={busy || !grantUserId}
                  onClick={() => void handleGrantDirectUser()}
                  className="bg-[#287EAD] px-3 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                >
                  Grant Access
                </button>
              </div>
              <label className="flex items-center gap-2 text-xs text-[#182332]">
                <input
                  type="checkbox"
                  disabled={grantCandidateIsAuditor}
                  checked={grantCandidateIsAuditor ? true : grantReadOnly}
                  onChange={(e) => setGrantReadOnly(e.target.checked)}
                />
                <span>
                  Read-only access{grantCandidateIsAuditor ? " (mandatory for Auditor role)" : ""}
                </span>
              </label>
            </div>
          )}

          {dataAccess.direct_user_grants.length === 0 ? (
            <p className="text-xs text-slate-500">
              No direct per-user grants configured. Non-admin users rely on Data Access Group membership.
            </p>
          ) : (
            <div className="divide-y divide-slate-200 border border-[#C8CDD2]">
              {dataAccess.direct_user_grants.map((g) => (
                <div key={g.id} className="flex items-center justify-between px-3 py-2 text-xs">
                  <div>
                    <span className="font-medium text-[#182332]">{g.email}</span>
                    <span className="ml-2 text-slate-500">({g.role})</span>
                    <span
                      className={`ml-2 font-semibold ${
                        g.read_only ? "text-amber-700" : "text-emerald-700"
                      }`}
                    >
                      {g.read_only ? "Read-Only" : "Operational"}
                    </span>
                  </div>
                  {canAdmin && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleRevokeDirectUser(g.user_id, g.email)}
                      className="text-red-600 hover:text-red-800"
                      title="Revoke direct grant"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      {/* 9.3 Exclusive Operation Locks & Operational Gate / SSC Diagnostic */}
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="space-y-4 border border-[#C8CDD2] bg-white p-4">
          <div className="border-b border-slate-200 pb-2">
            <h3 className="text-sm font-bold text-[#182332]">Exclusive Operation Locks</h3>
            <p className="text-xs text-slate-600">
              Prevents concurrent Backup, Restore, Archive, Pack, or Synchronization jobs from conflicting or running operational postings.
            </p>
          </div>

          {canAdmin && (
            <div className="grid gap-2 sm:grid-cols-[180px_1fr_auto]">
              <CustomListbox
                ariaLabel="Operation Lock Type"
                value={lockType}
                onChange={setLockType}
                options={LOCK_TYPE_OPTIONS}
              />
              <input
                maxLength={255}
                placeholder="Lock reason / batch reference..."
                value={lockNotes}
                onChange={(e) => setLockNotes(e.target.value)}
                className="border border-[#C8CDD2] px-3 py-1.5 text-xs outline-none focus:border-[#287EAD]"
              />
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleAcquireLock()}
                className="inline-flex items-center gap-1.5 bg-[#287EAD] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
              >
                <Lock className="h-3.5 w-3.5" />
                Lock
              </button>
            </div>
          )}

          {dataAccess.active_locks.length === 0 ? (
            <p className="text-xs text-emerald-700 font-medium">
              No active exclusive operation locks on {bu.code}.
            </p>
          ) : (
            <div className="divide-y divide-slate-200 border border-amber-300 bg-amber-50/40">
              {dataAccess.active_locks.map((lk) => (
                <div key={lk.id} className="flex items-center justify-between gap-2 px-3 py-2.5 text-xs">
                  <div>
                    <span className="font-semibold text-amber-800">{lk.operation_type_display}</span>
                    <span className="ml-2 text-slate-600">by {lk.locked_by_email}</span>
                    {lk.notes && <p className="text-[11px] text-slate-600">{lk.notes}</p>}
                  </div>
                  {canAdmin && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleReleaseLock(lk.id)}
                      className="inline-flex items-center gap-1 border border-[#C8CDD2] bg-white px-2.5 py-1 text-xs font-medium text-[#182332] hover:bg-slate-50"
                    >
                      <Unlock className="h-3 w-3" />
                      Release
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="space-y-4 border border-[#C8CDD2] bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2">
            <div>
              <h3 className="text-sm font-bold text-[#182332]">Module Entry Guard &amp; SSC Control</h3>
              <p className="text-xs text-slate-600">
                Verify runtime ERP module entry (<code className="font-mono">LIVE + ONLINE + READY + Lock-free</code>) and SSC connectivity.
              </p>
            </div>
            {canAdmin && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleVerifySSC()}
                className="text-[11px] font-semibold text-[#287EAD] hover:underline"
              >
                Verify SSC Connectivity
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-4 text-xs">
            <span>
              Environment:{" "}
              <strong className={bu.is_live_environment ? "text-emerald-700" : "text-amber-700"}>
                {bu.group_type_display}
              </strong>
            </span>
            <span>
              SSC Flag:{" "}
              <strong className={bu.ssc_active ? "text-[#287EAD]" : "text-slate-600"}>
                {bu.ssc_active ? "Enabled" : "Disabled"}
              </strong>
            </span>
            <span>
              SSC Connectivity: <strong>{bu.ssc_connectivity_display}</strong>
            </span>
          </div>

          <div className="grid gap-2 border-t border-slate-100 pt-3 sm:grid-cols-[1fr_auto_auto]">
            <CustomListbox
              ariaLabel="Test User Module Access"
              value={checkUserId}
              onChange={setCheckUserId}
              options={dataAccess.organization_users.map((u) => ({
                value: u.id,
                label: `${u.email} (${u.role})`,
              }))}
            />
            <label className="flex items-center gap-1.5 px-2 text-xs text-[#182332]">
              <input
                type="checkbox"
                checked={checkWrite}
                onChange={(e) => setCheckWrite(e.target.checked)}
              />
              <span>Write Action</span>
            </label>
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleCheckAccess()}
              className="inline-flex items-center gap-1.5 bg-[#287EAD] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              Test Guard
            </button>
          </div>

          {checkResult && (
            <div className="space-y-1 text-xs">
              <p className={`font-semibold ${checkResult.allowed ? "text-emerald-700" : "text-red-700"}`}>
                {checkResult.allowed
                  ? `Allowed (${checkResult.read_only ? "Read-Only" : "Read / Write"}) via ${(checkResult.via || []).join(", ")}`
                  : "Blocked by ERP Module Authorization Guard:"}
              </p>
              {checkResult.reasons && checkResult.reasons.length > 0 && (
                <ul className="list-disc pl-5 text-red-700">
                  {checkResult.reasons.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
