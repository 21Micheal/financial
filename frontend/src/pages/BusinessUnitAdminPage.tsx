import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  Building2,
  ChevronDown,
  ChevronRight,
  Columns3,
  Copy,
  FileBarChart2,
  FolderKanban,
  Globe,
  History,
  Layers,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Users,
  X,
} from "lucide-react";
import { clsx } from "../components/ui/clsx";
import { Layout } from "../components/shared/Layout";
import { WorkspaceCommandBar } from "../components/shared/WorkspaceCommandBar";
import {
  StatusTransitionModal,
  type StatusTarget,
} from "../components/bua/StatusTransitionModal";
import { GroupFormModal } from "../components/bua/GroupFormModal";
import { BusinessUnitCreateModal } from "../components/bua/BusinessUnitCreateModal";
import { BusinessUnitCopyModal } from "../components/bua/BusinessUnitCopyModal";
import { useAuthStore } from "../store/authStore";
import {
  buaAPI,
  type BUAAuditLogEntry,
  type BUABusinessUnitNode,
  type BUAConnectionStatus,
  type BUAConnectivityStatus,
  type BUADashboardResponse,
  type BUADomainNode,
  type BUAGroupNode,
  type BUAGroupType,
} from "../services/api";

type ColumnKey =
  | "group"
  | "code"
  | "name"
  | "group_type"
  | "status"
  | "sync_required"
  | "active_operators"
  | "ssc_active"
  | "action_code"
  | "action_date"
  | "action_time"
  | "comment"
  | "language_description";

interface ColumnDef {
  key: ColumnKey;
  label: string;
  defaultVisible: boolean;
  locked?: boolean;
}

const ALL_COLUMNS: ColumnDef[] = [
  { key: "group", label: "Business Unit Group", defaultVisible: true, locked: true },
  { key: "code", label: "Business Unit Code", defaultVisible: true, locked: true },
  { key: "name", label: "Name", defaultVisible: true, locked: true },
  { key: "group_type", label: "Group Type", defaultVisible: true },
  { key: "status", label: "Status", defaultVisible: true },
  { key: "sync_required", label: "Synchronisation Required", defaultVisible: true },
  { key: "active_operators", label: "Active Operators", defaultVisible: true },
  { key: "ssc_active", label: "SSC Active", defaultVisible: false },
  { key: "action_code", label: "Action Code", defaultVisible: true },
  { key: "action_date", label: "Action Date", defaultVisible: true },
  { key: "action_time", label: "Action Time", defaultVisible: false },
  { key: "comment", label: "Comment", defaultVisible: false },
  { key: "language_description", label: "Language Description", defaultVisible: false },
];

const STATUS_BADGE: Record<BUAConnectionStatus, { label: string; cls: string; dot: string }> = {
  ONLINE: {
    label: "Online",
    cls: "border-emerald-200 bg-emerald-50 text-emerald-700",
    dot: "bg-emerald-500",
  },
  GOING_OFFLINE: {
    label: "Going Offline",
    cls: "border-amber-200 bg-amber-50 text-amber-800",
    dot: "bg-amber-500",
  },
  OFFLINE: {
    label: "Offline",
    cls: "border-slate-300 bg-slate-100 text-slate-600",
    dot: "bg-slate-400",
  },
};

const GROUP_TYPE_BADGE: Record<"DOMAIN" | BUAGroupType, { label: string; cls: string }> = {
  DOMAIN: { label: "Domain", cls: "border-[#9ECAE8] bg-[#EEF6FC] text-[#0B3B60]" },
  LIVE: { label: "Live", cls: "border-emerald-200 bg-emerald-50 text-emerald-800" },
  STORE: { label: "Store", cls: "border-amber-200 bg-amber-50 text-amber-800" },
  PACKED_STORE: { label: "Packed Store", cls: "border-purple-200 bg-purple-50 text-purple-800" },
};

