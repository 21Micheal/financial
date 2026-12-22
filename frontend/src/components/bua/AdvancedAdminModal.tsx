import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  Globe,
  KeyRound,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Trash2,
  Wrench,
  X,
} from "lucide-react";
import { clsx } from "../ui/clsx";
import CustomListbox from "../ui/CustomListbox";
import {
  buaAPI,
  type BUABaseLanguagePreview,
  type BUABusinessUnitNode,
  type BUAConstraintsInspection,
  type BUAConstraintsValidationResult,
  type BUADomainNode,
  type BUAForeignKeysResult,
  type BUAGroupNode,
  type BUAHousekeepingPreview,
  type BUAHousekeepingResult,
  type BUAIntegrityCheckResult,
  type BUAIntegrityIssue,
  type BUALocalizationText,
  type BUAPermissions,
  type BUAUpdateDescriptionsResponse,
  type BUAWorkTablesExecutionResult,
  type BUAWorkTablesPreview,
} from "../../services/api";

export type AdvancedTabKey =
  | "integrity"
  | "constraints"
  | "work_tables"
  | "housekeeping"
  | "language"
  | "foreign_keys";

interface AdvancedAdminModalProps {
  open: boolean;
  initialTab?: AdvancedTabKey;
  organizationId: string;
  domain: BUADomainNode;
  groups: BUAGroupNode[];
  units: BUABusinessUnitNode[];
  permissions: BUAPermissions;
  initialScopeType?: "DOMAIN" | "GROUP" | "BUSINESS_UNIT";
  initialGroupId?: string;
  initialBuId?: string;
  onClose: () => void;
  onSuccess: (message: string) => void;
  onError: (message: string) => void;
}

const TABS: Array<{ key: AdvancedTabKey; label: string; icon: typeof ShieldCheck }> = [
  { key: "integrity", label: "Referential Integrity", icon: ShieldCheck },
  { key: "constraints", label: "Trusted Constraints", icon: Database },
  { key: "work_tables", label: "Clear Work Tables", icon: Trash2 },
  { key: "housekeeping", label: "Housekeeping", icon: Sparkles },
  { key: "language", label: "Base Language", icon: Globe },
  { key: "foreign_keys", label: "Recreate Foreign Keys", icon: KeyRound },
];