function getOrCreateTabSessionKey(): string {
  const storageKey = "bua_session_key";
  let key = sessionStorage.getItem(storageKey);
  if (!key) {
    key = `bua-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
    sessionStorage.setItem(storageKey, key);
  }
  return key;
}

function renderSSCBadge(sscActive: boolean, connectivity: BUAConnectivityStatus, display: string) {
  if (!sscActive) {
    return (
      <span className="inline-flex items-center gap-1 border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-500">
        Disabled
      </span>
    );
  }
  const connected = connectivity === "CONNECTED";
  return (
    <span
      title={display}
      className={clsx(
        "inline-flex items-center gap-1.5 border px-2 py-0.5 text-[11px] font-medium",
        connected
          ? "border-emerald-200 bg-emerald-50 text-emerald-700"
          : "border-amber-200 bg-amber-50 text-amber-800",
      )}
    >
      <span className={clsx("h-1.5 w-1.5 rounded-full", connected ? "bg-emerald-500" : "bg-amber-500")} />
      {connected ? "Connected" : "Config Only"}
    </span>
  );
}

interface ActionNoticeModalState {
  title: string;
  action: string;
  entityLabel: string;
  phaseNote: string;
}

export default function BusinessUnitAdminPage() {
  const navigate = useNavigate();
  const { user, logout } = useAuthStore();
  const canManageUsers = user?.role === "platform_admin" || user?.role === "admin";
  const sessionKeyRef = useRef<string>(getOrCreateTabSessionKey());

  const [dashboard, setDashboard] = useState<BUADashboardResponse | null>(null);
  const [selectedOrgId, setSelectedOrgId] = useState<string>("");
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Filters, search, sorting, pagination
  const [search, setSearch] = useState("");
  const [groupTypeFilter, setGroupTypeFilter] = useState<string>("ALL");
  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [syncFilter, setSyncFilter] = useState<string>("ALL");
  const [ordering, setOrdering] = useState<string>("alpha");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);

  // Column visibility
  const [visibleCols, setVisibleCols] = useState<Record<ColumnKey, boolean>>(() => {
    const initial = {} as Record<ColumnKey, boolean>;
    ALL_COLUMNS.forEach((c) => {
      initial[c.key] = c.defaultVisible;
    });
    return initial;
  });
  const [showColumnMenu, setShowColumnMenu] = useState(false);

  // Modals / Audit panel
  const [activeTab, setActiveTab] = useState<"hierarchy" | "audit">("hierarchy");
  const [statusTarget, setStatusTarget] = useState<StatusTarget | null>(null);
  const [actionModal, setActionModal] = useState<ActionNoticeModalState | null>(null);
  const [groupModal, setGroupModal] = useState<{ open: boolean; group: BUAGroupNode | null }>({
    open: false,
    group: null,
  });
  const [createBuModal, setCreateBuModal] = useState<{
    open: boolean;
    initialGroupId?: string;
    groups: BUAGroupNode[];
  }>({ open: false, groups: [] });
  const [copyBuModal, setCopyBuModal] = useState<{
    open: boolean;
    sourceUnitId?: string;
    groups: BUAGroupNode[];
    units: BUABusinessUnitNode[];
  }>({ open: false, groups: [], units: [] });
  const [auditLogs, setAuditLogs] = useState<BUAAuditLogEntry[]>([]);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditEntityFilter, setAuditEntityFilter] = useState<string>("");

  const fetchDashboard = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const { data } = await buaAPI.getDashboard({
        organization_id: selectedOrgId || undefined,
        search: search.trim() || undefined,
        group_type: groupTypeFilter !== "ALL" ? groupTypeFilter : undefined,
        status: statusFilter !== "ALL" ? statusFilter : undefined,
        sync_required: syncFilter !== "ALL" ? syncFilter : undefined,
        ordering,
        page,
        page_size: pageSize,
      });
      setDashboard(data);
      if (!selectedOrgId && data.selected_organization_id) {
        setSelectedOrgId(data.selected_organization_id);
      }
      setExpandedGroups((prev) => {
        const next = { ...prev };
        data.groups.forEach((g) => {
          if (next[g.id] === undefined) {
            next[g.id] = true;
          }
        });
        return next;
      });
    } catch (err: any) {
      if (err.response?.status === 401) {
        logout();
        navigate("/login");
        return;
      }
      setError(err.response?.data?.detail || "Failed to load Business Unit Administration dashboard.");
    } finally {
      setLoading(false);
    }
  }, [selectedOrgId, search, groupTypeFilter, statusFilter, syncFilter, ordering, page, pageSize, logout, navigate]);

  const fetchAuditLogs = useCallback(async (entityId?: string) => {
    setAuditLoading(true);
    try {
      const { data } = await buaAPI.getAuditLogs({
        organization_id: selectedOrgId || undefined,
        entity_id: entityId || undefined,
      });
      setAuditLogs(data.results || []);
    } catch (err: any) {
      setError(err.response?.data?.detail || "Failed to load audit history.");
    } finally {
      setAuditLoading(false);
    }
  }, [selectedOrgId]);

  useEffect(() => {
    void fetchDashboard();
  }, [fetchDashboard]);

  // Register BUA operator session heartbeat and clean disconnect on leave
  useEffect(() => {
    const orgId = selectedOrgId || dashboard?.selected_organization_id;
    if (!orgId) return;

    const sendHeartbeat = () => {
      void buaAPI
        .heartbeat({
          session_key: sessionKeyRef.current,
          organization_id: orgId,
        })
        .catch(() => {
          /* Heartbeat errors are non-blocking */
        });
    };

    sendHeartbeat();
    const timer = window.setInterval(sendHeartbeat, 45000);

    return () => {
      window.clearInterval(timer);
      void buaAPI
        .disconnect({
          session_key: sessionKeyRef.current,
          organization_id: orgId,
        })
        .catch(() => {});
    };
  }, [selectedOrgId, dashboard?.selected_organization_id]);

  useEffect(() => {
    if (activeTab === "audit" && dashboard?.permissions.can_view_audit) {
      void fetchAuditLogs(auditEntityFilter || undefined);
    }
  }, [activeTab, auditEntityFilter, dashboard?.permissions.can_view_audit, fetchAuditLogs]);

  const toggleGroup = (groupId: string) => {
    setExpandedGroups((prev) => ({ ...prev, [groupId]: !prev[groupId] }));
  };

  const setAllGroupsExpanded = (expanded: boolean) => {
    if (!dashboard) return;
    const next: Record<string, boolean> = {};
    dashboard.groups.forEach((g) => {
      next[g.id] = expanded;
    });
    setExpandedGroups(next);
  };

  const openContextualAction = (
    action: string,
    entityLabel: string,
    phaseNote: string,
  ) => {
    setActionModal({
      title: `${action} — ${entityLabel}`,
      action,
      entityLabel,
      phaseNote,
    });
  };

  const openCreateBusinessUnitModal = async (initialGroupId?: string) => {
    try {
      const orgId = selectedOrgId || dashboard?.selected_organization_id;
      const { data } = await buaAPI.listGroups(orgId);
      const allGroups = data.results || [];
      if (allGroups.length === 0) {
        setError("Create a Business Unit Group before creating a Business Unit.");
        return;
      }
      setCreateBuModal({ open: true, initialGroupId, groups: allGroups });
    } catch {
      setError("Failed to load Business Unit Groups.");
    }
  };

  const openCopyBusinessUnitModal = async (sourceUnitId?: string) => {
    try {
      const orgId = selectedOrgId || dashboard?.selected_organization_id;
      const [grpResp, buResp] = await Promise.all([
        buaAPI.listGroups(orgId),
        buaAPI.listBusinessUnits(orgId),
      ]);
      const allGroups = grpResp.data.results || [];
      const allUnits = buResp.data.results || [];
      if (allUnits.length === 0) {
        setError("No source Business Units available to copy.");
        return;
      }
      setCopyBuModal({ open: true, sourceUnitId, groups: allGroups, units: allUnits });
    } catch {
      setError("Failed to load groups and business units for copy.");
    }
  };

  const visibleColumnsList = useMemo(
    () => ALL_COLUMNS.filter((c) => visibleCols[c.key]),
    [visibleCols],
  );

  const renderCell = (
    colKey: ColumnKey,
    row: BUADomainNode | BUAGroupNode | BUABusinessUnitNode,
  ) => {
    switch (colKey) {
      case "group":
        if (row.entity_type === "DOMAIN") {
          return (
            <div className="flex items-center gap-2 font-bold text-[#0B3B60]">
              <Globe className="h-4 w-4 shrink-0 text-[#287EAD]" />
              <span>{row.name}</span>
              <span className="border border-[#9ECAE8] bg-[#EEF6FC] px-1.5 py-0.5 text-[10px] font-semibold uppercase">
                Root Domain
              </span>
            </div>
          );
        }
        if (row.entity_type === "GROUP") {
          const expanded = !!expandedGroups[row.id];
          const atLimit = row.business_unit_count >= row.max_business_units;
          return (
            <div className="flex items-center gap-2 pl-4 font-semibold text-[#182332]">
              <button
                type="button"
                onClick={() => toggleGroup(row.id)}
                className="flex h-5 w-5 items-center justify-center border border-[#C8CDD2] bg-white text-slate-600 hover:bg-slate-100"
                aria-label={expanded ? `Collapse ${row.name}` : `Expand ${row.name}`}
              >
                {expanded ? (
                  <ChevronDown className="h-3.5 w-3.5" />
                ) : (
                  <ChevronRight className="h-3.5 w-3.5" />
                )}
              </button>
              <FolderKanban className="h-4 w-4 shrink-0 text-[#287EAD]" />
              <span>{row.name}</span>
              <span
                className={clsx(
                  "border px-1.5 py-0.5 text-[10px] font-semibold",
                  atLimit
                    ? "border-red-200 bg-red-50 text-red-700"
                    : "border-slate-200 bg-slate-50 text-slate-600",
                )}
                title="Business units in group (maximum 100)"
              >
                {row.business_unit_count}/{row.max_business_units}
              </span>
            </div>
          );
        }
        return (
          <div className="flex items-center gap-2 pl-12 text-slate-600">
            <span className="text-slate-300">└─</span>
            <span>{row.business_unit_group}</span>
          </div>
        );

      case "code":
        return (
          <span
            className={clsx(
              "inline-block border px-2 py-0.5 font-mono text-xs font-semibold",
              row.entity_type === "BUSINESS_UNIT"
                ? "border-[#C8CDD2] bg-[#F6F7F8] text-[#182332]"
                : "border-slate-200 bg-white text-slate-600",
            )}
          >
            {row.business_unit_code}
          </span>
        );

      case "name":
        return (
          <div className="min-w-[160px]">
            <span className={clsx("block text-sm", row.entity_type === "BUSINESS_UNIT" ? "font-medium text-[#182332]" : "font-semibold text-[#182332]")}>
              {row.name}
            </span>
            {row.entity_type === "BUSINESS_UNIT" && (
              <span className="text-[10px] text-slate-500">
                Setup: {row.setup_status_display}
                {row.has_posted_transactions ? " • Posted Records" : ""}
              </span>
            )}
          </div>
        );

      case "group_type": {
        const badge = GROUP_TYPE_BADGE[row.group_type];
        return (
          <span className={clsx("inline-flex border px-2 py-0.5 text-[11px] font-semibold", badge.cls)}>
            {badge.label}
          </span>
        );
      }

      case "status": {
        const badge = STATUS_BADGE[row.status];
        return (
          <span className={clsx("inline-flex items-center gap-1.5 border px-2 py-0.5 text-[11px] font-semibold", badge.cls)}>
            <span className={clsx("h-1.5 w-1.5 rounded-full", badge.dot)} />
            {badge.label}
          </span>
        );
      }

      case "sync_required":
        return row.synchronisation_required ? (
          <span
            title={row.sync_reason || "Domain synchronization required"}
            className="inline-flex items-center gap-1 border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-900"
          >
            <RefreshCw className="h-3 w-3" />
            Sync Needed
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 text-xs text-emerald-700">
            <ShieldCheck className="h-3.5 w-3.5" />
            In Sync
          </span>
        );

      case "active_operators":
        return (
          <span
            className={clsx(
              "inline-flex items-center gap-1 border px-2 py-0.5 text-xs font-semibold",
              row.active_operators > 0
                ? "border-[#9ECAE8] bg-[#EEF6FC] text-[#0B3B60]"
                : "border-slate-200 bg-slate-50 text-slate-500",
            )}
          >
            <Activity className="h-3 w-3" />
            {row.active_operators}
          </span>
        );

      case "ssc_active":
        return renderSSCBadge(row.ssc_active, row.ssc_connectivity_status, row.ssc_connectivity_display);

      case "action_code":
        return <span className="font-mono text-xs text-slate-700">{row.action_code || "—"}</span>;

      case "action_date":
        return <span className="whitespace-nowrap text-xs text-slate-600">{row.action_date || "—"}</span>;

      case "action_time":
        return <span className="whitespace-nowrap font-mono text-xs text-slate-600">{row.action_time || "—"}</span>;

      case "comment":
        return (
          <span className="block max-w-[240px] truncate text-xs text-slate-600" title={row.comment}>
            {row.comment || "—"}
          </span>
        );

      case "language_description":
        return <span className="text-xs text-slate-600">{row.language_description}</span>;
    }
  };

  const renderRowActions = (row: BUADomainNode | BUAGroupNode | BUABusinessUnitNode) => {
    const allowed = new Set(row.allowed_actions || []);
    return (
      <div className="flex items-center justify-end gap-1">
        {row.entity_type === "DOMAIN" && allowed.has("create_group") && (
          <button
            type="button"
            onClick={() => setGroupModal({ open: true, group: null })}
            className="inline-flex items-center gap-1 border border-[#287EAD] bg-[#287EAD] px-2 py-1 text-[11px] font-semibold text-white hover:bg-[#1f6a92]"
            title="Create Business Unit Group"
          >
            <Plus className="h-3 w-3" />
            Group
          </button>
        )}

        {row.entity_type === "GROUP" && dashboard?.permissions.can_create_bu && (
          <button
            type="button"
            disabled={!allowed.has("create_bu")}
            onClick={() => void openCreateBusinessUnitModal(row.id)}
            title={
              allowed.has("create_bu")
                ? "Create Business Unit in this group"
                : "Group has reached the 100-business-unit limit"
            }
            className="inline-flex items-center gap-1 border border-[#287EAD] bg-[#287EAD] px-2 py-1 text-[11px] font-semibold text-white hover:bg-[#1f6a92] disabled:cursor-not-allowed disabled:border-slate-300 disabled:bg-slate-200 disabled:text-slate-500"
          >
            <Plus className="h-3 w-3" />
            BU
          </button>
        )}

        {allowed.has("amend") && (
          <button
            type="button"
            onClick={() => {
              if (row.entity_type === "GROUP") {
                setGroupModal({ open: true, group: row });
              } else if (row.entity_type === "BUSINESS_UNIT") {
                navigate(`/bua/units/${row.id}/setup`);
              }
            }}
            className="border border-[#C8CDD2] bg-white p-1 text-slate-600 hover:bg-slate-100 hover:text-[#182332]"
            title={row.entity_type === "BUSINESS_UNIT" ? "Amend / Business Unit Setup" : "Amend Group"}
          >
            <Pencil className="h-3.5 w-3.5" />
          </button>
        )}

        {allowed.has("copy") && row.entity_type === "BUSINESS_UNIT" && (
          <button
            type="button"
            onClick={() => void openCopyBusinessUnitModal(row.id)}
            className="border border-[#C8CDD2] bg-white p-1 text-slate-600 hover:bg-slate-100 hover:text-[#182332]"
            title="Copy Business Unit"
          >
            <Copy className="h-3.5 w-3.5" />
          </button>
        )}

        {allowed.has("status") && (
          <button
            type="button"
            onClick={() =>
              setStatusTarget({
                entityType: row.entity_type,
                id: row.id,
                code: row.business_unit_code,
                name: row.name,
                currentStatus: row.status,
                activeOperators: row.active_operators,
              })
            }
            className="border border-[#C8CDD2] bg-white px-2 py-1 text-[11px] font-semibold text-[#182332] hover:bg-slate-100"
            title="Change connection status"
          >
            Status
          </button>
        )}

        {allowed.has("report") && (
          <button
            type="button"
            onClick={() =>
              openContextualAction(
                "Report",
                `${row.business_unit_code} (${row.name})`,
                "Business Unit Administration Report (Preview, Print, PDF, Excel) is implemented in Phase 8.",
              )
            }
            className="border border-[#C8CDD2] bg-white p-1 text-slate-600 hover:bg-slate-100 hover:text-[#182332]"
            title="Report"
          >
            <FileBarChart2 className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    );
  };

  return (
    <Layout
      sidebarTitle="ERP FOUNDATION"
      sidebarSubtitle="Business Unit Admin"
      sidebar={(collapsed) => (
        <div className="space-y-1 px-2 py-2">
          <Link
            to="/launcher"
            className="flex w-full items-center gap-2.5 border-l-4 border-transparent px-2.5 py-2 text-left text-[#1F2933] transition-colors hover:bg-[#E8EAEC]"
            title="Systems Launcher"
          >
            <Layers className="h-4 w-4 shrink-0" />
            {!collapsed && <span className="text-sm font-medium">Systems launcher</span>}
          </Link>

          <button
            type="button"
            onClick={() => setActiveTab("hierarchy")}
            className={clsx(
              "flex w-full items-center gap-2.5 border-l-4 px-2.5 py-2 text-left transition-colors",
              activeTab === "hierarchy"
                ? "border-[#287EAD] bg-[#C5E6F5] font-semibold text-[#0B3B60]"
                : "border-transparent text-[#1F2933] hover:bg-[#E8EAEC]",
            )}
            title="Hierarchy Dashboard"
          >
            <Building2 className="h-4 w-4 shrink-0" />
            {!collapsed && <span className="text-sm">BU Hierarchy</span>}
          </button>

          {dashboard?.permissions.can_view_audit && (
            <button
              type="button"
              onClick={() => setActiveTab("audit")}
              className={clsx(
                "flex w-full items-center gap-2.5 border-l-4 px-2.5 py-2 text-left transition-colors",
                activeTab === "audit"
                  ? "border-[#287EAD] bg-[#C5E6F5] font-semibold text-[#0B3B60]"
                  : "border-transparent text-[#1F2933] hover:bg-[#E8EAEC]",
              )}
              title="BUA Audit History"
            >
              <History className="h-4 w-4 shrink-0" />
              {!collapsed && <span className="text-sm">Audit History</span>}
            </button>
          )}

          {canManageUsers && (
            <Link
              to="/users"
              className="flex w-full items-center gap-2.5 border-l-4 border-transparent px-2.5 py-2 text-left text-[#1F2933] transition-colors hover:bg-[#E8EAEC]"
              title="User management"
            >
              <Users className="h-4 w-4 shrink-0" />
              {!collapsed && <span className="text-sm font-medium">Users</span>}
            </Link>
          )}
        </div>
      )}
    >
      <WorkspaceCommandBar
        actions={
          <div className="flex items-center gap-2 text-xs text-white">
            {dashboard?.permissions.can_switch_organization && dashboard.organizations.length > 0 && (
              <select
                aria-label="Select organization domain"
                value={selectedOrgId || dashboard.selected_organization_id}
                onChange={(e) => {
                  setSelectedOrgId(e.target.value);
                  setPage(1);
                }}
                className="border border-white/30 bg-[#1f6a92] px-2.5 py-1 text-xs font-semibold text-white outline-none"
              >
                {dashboard.organizations.map((org) => (
                  <option key={org.id} value={org.id}>
                    Org: {org.name} ({org.code})
                  </option>
                ))}
              </select>
            )}
            <span className="hidden bg-white/15 px-2.5 py-1 font-semibold md:inline">
              Active Operators: {dashboard?.summary.domain_active_operators ?? 0}
            </span>
          </div>
        }
      >
        <div className="flex items-center gap-2 text-white">
          <Building2 className="h-4 w-4 text-white/80" />
          <span className="text-xs font-semibold uppercase tracking-wider text-white/80">
            ERP Administration
          </span>
          <span className="text-white/40">/</span>
          <span className="text-sm font-semibold tracking-wide text-white">
            Business Unit Administration
          </span>
        </div>
      </WorkspaceCommandBar>

      <div className="mx-auto max-w-[1440px] space-y-5">
        {/* Heading + Primary Actions + KPI Strip */}
        <div className="flex flex-col justify-between gap-4 border-b border-[#C8CDD2] pb-4 xl:flex-row xl:items-end">
          <div>
            <span className="text-[11px] font-bold uppercase tracking-wider text-[#287EAD]">
              SUNSYSTEMS-ALIGNED FOUNDATION
            </span>
            <h2 className="text-2xl font-bold tracking-tight text-[#182332]">
              {dashboard?.domain.name || "Business Unit Administration"}
            </h2>
            <p className="mt-1 text-sm text-slate-600">
              Hierarchical administration of organization Domain, Live/Store/Packed Store groups (max 100 units/group),
              operator sessions, and lifecycle status.
            </p>
          </div>

          {dashboard && (
            <div className="grid grid-cols-2 gap-2 text-center sm:grid-cols-5">
              <div className="border border-[#C8CDD2] bg-white px-3 py-2 shadow-sm">
                <span className="block text-[10px] font-semibold uppercase text-slate-500">Groups</span>
                <strong className="text-base font-bold text-[#182332]">{dashboard.summary.total_groups}</strong>
              </div>
              <div className="border border-[#C8CDD2] bg-white px-3 py-2 shadow-sm">
                <span className="block text-[10px] font-semibold uppercase text-slate-500">Business Units</span>
                <strong className="text-base font-bold text-[#182332]">{dashboard.summary.total_business_units}</strong>
              </div>
              <div className="border border-emerald-200 bg-white px-3 py-2 shadow-sm">
                <span className="block text-[10px] font-semibold uppercase text-emerald-700">Online Units</span>
                <strong className="text-base font-bold text-emerald-600">{dashboard.summary.online_units}</strong>
              </div>
              <div className="border border-amber-200 bg-white px-3 py-2 shadow-sm">
                <span className="block text-[10px] font-semibold uppercase text-amber-800">Sync Needed</span>
                <strong className="text-base font-bold text-amber-600">{dashboard.summary.sync_required_count}</strong>
              </div>
              <div className="border border-[#9ECAE8] bg-white px-3 py-2 shadow-sm">
                <span className="block text-[10px] font-semibold uppercase text-[#287EAD]">Domain Operators</span>
                <strong className="text-base font-bold text-[#0B3B60]">
                  {dashboard.summary.domain_active_operators}
                </strong>
              </div>
            </div>
          )}
        </div>

        {(error || notice) && (
          <div
            className={clsx(
              "flex items-start gap-2 border px-3.5 py-2.5 text-sm shadow-sm",
              error
                ? "border-red-200 bg-red-50 text-red-800"
                : "border-emerald-200 bg-emerald-50 text-emerald-800",
            )}
          >
            {error && <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />}
            <span className="flex-1">{error || notice}</span>
            <button
              type="button"
              onClick={() => {
                setError("");
                setNotice("");
              }}
              aria-label="Dismiss"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        )}

        {activeTab === "audit" ? (
          <div className="border border-[#C8CDD2] bg-white shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#C8CDD2] bg-[#F6F7F8] px-4 py-3">
              <div>
                <h3 className="text-sm font-bold text-[#182332]">Immutable BUA Audit History</h3>
                <p className="text-xs text-slate-600">
                  Tenant-scoped administrative action log with operator, timestamps, previous/new values, and result.
                </p>
              </div>
              <div className="flex items-center gap-2">
                {auditEntityFilter && (
                  <button
                    type="button"
                    onClick={() => setAuditEntityFilter("")}
                    className="border border-[#C8CDD2] bg-white px-2.5 py-1 text-xs font-medium text-slate-700"
                  >
                    Clear Entity Filter
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => void fetchAuditLogs(auditEntityFilter || undefined)}
                  className="inline-flex items-center gap-1 border border-[#C8CDD2] bg-white px-3 py-1 text-xs font-semibold text-[#182332] hover:bg-slate-50"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Refresh
                </button>
              </div>
            </div>

            {auditLoading ? (
              <div className="p-10 text-center text-sm text-slate-500">Loading audit trail...</div>
            ) : auditLogs.length === 0 ? (
              <div className="p-10 text-center text-sm text-slate-500">No audit entries recorded yet.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-[#C8CDD2] bg-[#F6F7F8] text-[11px] font-bold uppercase tracking-wider text-slate-600">
                    <tr>
                      <th className="px-4 py-2.5">Date / Time</th>
                      <th className="px-4 py-2.5">Entity</th>
                      <th className="px-4 py-2.5">Action Code</th>
                      <th className="px-4 py-2.5">Description</th>
                      <th className="px-4 py-2.5">Operator</th>
                      <th className="px-4 py-2.5">Result</th>
                      <th className="px-4 py-2.5">Comment</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200">
                    {auditLogs.map((entry) => (
                      <tr key={entry.id} className="hover:bg-slate-50">
                        <td className="whitespace-nowrap px-4 py-2.5 font-mono text-slate-600">
                          {entry.action_date} {entry.action_time}
                        </td>
                        <td className="px-4 py-2.5 font-semibold text-[#182332]">
                          {entry.entity_type} ({entry.entity_code})
                        </td>
                        <td className="px-4 py-2.5 font-mono text-[#287EAD]">{entry.action_code}</td>
                        <td className="px-4 py-2.5 text-slate-700">{entry.action_description}</td>
                        <td className="px-4 py-2.5 text-slate-600">
                          {entry.operator_email || "system"}
                          {entry.is_cross_organization && (
                            <span className="ml-1.5 border border-amber-300 bg-amber-50 px-1 py-0.5 text-[10px] font-semibold text-amber-800">
                              Cross-Org
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-2.5">
                          <span
                            className={clsx(
                              "border px-1.5 py-0.5 text-[10px] font-semibold",
                              entry.result === "SUCCESS"
                                ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                                : "border-amber-200 bg-amber-50 text-amber-800",
                            )}
                          >
                            {entry.result}
                          </span>
                        </td>
                        <td className="max-w-xs truncate px-4 py-2.5 text-slate-600" title={entry.comment}>
                          {entry.comment || "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        ) : (
          <>
            {/* Search, Filter, Sort & Column Controls */}
            <div className="flex flex-wrap items-center justify-between gap-3 border border-[#C8CDD2] bg-white p-3 shadow-sm">
              <div className="flex flex-wrap items-center gap-2.5">
                <div className="relative w-64">
                  <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                  <input
                    type="text"
                    value={search}
                    onChange={(e) => {
                      setSearch(e.target.value);
                      setPage(1);
                    }}
                    placeholder="Search code, name, group, comment..."
                    className="w-full border border-[#C8CDD2] py-1.5 pl-8 pr-7 text-xs outline-none focus:border-[#287EAD]"
                  />
                  {search && (
                    <button
                      type="button"
                      onClick={() => {
                        setSearch("");
                        setPage(1);
                      }}
                      className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>

                <select
                  aria-label="Filter by group type"
                  value={groupTypeFilter}
                  onChange={(e) => {
                    setGroupTypeFilter(e.target.value);
                    setPage(1);
                  }}
                  className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs font-medium text-[#182332] outline-none focus:border-[#287EAD]"
                >
                  <option value="ALL">All Group Types</option>
                  <option value="LIVE">Live</option>
                  <option value="STORE">Store</option>
                  <option value="PACKED_STORE">Packed Store</option>
                </select>

                <select
                  aria-label="Filter by status"
                  value={statusFilter}
                  onChange={(e) => {
                    setStatusFilter(e.target.value);
                    setPage(1);
                  }}
                  className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs font-medium text-[#182332] outline-none focus:border-[#287EAD]"
                >
                  <option value="ALL">All Statuses</option>
                  <option value="ONLINE">Online</option>
                  <option value="GOING_OFFLINE">Going Offline</option>
                  <option value="OFFLINE">Offline</option>
                </select>

                <select
                  aria-label="Filter by synchronization"
                  value={syncFilter}
                  onChange={(e) => {
                    setSyncFilter(e.target.value);
                    setPage(1);
                  }}
                  className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs font-medium text-[#182332] outline-none focus:border-[#287EAD]"
                >
                  <option value="ALL">All Sync States</option>
                  <option value="true">Sync Required</option>
                  <option value="false">In Sync</option>
                </select>

                <select
                  aria-label="Sort order"
                  value={ordering}
                  onChange={(e) => setOrdering(e.target.value)}
                  className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs font-medium text-[#182332] outline-none focus:border-[#287EAD]"
                >
                  <option value="alpha">Order: Alphabetical (A–Z)</option>
                  <option value="-name">Order: Reverse (Z–A)</option>
                  <option value="status">Order: Status</option>
                </select>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => setAllGroupsExpanded(true)}
                  className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Expand All
                </button>
                <button
                  type="button"
                  onClick={() => setAllGroupsExpanded(false)}
                  className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Collapse All
                </button>

                <div className="relative">
                  <button
                    type="button"
                    onClick={() => setShowColumnMenu((v) => !v)}
                    className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#182332] hover:bg-slate-50"
                  >
                    <Columns3 className="h-3.5 w-3.5 text-[#287EAD]" />
                    Columns
                  </button>
                  {showColumnMenu && (
                    <div className="absolute right-0 z-30 mt-1 w-60 border border-[#C8CDD2] bg-white p-2 shadow-lg">
                      <div className="mb-1.5 flex items-center justify-between border-b border-slate-100 pb-1 text-[11px] font-bold uppercase text-slate-500">
                        <span>Visible Columns</span>
                        <button type="button" onClick={() => setShowColumnMenu(false)}>
                          <X className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      <div className="max-h-64 space-y-1 overflow-y-auto">
                        {ALL_COLUMNS.map((col) => (
                          <label
                            key={col.key}
                            className="flex cursor-pointer items-center gap-2 px-1 py-0.5 text-xs text-[#182332] hover:bg-slate-50"
                          >
                            <input
                              type="checkbox"
                              disabled={col.locked}
                              checked={visibleCols[col.key]}
                              onChange={(e) =>
                                setVisibleCols((prev) => ({
                                  ...prev,
                                  [col.key]: e.target.checked,
                                }))
                              }
                            />
                            <span className={col.locked ? "text-slate-400" : ""}>{col.label}</span>
                          </label>
                        ))}
                      </div>
                    </div>
                  )}
                </div>

                <button
                  type="button"
                  onClick={() => void fetchDashboard()}
                  className="inline-flex items-center gap-1 border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#182332] hover:bg-slate-50"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Refresh
                </button>
              </div>
            </div>

            {/* Hierarchical Tree-Table */}
            <div className="border border-[#C8CDD2] bg-white shadow-sm">
              {loading && !dashboard ? (
                <div className="p-12 text-center text-sm text-slate-500">
                  Loading Business Unit Administration hierarchy...
                </div>
              ) : !dashboard ? (
                <div className="p-12 text-center text-sm text-slate-500">
                  No Domain data available for your account.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-[#C8CDD2] bg-[#F6F7F8] text-[11px] font-bold uppercase tracking-wider text-slate-600">
                      <tr>
                        {visibleColumnsList.map((col) => (
                          <th key={col.key} className="whitespace-nowrap px-3.5 py-2.5">
                            {col.label}
                          </th>
                        ))}
                        <th className="whitespace-nowrap px-3.5 py-2.5 text-right">Actions</th>
                      </tr>
                    </thead>

                    <tbody className="divide-y divide-slate-200">
                      {/* 1. Domain Row First */}
                      <tr className="bg-[#F2F8FD] hover:bg-[#EAF4FC]">
                        {visibleColumnsList.map((col) => (
                          <td key={col.key} className="px-3.5 py-2.5 align-middle">
                            {renderCell(col.key, dashboard.domain)}
                          </td>
                        ))}
                        <td className="px-3.5 py-2.5 text-right align-middle">
                          {renderRowActions(dashboard.domain)}
                        </td>
                      </tr>

                      {/* 2. Groups Alphabetically + 3. Business Units Alphabetically */}
                      {dashboard.groups.length === 0 ? (
                        <tr>
                          <td
                            colSpan={visibleColumnsList.length + 1}
                            className="px-4 py-10 text-center text-sm text-slate-500"
                          >
                            No Business Unit Groups match the current filter criteria.
                          </td>
                        </tr>
                      ) : (
                        dashboard.groups.flatMap((group) => {
                          const isExpanded = !!expandedGroups[group.id];
                          const rows = [
                            <tr key={`grp-${group.id}`} className="bg-slate-50/80 hover:bg-slate-100/70">
                              {visibleColumnsList.map((col) => (
                                <td key={col.key} className="px-3.5 py-2.5 align-middle">
                                  {renderCell(col.key, group)}
                                </td>
                              ))}
                              <td className="px-3.5 py-2.5 text-right align-middle">
                                {renderRowActions(group)}
                              </td>
                            </tr>,
                          ];

                          if (isExpanded) {
                            group.business_units.forEach((bu) => {
                              rows.push(
                                <tr key={`bu-${bu.id}`} className="bg-white hover:bg-[#F9FBFE]">
                                  {visibleColumnsList.map((col) => (
                                    <td key={col.key} className="px-3.5 py-2.5 align-middle">
                                      {renderCell(col.key, bu)}
                                    </td>
                                  ))}
                                  <td className="px-3.5 py-2.5 text-right align-middle">
                                    {renderRowActions(bu)}
                                  </td>
                                </tr>,
                              );
                            });
                          }

                          return rows;
                        })
                      )}
                    </tbody>
                  </table>
                </div>
              )}

              {/* Pagination Footer */}
              {dashboard && (
                <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#C8CDD2] bg-[#F6F7F8] px-4 py-2.5 text-xs text-slate-600">
                  <div>
                    Showing page <strong>{dashboard.pagination.page}</strong> of{" "}
                    <strong>{dashboard.pagination.total_pages}</strong> ({dashboard.pagination.total_groups}{" "}
                    group{dashboard.pagination.total_groups === 1 ? "" : "s"})
                  </div>
                  <div className="flex items-center gap-2">
                    <select
                      aria-label="Page size"
                      value={pageSize}
                      onChange={(e) => {
                        setPageSize(Number(e.target.value));
                        setPage(1);
                      }}
                      className="border border-[#C8CDD2] bg-white px-2 py-1 text-xs"
                    >
                      <option value={10}>10 groups / page</option>
                      <option value={25}>25 groups / page</option>
                      <option value={50}>50 groups / page</option>
                    </select>
                    <button
                      type="button"
                      disabled={page <= 1}
                      onClick={() => setPage((p) => Math.max(1, p - 1))}
                      className="border border-[#C8CDD2] bg-white px-2.5 py-1 font-medium text-slate-700 disabled:opacity-40"
                    >
                      Previous
                    </button>
                    <button
                      type="button"
                      disabled={page >= dashboard.pagination.total_pages}
                      onClick={() => setPage((p) => p + 1)}
                      className="border border-[#C8CDD2] bg-white px-2.5 py-1 font-medium text-slate-700 disabled:opacity-40"
                    >
                      Next
                    </button>
                  </div>
                </div>
              )}
            </div>
          </>
        )}
      </div>

      {/* Status Transition Modal */}
      {statusTarget && (
        <StatusTransitionModal
          target={statusTarget}
          onClose={() => setStatusTarget(null)}
          onUpdated={(msg) => {
            setStatusTarget(null);
            setNotice(msg);
            void fetchDashboard();
          }}
        />
      )}

      {/* Group Create / Amend Modal */}
      {groupModal.open && dashboard && (
        <GroupFormModal
          organizationId={dashboard.selected_organization_id}
          domainName={dashboard.domain.name}
          group={groupModal.group}
          onClose={() => setGroupModal({ open: false, group: null })}
          onSaved={(msg) => {
            setGroupModal({ open: false, group: null });
            setNotice(msg);
            void fetchDashboard();
          }}
        />
      )}

      {/* Business Unit Create Modal -> proceeds to Business Unit Setup */}
      {createBuModal.open && (
        <BusinessUnitCreateModal
          groups={createBuModal.groups}
          initialGroupId={createBuModal.initialGroupId}
          onClose={() => setCreateBuModal({ open: false, groups: [] })}
          onCreated={(bu) => {
            setCreateBuModal({ open: false, groups: [] });
            navigate(`/bua/units/${bu.id}/setup`);
          }}
        />
      )}

      {/* Business Unit Controlled Copy Modal */}
      {copyBuModal.open && (
        <BusinessUnitCopyModal
          units={copyBuModal.units}
          groups={copyBuModal.groups}
          initialSourceUnitId={copyBuModal.sourceUnitId}
          onClose={() => setCopyBuModal({ open: false, groups: [], units: [] })}
          onCopied={(bu) => {
            setCopyBuModal({ open: false, groups: [], units: [] });
            setNotice(`Copied business unit to ${bu.code} (${bu.name}) in ${bu.business_unit_group}.`);
            void fetchDashboard();
          }}
        />
      )}

      {/* Contextual Action Info Modal (Phase 2 / Phase 8 placeholders) */}
      {actionModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <div className="w-full max-w-md border border-[#C8CDD2] bg-white shadow-xl">
            <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F7F8] px-5 py-3">
              <h3 className="text-sm font-bold text-[#182332]">{actionModal.title}</h3>
              <button type="button" onClick={() => setActionModal(null)}>
                <X className="h-4 w-4 text-slate-500" />
              </button>
            </div>
            <div className="space-y-3 p-5 text-sm text-slate-700">
              <p>
                Action <strong>{actionModal.action}</strong> is authorized for{" "}
                <strong>{actionModal.entityLabel}</strong>.
              </p>
              <p className="border border-[#9ECAE8] bg-[#EEF6FC] p-3 text-xs text-[#0B3B60]">
                {actionModal.phaseNote}
              </p>
              <div className="flex justify-end pt-2">
                <button
                  type="button"
                  onClick={() => setActionModal(null)}
                  className="bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92]"
                >
                  Close
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </Layout>
  );
}