export function AdvancedAdminModal({
  open,
  initialTab = "integrity",
  organizationId,
  domain,
  groups,
  units,
  permissions,
  initialScopeType = "DOMAIN",
  initialGroupId = "",
  initialBuId = "",
  onClose,
  onSuccess,
  onError,
}: AdvancedAdminModalProps) {
  const [activeTab, setActiveTab] = useState<AdvancedTabKey>(initialTab);

  // Scope selectors
  const [scopeType, setScopeType] = useState<"DOMAIN" | "GROUP" | "BUSINESS_UNIT">(initialScopeType);
  const [selectedGroupId, setSelectedGroupId] = useState(initialGroupId);
  const [selectedBuId, setSelectedBuId] = useState(initialBuId);

  // 1. Referential Integrity
  const [autoFlagSync, setAutoFlagSync] = useState(false);
  const [integrityComment, setIntegrityComment] = useState("");
  const [integrityResult, setIntegrityResult] = useState<BUAIntegrityCheckResult | null>(null);
  const [integrityIssues, setIntegrityIssues] = useState<BUAIntegrityIssue[]>([]);
  const [issueSeverityFilter, setIssueSeverityFilter] = useState<string>("");
  const [integrityLoading, setIntegrityLoading] = useState(false);

  // 2. Trusted Constraints
  const [constraintsData, setConstraintsData] = useState<BUAConstraintsInspection | BUAConstraintsValidationResult | null>(null);
  const [constraintsLoading, setConstraintsLoading] = useState(false);

  // 3. Clear Work Tables
  const [workTablesPreview, setWorkTablesPreview] = useState<BUAWorkTablesPreview | null>(null);
  const [workTablesExec, setWorkTablesExec] = useState<BUAWorkTablesExecutionResult | null>(null);
  const [retentionDays, setRetentionDays] = useState({
    stale_session_days: 7,
    expired_lock_days: 7,
    draft_sync_days: 30,
    transfer_desk_days: 30,
    reconciliation_mgr_days: 30,
    control_desk_days: 30,
    control_desk_interface_days: 14,
  });
  const [workScheduled, setWorkScheduled] = useState(false);
  const [confirmClearWork, setConfirmClearWork] = useState(false);
  const [workComment, setWorkComment] = useState("");
  const [workLoading, setWorkLoading] = useState(false);

  // 4. Housekeeping
  const [housekeepingPreview, setHousekeepingPreview] = useState<BUAHousekeepingPreview | null>(null);
  const [housekeepingResult, setHousekeepingResult] = useState<BUAHousekeepingResult | null>(null);
  const [housekeepingLoading, setHousekeepingLoading] = useState(false);

  // 5. Base Language & Descriptions
  const [langPreview, setLangPreview] = useState<BUABaseLanguagePreview | null>(null);
  const [targetLangCode, setTargetLangCode] = useState(domain.language_code || "en-GB");
  const [propagateUnits, setPropagateUnits] = useState(false);
  const [confirmAmendLang, setConfirmAmendLang] = useState(false);
  const [langTexts, setLangTexts] = useState<BUALocalizationText[]>([]);
  const [newDescType, setNewDescType] = useState<"SYSTEM_DESCRIPTION" | "FILTER" | "DOCUMENT_FORMAT" | "ROLE">("SYSTEM_DESCRIPTION");
  const [newDescKey, setNewDescKey] = useState("");
  const [newDescValue, setNewDescValue] = useState("");
  const [newDescCustom, setNewDescCustom] = useState(true);
  const [overwriteCustom, setOverwriteCustom] = useState(false);
  const [confirmOverwriteCustom, setConfirmOverwriteCustom] = useState(false);
  const [descRefreshResult, setDescRefreshResult] = useState<BUAUpdateDescriptionsResponse | null>(null);
  const [langLoading, setLangLoading] = useState(false);

  // 6. Foreign Keys
  const [fkScopeType, setFkScopeType] = useState<"DOMAIN" | "BUSINESS_UNIT">(
    initialScopeType === "BUSINESS_UNIT" ? "BUSINESS_UNIT" : "DOMAIN",
  );
  const [fkData, setFkData] = useState<BUAForeignKeysResult | null>(null);
  const [fkLoading, setFkLoading] = useState(false);

  useEffect(() => {
    if (!open) return;
    setActiveTab(initialTab);
    setScopeType(initialScopeType);
    setSelectedGroupId(initialGroupId || groups[0]?.id || "");
    setSelectedBuId(initialBuId || units[0]?.id || "");
    setFkScopeType(initialScopeType === "BUSINESS_UNIT" ? "BUSINESS_UNIT" : "DOMAIN");
    setTargetLangCode(domain.language_code || "en-GB");
  }, [open, initialTab, initialScopeType, initialGroupId, initialBuId, groups, units, domain.language_code]);

  const loadConstraints = useCallback(async () => {
    setConstraintsLoading(true);
    try {
      const { data } = await buaAPI.inspectTrustedConstraints({ organization_id: organizationId });
      setConstraintsData(data);
    } catch {
      onError("Failed to inspect database constraints.");
    } finally {
      setConstraintsLoading(false);
    }
  }, [organizationId, onError]);

  const loadWorkTables = useCallback(async () => {
    setWorkLoading(true);
    try {
      const { data } = await buaAPI.previewClearWorkTables({
        organization_id: organizationId,
        business_unit_id: scopeType === "BUSINESS_UNIT" ? selectedBuId : undefined,
      });
      setWorkTablesPreview(data);
      setRetentionDays({
        stale_session_days: data.policy.stale_session_days,
        expired_lock_days: data.policy.expired_lock_days,
        draft_sync_days: data.policy.draft_sync_days,
        transfer_desk_days: data.policy.transfer_desk_days,
        reconciliation_mgr_days: data.policy.reconciliation_mgr_days,
        control_desk_days: data.policy.control_desk_days,
        control_desk_interface_days: data.policy.control_desk_interface_days,
      });
      setWorkScheduled(Boolean(data.policy.is_scheduled));
    } catch {
      onError("Failed to load work table cleanup preview.");
    } finally {
      setWorkLoading(false);
    }
  }, [organizationId, scopeType, selectedBuId, onError]);

  const loadHousekeeping = useCallback(async () => {
    setHousekeepingLoading(true);
    try {
      const { data } = await buaAPI.previewHousekeeping({ organization_id: organizationId });
      setHousekeepingPreview(data);
    } catch {
      onError("Failed to load housekeeping preview.");
    } finally {
      setHousekeepingLoading(false);
    }
  }, [organizationId, onError]);

  const loadLanguage = useCallback(async () => {
    setLangLoading(true);
    try {
      const [prevResp, textsResp] = await Promise.all([
        buaAPI.previewAmendBaseLanguage({ organization_id: organizationId, target_language_code: targetLangCode }),
        buaAPI.listLocalizationTexts({ organization_id: organizationId, language_code: targetLangCode }),
      ]);
      setLangPreview(prevResp.data);
      setLangTexts(textsResp.data.results);
    } catch {
      onError("Failed to load Base Language metadata.");
    } finally {
      setLangLoading(false);
    }
  }, [organizationId, targetLangCode, onError]);

  const loadForeignKeys = useCallback(async () => {
    setFkLoading(true);
    try {
      const { data } = await buaAPI.inspectForeignKeys({
        organization_id: organizationId,
        scope_type: fkScopeType,
        business_unit_id: fkScopeType === "BUSINESS_UNIT" ? selectedBuId : undefined,
      });
      setFkData(data);
    } catch {
      onError("Failed to inspect foreign keys.");
    } finally {
      setFkLoading(false);
    }
  }, [organizationId, fkScopeType, selectedBuId, onError]);

  useEffect(() => {
    if (!open) return;
    if (activeTab === "constraints") void loadConstraints();
    if (activeTab === "work_tables") void loadWorkTables();
    if (activeTab === "housekeeping") void loadHousekeeping();
    if (activeTab === "language") void loadLanguage();
    if (activeTab === "foreign_keys") void loadForeignKeys();
  }, [open, activeTab, loadConstraints, loadWorkTables, loadHousekeeping, loadLanguage, loadForeignKeys]);

  if (!open) return null;

  const errMsg = (err: unknown, fallback: string) => {
    const anyErr = err as { response?: { data?: Record<string, unknown> } };
    const data = anyErr?.response?.data;
    if (!data) return fallback;
    if (typeof data.detail === "string") return data.detail;
    const first = Object.values(data)[0];
    if (Array.isArray(first)) return String(first[0]);
    if (typeof first === "string") return first;
    return fallback;
  };

  const handleRunIntegrity = async () => {
    setIntegrityLoading(true);
    try {
      const { data } = await buaAPI.runReferentialIntegrityCheck({
        organization_id: organizationId,
        scope_type: scopeType,
        group_id: scopeType === "GROUP" ? selectedGroupId : undefined,
        business_unit_id: scopeType === "BUSINESS_UNIT" ? selectedBuId : undefined,
        auto_flag_sync: autoFlagSync,
        comment: integrityComment,
      });
      setIntegrityResult(data);
      const issResp = await buaAPI.getIntegrityIssues(data.job_id, {
        organization_id: organizationId,
        severity: issueSeverityFilter || undefined,
      });
      setIntegrityIssues(issResp.data.issues);
      onSuccess(
        `Integrity check completed: ${data.error_count} error(s), ${data.warning_count} warning(s).`,
      );
    } catch (err) {
      onError(errMsg(err, "Referential integrity check failed."));
    } finally {
      setIntegrityLoading(false);
    }
  };

  const handleValidateConstraints = async () => {
    setConstraintsLoading(true);
    try {
      const { data } = await buaAPI.enableTrustedConstraints({
        organization_id: organizationId,
        comment: "Validated via Advanced Administration",
      });
      setConstraintsData(data);
      onSuccess(`Trusted Constraints: ${data.trusted_count}/${data.total_constraints} trusted.`);
    } catch (err) {
      onError(errMsg(err, "Failed to validate constraints."));
    } finally {
      setConstraintsLoading(false);
    }
  };

  const handleRunWorkTables = async (dryRun: boolean) => {
    setWorkLoading(true);
    try {
      const { data } = await buaAPI.executeClearWorkTables({
        organization_id: organizationId,
        business_unit_id: scopeType === "BUSINESS_UNIT" ? selectedBuId : undefined,
        dry_run: dryRun,
        confirm_execute: !dryRun && confirmClearWork,
        comment: workComment,
        is_scheduled: workScheduled,
        ...retentionDays,
      });
      setWorkTablesExec(data);
      if (dryRun) {
        await loadWorkTables();
        onSuccess(`Dry-run complete: ${data.total_eligible ?? 0} row(s) eligible for cleanup.`);
      } else {
        setConfirmClearWork(false);
        await loadWorkTables();
        onSuccess(`Work tables cleared: ${data.total_deleted ?? 0} row(s) removed.`);
      }
    } catch (err) {
      onError(errMsg(err, "Work table cleanup failed."));
    } finally {
      setWorkLoading(false);
    }
  };

  const handleRunHousekeeping = async () => {
    setHousekeepingLoading(true);
    try {
      const { data } = await buaAPI.executeHousekeeping({
        organization_id: organizationId,
        comment: "Manual Housekeeping sweep",
      });
      setHousekeepingResult(data);
      await loadHousekeeping();
      onSuccess(`Housekeeping completed: ${data.total_processed} item(s) processed.`);
    } catch (err) {
      onError(errMsg(err, "Housekeeping execution failed."));
    } finally {
      setHousekeepingLoading(false);
    }
  };

  const handleAmendBaseLanguage = async () => {
    setLangLoading(true);
    try {
      const { data } = await buaAPI.amendBaseLanguage({
        organization_id: organizationId,
        language_code: targetLangCode,
        propagate_to_units: propagateUnits,
        confirm_change: confirmAmendLang,
      });
      setConfirmAmendLang(false);
      await loadLanguage();
      onSuccess(`Domain base language updated to ${data.language_description} (${data.language_code}).`);
    } catch (err) {
      onError(errMsg(err, "Failed to amend base language."));
    } finally {
      setLangLoading(false);
    }
  };

  const handleSaveCustomDesc = async () => {
    if (!newDescKey.trim() || !newDescValue.trim()) {
      onError("Object key and description are required.");
      return;
    }
    setLangLoading(true);
    try {
      await buaAPI.saveLocalizationText({
        organization_id: organizationId,
        language_code: targetLangCode,
        object_type: newDescType,
        object_key: newDescKey,
        description: newDescValue,
        is_user_custom: newDescCustom,
      });
      setNewDescKey("");
      setNewDescValue("");
      await loadLanguage();
      onSuccess("Saved localized description.");
    } catch (err) {
      onError(errMsg(err, "Failed to save localized description."));
    } finally {
      setLangLoading(false);
    }
  };

  const handleUpdateBaseDescriptions = async (previewOnly: boolean) => {
    setLangLoading(true);
    try {
      const { data } = await buaAPI.updateBaseLanguageDescriptions({
        organization_id: organizationId,
        target_language_code: targetLangCode,
        overwrite_custom: overwriteCustom,
        confirm_overwrite: !previewOnly && overwriteCustom ? confirmOverwriteCustom : false,
        preview: previewOnly,
      });
      setDescRefreshResult(data);
      await loadLanguage();
      if (!previewOnly) {
        setConfirmOverwriteCustom(false);
        onSuccess(
          `Descriptions updated (${data.created ?? 0} created, ${data.updated_standard ?? 0} refreshed, ${data.preserved_custom ?? 0} custom preserved).`,
        );
      }
    } catch (err) {
      onError(errMsg(err, "Failed to update base language descriptions."));
    } finally {
      setLangLoading(false);
    }
  };

  const handleRecreateForeignKeys = async () => {
    setFkLoading(true);
    try {
      const { data } = await buaAPI.recreateForeignKeys({
        organization_id: organizationId,
        scope_type: fkScopeType,
        business_unit_id: fkScopeType === "BUSINESS_UNIT" ? selectedBuId : undefined,
      });
      setFkData(data);
      onSuccess(
        `Foreign Keys checked (${data.present_count}/${data.total_expected} present, ${data.recreated?.length ?? 0} recreated).`,
      );
    } catch (err) {
      onError(errMsg(err, "Foreign key inspection/recreation failed."));
    } finally {
      setFkLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4">
      <div className="flex max-h-[90vh] w-full max-w-5xl flex-col border border-[#C8CDD2] bg-white shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3.5">
          <div>
            <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-[#287EAD]">
              <Wrench className="h-3.5 w-3.5" />
              <span>Advanced Business Unit Administration</span>
            </div>
            <h2 className="mt-0.5 text-base font-semibold text-[#1F1F1F]">
              {domain.name} ({domain.code})
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="border border-[#C8CDD2] bg-white p-1.5 text-[#5F6368] hover:bg-[#EDEDED] hover:text-[#1F1F1F]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Navigation Tabs */}
        <div className="flex flex-wrap border-b border-[#C8CDD2] bg-[#F8FAFC]">
          {TABS.map((t) => {
            const Icon = t.icon;
            const active = activeTab === t.key;
            return (
              <button
                key={t.key}
                type="button"
                onClick={() => setActiveTab(t.key)}
                className={clsx(
                  "inline-flex items-center gap-1.5 border-b-2 px-4 py-2.5 text-xs font-medium transition-colors",
                  active
                    ? "border-[#287EAD] bg-white font-semibold text-[#287EAD]"
                    : "border-transparent text-[#5F6368] hover:bg-white/60 hover:text-[#1F1F1F]",
                )}
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{t.label}</span>
              </button>
            );
          })}
        </div>

        {/* Tab Body */}
        <div className="flex-1 overflow-y-auto p-5 text-xs text-[#1F1F1F]">
          {/* 1. Referential Integrity */}
          {activeTab === "integrity" && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 gap-3 border border-[#C8CDD2] bg-[#F8FAFC] p-4 md:grid-cols-3">
                <div>
                  <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                    Scan Scope
                  </label>
                  <CustomListbox
                    ariaLabel="Scan Scope"
                    value={scopeType}
                    options={[
                      { value: "DOMAIN", label: "Entire Domain" },
                      { value: "GROUP", label: "Business Unit Group" },
                      { value: "BUSINESS_UNIT", label: "Single Business Unit" },
                    ]}
                    onChange={(v) => setScopeType(v as "DOMAIN" | "GROUP" | "BUSINESS_UNIT")}
                  />
                </div>
                {scopeType === "GROUP" && (
                  <div>
                    <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                      Target Group
                    </label>
                    <CustomListbox
                      ariaLabel="Target Group"
                      value={selectedGroupId}
                      options={groups.map((g) => ({ value: g.id, label: `${g.code} — ${g.name}` }))}
                      onChange={setSelectedGroupId}
                    />
                  </div>
                )}
                {scopeType === "BUSINESS_UNIT" && (
                  <div>
                    <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                      Target Business Unit
                    </label>
                    <CustomListbox
                      ariaLabel="Target Business Unit"
                      value={selectedBuId}
                      options={units.map((u) => ({ value: u.id, label: `${u.code} — ${u.name}` }))}
                      onChange={setSelectedBuId}
                    />
                  </div>
                )}
                <div>
                  <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                    Audit Comment
                  </label>
                  <input
                    type="text"
                    value={integrityComment}
                    onChange={(e) => setIntegrityComment(e.target.value)}
                    placeholder="Optional integrity scan note..."
                    className="w-full border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs focus:border-[#287EAD] focus:outline-none"
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3">
                <label className="inline-flex items-center gap-2 text-xs text-[#444746]">
                  <input
                    type="checkbox"
                    checked={autoFlagSync}
                    onChange={(e) => setAutoFlagSync(e.target.checked)}
                    className="accent-[#287EAD]"
                  />
                  <span>Automatically mark Live units with errors as <strong>Sync Needed</strong></span>
                </label>
                <button
                  type="button"
                  disabled={integrityLoading || !permissions.can_check_referential_integrity}
                  onClick={() => void handleRunIntegrity()}
                  className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                >
                  <ShieldCheck className="h-3.5 w-3.5" />
                  <span>{integrityLoading ? "Scanning..." : "Run Referential Integrity Check"}</span>
                </button>
              </div>

              {integrityResult && (
                <div className="space-y-3 border border-[#C8CDD2] p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E3E8EF] pb-2">
                    <div className="flex items-center gap-3">
                      <span
                        className={clsx(
                          "font-semibold",
                          integrityResult.error_count > 0 ? "text-red-700" : "text-emerald-700",
                        )}
                      >
                        Status: {integrityResult.status}
                      </span>
                      <span className="text-[#5F6368]">Checks: {integrityResult.checks_executed}</span>
                      <span className="text-red-700">Errors: {integrityResult.error_count}</span>
                      <span className="text-amber-800">Warnings: {integrityResult.warning_count}</span>
                    </div>
                    <div className="w-40">
                      <CustomListbox
                        ariaLabel="Filter severity"
                        value={issueSeverityFilter}
                        options={[
                          { value: "", label: "All Severities" },
                          { value: "ERROR", label: "Errors Only" },
                          { value: "WARNING", label: "Warnings Only" },
                        ]}
                        onChange={async (sev) => {
                          setIssueSeverityFilter(sev);
                          const resp = await buaAPI.getIntegrityIssues(integrityResult.job_id, {
                            organization_id: organizationId,
                            severity: sev || undefined,
                          });
                          setIntegrityIssues(resp.data.issues);
                        }}
                      />
                    </div>
                  </div>

                  {integrityIssues.length === 0 ? (
                    <div className="flex items-center gap-2 py-4 text-emerald-700">
                      <CheckCircle2 className="h-4 w-4" />
                      <span>No referential integrity errors found in selected scope.</span>
                    </div>
                  ) : (
                    <div className="overflow-x-auto border border-[#C8CDD2]">
                      <table className="w-full text-left text-xs">
                        <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase text-[#5F6368]">
                          <tr>
                            <th className="px-3 py-2">Severity</th>
                            <th className="px-3 py-2">Entity / Object</th>
                            <th className="px-3 py-2">Description</th>
                            <th className="px-3 py-2">Expected vs Actual</th>
                            <th className="px-3 py-2">Recommended Correction</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[#E3E8EF]">
                          {integrityIssues.map((iss) => (
                            <tr key={iss.id}>
                              <td className="px-3 py-2 font-semibold">
                                <span className={iss.severity === "ERROR" ? "text-red-700" : "text-amber-800"}>
                                  {iss.severity}
                                </span>
                              </td>
                              <td className="px-3 py-2 font-mono text-[11px]">
                                <div>{iss.entity_code}</div>
                                <div className="text-[#5F6368]">{iss.table_or_object}</div>
                              </td>
                              <td className="px-3 py-2">{iss.description}</td>
                              <td className="px-3 py-2 text-[11px]">
                                <div className="text-emerald-800">Exp: {iss.expected_relationship}</div>
                                <div className="text-red-700">Act: {iss.actual_relationship}</div>
                              </td>
                              <td className="px-3 py-2 text-[#444746]">{iss.recommended_correction}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* 2. Trusted Constraints */}
          {activeTab === "constraints" && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 border border-[#C8CDD2] bg-[#F8FAFC] p-4">
                <div>
                  <div className="font-semibold text-[#1F1F1F]">
                    Database Foreign Key & Check Constraint Validation
                  </div>
                  <p className="mt-0.5 text-[#5F6368]">
                    Inspects PostgreSQL catalog (`pg_constraint`) and executes `VALIDATE CONSTRAINT` for any untrusted (`NOT VALID`) constraints.
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void loadConstraints()}
                    disabled={constraintsLoading}
                    className="inline-flex items-center gap-1 border border-[#C8CDD2] bg-white px-3 py-1.5 font-medium hover:bg-[#F6F8FC]"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    <span>Refresh</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleValidateConstraints()}
                    disabled={constraintsLoading || !permissions.can_enable_trusted_constraints}
                    className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                  >
                    <Database className="h-3.5 w-3.5" />
                    <span>Enable Trusted Constraints</span>
                  </button>
                </div>
              </div>

              {constraintsData && (
                <div className="space-y-3">
                  <div className="flex flex-wrap gap-6 border border-[#C8CDD2] bg-white px-4 py-2.5">
                    <span>Vendor: <strong>{constraintsData.database_vendor}</strong></span>
                    <span>Total BUA Constraints: <strong>{constraintsData.total_constraints}</strong></span>
                    <span className="text-emerald-700">Trusted: <strong>{constraintsData.trusted_count}</strong></span>
                    <span className={constraintsData.untrusted_count > 0 ? "text-amber-800" : "text-[#5F6368]"}>
                      Untrusted: <strong>{constraintsData.untrusted_count}</strong>
                    </span>
                  </div>

                  <div className="max-h-72 overflow-y-auto border border-[#C8CDD2]">
                    <table className="w-full text-left text-xs">
                      <thead className="sticky top-0 border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase text-[#5F6368]">
                        <tr>
                          <th className="px-3 py-2">Table</th>
                          <th className="px-3 py-2">Constraint</th>
                          <th className="px-3 py-2">Type</th>
                          <th className="px-3 py-2">Trusted</th>
                          <th className="px-3 py-2">Definition</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E3E8EF]">
                        {constraintsData.constraints.map((c, idx) => (
                          <tr key={`${c.table_name}-${c.constraint_name}-${idx}`}>
                            <td className="px-3 py-2 font-mono text-[11px]">{c.table_name}</td>
                            <td className="px-3 py-2 font-mono text-[11px]">{c.constraint_name}</td>
                            <td className="px-3 py-2">{c.constraint_type}</td>
                            <td className="px-3 py-2 font-semibold">
                              <span className={c.is_trusted ? "text-emerald-700" : "text-amber-800"}>
                                {c.is_trusted ? "Trusted" : "Not Valid"}
                              </span>
                            </td>
                            <td className="px-3 py-2 font-mono text-[11px] text-[#5F6368]">{c.definition}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* 3. Clear Work Tables */}
          {activeTab === "work_tables" && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 border border-[#C8CDD2] bg-[#F8FAFC] p-4 md:grid-cols-4">
                {(
                  [
                    ["stale_session_days", "Stale Sessions (Days)"],
                    ["expired_lock_days", "Expired Locks (Days)"],
                    ["draft_sync_days", "Failed Sync Staging (Days)"],
                    ["transfer_desk_days", "Transfer Desk (Days)"],
                    ["reconciliation_mgr_days", "Reconciliation Mgr (Days)"],
                    ["control_desk_days", "Control Desk (Days)"],
                    ["control_desk_interface_days", "Control Desk IF (Days)"],
                  ] as const
                ).map(([field, label]) => (
                  <div key={field}>
                    <label className="mb-1 block text-[11px] font-medium text-[#5F6368]">{label}</label>
                    <input
                      type="number"
                      min={0}
                      max={3650}
                      value={retentionDays[field]}
                      onChange={(e) =>
                        setRetentionDays((prev) => ({
                          ...prev,
                          [field]: Math.max(0, Number(e.target.value || 0)),
                        }))
                      }
                      className="w-full border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs focus:border-[#287EAD] focus:outline-none"
                    />
                  </div>
                ))}
                <div>
                  <label className="mb-1 block text-[11px] font-medium text-[#5F6368]">Comment</label>
                  <input
                    type="text"
                    value={workComment}
                    onChange={(e) => setWorkComment(e.target.value)}
                    placeholder="Cleanup note..."
                    className="w-full border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs focus:border-[#287EAD] focus:outline-none"
                  />
                </div>
              </div>

              {workTablesPreview && (
                <div className="overflow-x-auto border border-[#C8CDD2]">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase text-[#5F6368]">
                      <tr>
                        <th className="px-3 py-2">Category</th>
                        <th className="px-3 py-2">Status</th>
                        <th className="px-3 py-2">Retention</th>
                        <th className="px-3 py-2">Eligible Rows</th>
                        <th className="px-3 py-2">Notes</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E3E8EF]">
                      {workTablesPreview.categories.map((cat) => (
                        <tr key={cat.key}>
                          <td className="px-3 py-2 font-medium">{cat.label}</td>
                          <td className="px-3 py-2">
                            <span className={cat.implemented ? "font-semibold text-emerald-700" : "text-[#5F6368]"}>
                              {cat.implemented ? "Active" : "Pending Module"}
                            </span>
                          </td>
                          <td className="px-3 py-2">{cat.retention_days}d</td>
                          <td className="px-3 py-2 font-mono">
                            {cat.eligible_count === null ? "—" : cat.eligible_count}
                          </td>
                          <td className="px-3 py-2 text-[#5F6368]">{cat.note}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {workTablesExec?.executed && (
                <div className="border border-emerald-300 bg-emerald-50 px-3 py-2 text-emerald-800">
                  Executed Work Table Cleanup: <strong>{workTablesExec.total_deleted}</strong> row(s) removed safely.
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#E3E8EF] pt-3">
                <div className="flex flex-col gap-1.5">
                  <label className="inline-flex items-center gap-2 text-xs text-[#444746]">
                    <input
                      type="checkbox"
                      checked={workScheduled}
                      onChange={(e) => setWorkScheduled(e.target.checked)}
                      className="accent-[#287EAD]"
                    />
                    <span>Enable scheduled cleanup (`clear_scheduled_work_tables`)</span>
                  </label>
                  <label className="inline-flex items-center gap-2 text-xs text-[#444746]">
                    <input
                      type="checkbox"
                      checked={confirmClearWork}
                      onChange={(e) => setConfirmClearWork(e.target.checked)}
                      className="accent-[#287EAD]"
                    />
                    <span>Confirm safe deletion of expired staging/work rows (audit logs & active sessions are untouched)</span>
                  </label>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={workLoading}
                    onClick={() => void handleRunWorkTables(true)}
                    className="border border-[#C8CDD2] bg-white px-3.5 py-1.5 font-medium hover:bg-[#F6F8FC]"
                  >
                    Save Policy & Dry Run
                  </button>
                  <button
                    type="button"
                    disabled={workLoading || !confirmClearWork || !permissions.can_clear_work_tables}
                    onClick={() => void handleRunWorkTables(false)}
                    className="bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                  >
                    Execute Cleanup
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* 4. Housekeeping */}
          {activeTab === "housekeeping" && (
            <div className="space-y-4">
              <div className="flex items-center justify-between border border-[#C8CDD2] bg-[#F8FAFC] p-4">
                <div>
                  <div className="font-semibold">Non-Destructive BUA Housekeeping</div>
                  <p className="mt-0.5 text-[#5F6368]">
                    Sweeps timed-out sessions, completes ready Going Offline transitions, releases expired locks, and reconciles stalled jobs.
                  </p>
                </div>
                <button
                  type="button"
                  disabled={housekeepingLoading || !permissions.can_perform_housekeeping}
                  onClick={() => void handleRunHousekeeping()}
                  className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-2 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  <span>{housekeepingLoading ? "Running..." : "Execute Housekeeping"}</span>
                </button>
              </div>

              {housekeepingPreview && (
                <div className="overflow-x-auto border border-[#C8CDD2]">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase text-[#5F6368]">
                      <tr>
                        <th className="px-3 py-2">Task</th>
                        <th className="px-3 py-2">Status</th>
                        <th className="px-3 py-2">Pending Count</th>
                        <th className="px-3 py-2">Description</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E3E8EF]">
                      {housekeepingPreview.tasks.map((t) => (
                        <tr key={t.key}>
                          <td className="px-3 py-2 font-medium">{t.label}</td>
                          <td className="px-3 py-2">
                            <span className={t.implemented ? "font-semibold text-emerald-700" : "text-[#5F6368]"}>
                              {t.implemented ? "Active" : "Pending Module"}
                            </span>
                          </td>
                          <td className="px-3 py-2 font-mono">
                            {t.pending_count === null ? "—" : t.pending_count}
                          </td>
                          <td className="px-3 py-2 text-[#5F6368]">{t.description}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {housekeepingResult && (
                <div className="border border-emerald-300 bg-emerald-50 p-3 text-emerald-800">
                  Housekeeping completed: <strong>{housekeepingResult.total_processed}</strong> item(s) processed.
                </div>
              )}
            </div>
          )}

          {/* 5. Base Language & Descriptions */}
          {activeTab === "language" && (
            <div className="space-y-4">
              {/* Amend Base Language */}
              <div className="space-y-3 border border-[#C8CDD2] bg-[#F8FAFC] p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="font-semibold text-[#1F1F1F]">Amend Domain Base Language</h3>
                    <p className="text-[11px] text-[#5F6368]">
                      Current Base Language: <strong>{domain.language_description} ({domain.language_code})</strong>
                    </p>
                  </div>
                  {langPreview && (
                    <div className="text-[11px] text-[#5F6368]">
                      Groups: {langPreview.impact.groups_count} • Units: {langPreview.impact.business_units_count} • Custom Texts:{" "}
                      {langPreview.impact.existing_custom_descriptions}
                    </div>
                  )}
                </div>

                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  <div>
                    <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                      Target Base Language
                    </label>
                    <CustomListbox
                      ariaLabel="Target Base Language"
                      value={targetLangCode}
                      options={(
                        langPreview?.supported_languages || [{ code: domain.language_code, description: domain.language_description }]
                      ).map((l) => ({ value: l.code, label: `${l.description} (${l.code})` }))}
                      onChange={setTargetLangCode}
                    />
                  </div>
                  <div className="flex flex-col justify-end gap-1.5">
                    <label className="inline-flex items-center gap-2 text-xs">
                      <input
                        type="checkbox"
                        checked={propagateUnits}
                        onChange={(e) => setPropagateUnits(e.target.checked)}
                        className="accent-[#287EAD]"
                      />
                      <span>Propagate language setting to existing Groups & Business Units</span>
                    </label>
                    <label className="inline-flex items-center gap-2 text-xs">
                      <input
                        type="checkbox"
                        checked={confirmAmendLang}
                        onChange={(e) => setConfirmAmendLang(e.target.checked)}
                        className="accent-[#287EAD]"
                      />
                      <span>Confirm Domain Base Language update</span>
                    </label>
                  </div>
                </div>

                <div className="flex justify-end">
                  <button
                    type="button"
                    disabled={langLoading || !confirmAmendLang || !permissions.can_amend_base_language}
                    onClick={() => void handleAmendBaseLanguage()}
                    className="bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                  >
                    Amend Base Language
                  </button>
                </div>
              </div>

              {/* Update Base Language Descriptions */}
              <div className="space-y-3 border border-[#C8CDD2] p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="font-semibold text-[#1F1F1F]">
                    Localized System Descriptions ({targetLangCode})
                  </h3>
                  <div className="flex flex-wrap items-center gap-3">
                    <label className="inline-flex items-center gap-1.5 text-xs">
                      <input
                        type="checkbox"
                        checked={overwriteCustom}
                        onChange={(e) => {
                          setOverwriteCustom(e.target.checked);
                          if (!e.target.checked) setConfirmOverwriteCustom(false);
                        }}
                        className="accent-[#287EAD]"
                      />
                      <span>Overwrite user-customized descriptions</span>
                    </label>
                    {overwriteCustom && (
                      <label className="inline-flex items-center gap-1.5 text-xs text-red-700">
                        <input
                          type="checkbox"
                          checked={confirmOverwriteCustom}
                          onChange={(e) => setConfirmOverwriteCustom(e.target.checked)}
                          className="accent-red-600"
                        />
                        <span>Confirm custom overwrite</span>
                      </label>
                    )}
                    <button
                      type="button"
                      disabled={langLoading}
                      onClick={() => void handleUpdateBaseDescriptions(true)}
                      className="border border-[#C8CDD2] bg-white px-3 py-1.5 font-medium hover:bg-[#F6F8FC]"
                    >
                      Preview Refresh
                    </button>
                    <button
                      type="button"
                      disabled={langLoading || (overwriteCustom && !confirmOverwriteCustom) || !permissions.can_update_base_language}
                      onClick={() => void handleUpdateBaseDescriptions(false)}
                      className="bg-[#287EAD] px-3.5 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                    >
                      Update Base Descriptions
                    </button>
                  </div>
                </div>

                {descRefreshResult?.counts && (
                  <div className="flex flex-wrap gap-5 border border-[#C8CDD2] bg-[#F8FAFC] px-3 py-2 text-[11px]">
                    <span>To Create: <strong>{descRefreshResult.counts.to_create}</strong></span>
                    <span>Refresh Standard: <strong>{descRefreshResult.counts.to_update_standard}</strong></span>
                    <span className="text-emerald-700">Custom Preserved: <strong>{descRefreshResult.counts.custom_preserved}</strong></span>
                    {overwriteCustom && (
                      <span className="text-red-700">Custom At Risk: <strong>{descRefreshResult.counts.custom_to_overwrite}</strong></span>
                    )}
                  </div>
                )}

                {/* Add / Override Custom Description */}
                <div className="grid grid-cols-1 gap-2 border border-[#E3E8EF] bg-[#F8FAFC] p-3 md:grid-cols-5">
                  <CustomListbox
                    ariaLabel="Object Type"
                    value={newDescType}
                    options={[
                      { value: "SYSTEM_DESCRIPTION", label: "System Desc" },
                      { value: "FILTER", label: "Filter" },
                      { value: "DOCUMENT_FORMAT", label: "Document Format" },
                      { value: "ROLE", label: "Role" },
                    ]}
                    onChange={(v) => setNewDescType(v as typeof newDescType)}
                  />
                  <input
                    type="text"
                    value={newDescKey}
                    onChange={(e) => setNewDescKey(e.target.value.toUpperCase())}
                    placeholder="Object Key (e.g. BUA_TITLE)"
                    className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs uppercase focus:border-[#287EAD] focus:outline-none"
                  />
                  <input
                    type="text"
                    value={newDescValue}
                    onChange={(e) => setNewDescValue(e.target.value)}
                    placeholder="Description..."
                    className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs focus:border-[#287EAD] focus:outline-none md:col-span-2"
                  />
                  <div className="flex items-center justify-between gap-2">
                    <label className="inline-flex items-center gap-1 text-[11px]">
                      <input
                        type="checkbox"
                        checked={newDescCustom}
                        onChange={(e) => setNewDescCustom(e.target.checked)}
                        className="accent-[#287EAD]"
                      />
                      <span>Custom</span>
                    </label>
                    <button
                      type="button"
                      onClick={() => void handleSaveCustomDesc()}
                      className="border border-[#287EAD] bg-white px-3 py-1.5 text-xs font-semibold text-[#287EAD] hover:bg-[#F0F7FB]"
                    >
                      Save
                    </button>
                  </div>
                </div>

                <div className="max-h-56 overflow-y-auto border border-[#C8CDD2]">
                  <table className="w-full text-left text-xs">
                    <thead className="sticky top-0 border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase text-[#5F6368]">
                      <tr>
                        <th className="px-3 py-2">Type</th>
                        <th className="px-3 py-2">Key</th>
                        <th className="px-3 py-2">Description</th>
                        <th className="px-3 py-2">Origin</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E3E8EF]">
                      {langTexts.map((t) => (
                        <tr key={t.id}>
                          <td className="px-3 py-1.5 text-[11px] text-[#5F6368]">{t.object_type}</td>
                          <td className="px-3 py-1.5 font-mono text-[11px]">{t.object_key}</td>
                          <td className="px-3 py-1.5">{t.description}</td>
                          <td className="px-3 py-1.5">
                            <span className={t.is_user_custom ? "font-semibold text-[#287EAD]" : "text-[#5F6368]"}>
                              {t.is_user_custom ? "User Custom" : "Standard"}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* 6. Recreate Missing Foreign Keys */}
          {activeTab === "foreign_keys" && (
            <div className="space-y-4">
              <div className="flex items-start gap-2 border border-amber-300 bg-amber-50 px-3 py-2 text-amber-900">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>
                  Per SunSystems BUA rules, <strong>Recreate Missing Foreign Keys</strong> operates only at{" "}
                  <strong>Domain</strong> or single <strong>Business Unit</strong> level (never Group level).
                </span>
              </div>

              <div className="grid grid-cols-1 gap-3 border border-[#C8CDD2] bg-[#F8FAFC] p-4 md:grid-cols-3">
                <div>
                  <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                    Permitted Scope
                  </label>
                  <CustomListbox
                    ariaLabel="FK Scope"
                    value={fkScopeType}
                    options={[
                      { value: "DOMAIN", label: "Domain Level" },
                      { value: "BUSINESS_UNIT", label: "Single Business Unit" },
                    ]}
                    onChange={(v) => setFkScopeType(v as "DOMAIN" | "BUSINESS_UNIT")}
                  />
                </div>
                {fkScopeType === "BUSINESS_UNIT" && (
                  <div>
                    <label className="mb-1 block text-[11px] font-semibold uppercase text-[#5F6368]">
                      Business Unit
                    </label>
                    <CustomListbox
                      ariaLabel="FK Business Unit"
                      value={selectedBuId}
                      options={units.map((u) => ({ value: u.id, label: `${u.code} — ${u.name}` }))}
                      onChange={setSelectedBuId}
                    />
                  </div>
                )}
                <div className="flex items-end justify-end gap-2">
                  <button
                    type="button"
                    disabled={fkLoading}
                    onClick={() => void loadForeignKeys()}
                    className="border border-[#C8CDD2] bg-white px-3 py-1.5 font-medium hover:bg-[#F6F8FC]"
                  >
                    Inspect FKs
                  </button>
                  <button
                    type="button"
                    disabled={fkLoading || !permissions.can_recreate_foreign_keys}
                    onClick={() => void handleRecreateForeignKeys()}
                    className="bg-[#287EAD] px-4 py-1.5 font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                  >
                    Recreate Missing Foreign Keys
                  </button>
                </div>
              </div>

              {fkData && (
                <div className="space-y-3">
                  <div className="flex flex-wrap gap-6 border border-[#C8CDD2] bg-white px-4 py-2.5">
                    <span>Scope: <strong>{fkData.scope_type} ({fkData.target_code})</strong></span>
                    <span>Expected FKs: <strong>{fkData.total_expected}</strong></span>
                    <span className="text-emerald-700">Present: <strong>{fkData.present_count}</strong></span>
                    <span className={fkData.missing_count > 0 ? "text-red-700" : "text-[#5F6368]"}>
                      Missing: <strong>{fkData.missing_count}</strong>
                    </span>
                  </div>
                  <div className="max-h-72 overflow-y-auto border border-[#C8CDD2]">
                    <table className="w-full text-left text-xs">
                      <thead className="sticky top-0 border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase text-[#5F6368]">
                        <tr>
                          <th className="px-3 py-2">Model / Table</th>
                          <th className="px-3 py-2">FK Column</th>
                          <th className="px-3 py-2">Target Table</th>
                          <th className="px-3 py-2">FK Constraint</th>
                          <th className="px-3 py-2">Index</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E3E8EF]">
                        {fkData.foreign_keys.map((fk, idx) => (
                          <tr key={`${fk.table_name}-${fk.column_name}-${idx}`}>
                            <td className="px-3 py-1.5 font-mono text-[11px]">{fk.table_name}</td>
                            <td className="px-3 py-1.5 font-mono text-[11px]">{fk.column_name}</td>
                            <td className="px-3 py-1.5 font-mono text-[11px] text-[#5F6368]">
                              {fk.target_table}.{fk.target_column}
                            </td>
                            <td className="px-3 py-1.5 font-semibold">
                              <span className={fk.fk_present ? "text-emerald-700" : "text-red-700"}>
                                {fk.fk_present ? "Present" : "Missing"}
                              </span>
                            </td>
                            <td className="px-3 py-1.5">
                              <span className={fk.index_present ? "text-emerald-700" : "text-amber-800"}>
                                {fk.index_present ? "Indexed" : "No Index"}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
