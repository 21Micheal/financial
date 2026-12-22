import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  Activity,
  Archive,
  ArrowLeft,
  ArrowRightLeft,
  ArrowUpRight,
  Building2,
  ChevronRight,
  Columns3,
  Copy,
  Eye,
  FileBarChart2,
  FolderKanban,
  FolderOpen,
  Globe,
  History,
  ListChecks,
  MapPin,
  Package,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Trash2,
  Users,
  Wrench,
  X,
} from "lucide-react";
import { clsx } from "../components/ui/clsx";
import CustomListbox from "../components/ui/CustomListbox";
import { ToastContainer, useToast } from "../components/ui/Toast";
import { BUALayout, type BUANavItem } from "../components/bua/BUALayout";
import {
  StatusTransitionModal,
  type StatusTarget,
} from "../components/bua/StatusTransitionModal";
import { GroupFormModal } from "../components/bua/GroupFormModal";
import { BusinessUnitCreateModal } from "../components/bua/BusinessUnitCreateModal";
import { BusinessUnitCopyModal } from "../components/bua/BusinessUnitCopyModal";
import { BusinessUnitMoveModal } from "../components/bua/BusinessUnitMoveModal";
import { AddressMasterModal } from "../components/bua/AddressMasterModal";
import { SyncWorkflowModal } from "../components/bua/SyncWorkflowModal";
import { ArchiveWorkflowModal } from "../components/bua/ArchiveWorkflowModal";
import { PackWorkflowModal } from "../components/bua/PackWorkflowModal";
import { ConvertGroupToLiveModal } from "../components/bua/ConvertGroupToLiveModal";
import { BusinessUnitDeleteModal } from "../components/bua/BusinessUnitDeleteModal";
import { AdvancedAdminModal, type AdvancedTabKey } from "../components/bua/AdvancedAdminModal";
import { BUAReportModal, type ReportTargetSpec } from "../components/bua/BUAReportModal";
import { useAuthStore } from "../store/authStore";
import {
  buaAPI,
  type BUAAddressRecord,
  type BUAAuditLogEntry,
  type BUABusinessUnitNode,
  type BUAConnectionStatus,
  type BUAConnectivityStatus,
  type BUADashboardResponse,
  type BUADomainNode,
  type BUAGroupNode,
  type BUAGroupType,
  type BUAOperationJob,
  type BUASessionContext,
} from "../services/api";

type ViewLevel = "domains" | "groups" | "units";

type ColumnKey =
  | "code"
  | "name"
  | "group"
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
  { key: "code", label: "Code", defaultVisible: true, locked: true },
  { key: "name", label: "Name", defaultVisible: true, locked: true },
  { key: "group", label: "Business Unit Group", defaultVisible: false },
  { key: "group_type", label: "Group Type", defaultVisible: true },
  { key: "status", label: "Status", defaultVisible: true },
  { key: "sync_required", label: "Sync Required", defaultVisible: true },
  { key: "active_operators", label: "Active Operators", defaultVisible: true },
  { key: "ssc_active", label: "SSC Active", defaultVisible: false },
  { key: "action_code", label: "Action Code", defaultVisible: true },
  { key: "action_date", label: "Action Date", defaultVisible: false },
  { key: "action_time", label: "Action Time", defaultVisible: false },
  { key: "comment", label: "Comment", defaultVisible: false },
  { key: "language_description", label: "Language", defaultVisible: false },
];

const STATUS_BADGE: Record<BUAConnectionStatus, { label: string; cls: string; dot: string }> = {
  ONLINE: {
    label: "Online",
    cls: "text-emerald-700",
    dot: "bg-emerald-500",
  },
  GOING_OFFLINE: {
    label: "Going Offline",
    cls: "text-amber-800",
    dot: "bg-amber-500",
  },
  OFFLINE: {
    label: "Offline",
    cls: "text-slate-600",
    dot: "bg-slate-400",
  },
};

const GROUP_TYPE_BADGE: Record<"DOMAIN" | BUAGroupType, { label: string; cls: string }> = {
  DOMAIN: { label: "Domain", cls: "text-[#287EAD]" },
  LIVE: { label: "Live", cls: "text-emerald-700" },
  STORE: { label: "Store", cls: "text-amber-800" },
  PACKED_STORE: { label: "Packed Store", cls: "text-purple-800" },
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
    return <span className="text-[11px] text-slate-500">Disabled</span>;
  }
  const connected = connectivity === "CONNECTED";
  return (
    <span
      title={display}
      className={clsx(
        "inline-flex items-center gap-1.5 text-[11px] font-medium",
        connected ? "text-emerald-700" : "text-amber-800",
      )}
    >
      <span className={clsx("h-1.5 w-1.5 rounded-full", connected ? "bg-emerald-500" : "bg-amber-500")} />
      {connected ? "Connected" : "Config Only"}
    </span>
  );
}

export default function BusinessUnitAdminPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { user, logout } = useAuthStore();
  const canManageUsers = user?.role === "platform_admin" || user?.role === "admin";
  const sessionKeyRef = useRef<string>(getOrCreateTabSessionKey());
  const { toasts, push: pushToast, dismiss: dismissToast } = useToast();

  const [dashboard, setDashboard] = useState<BUADashboardResponse | null>(null);
  const [selectedOrgId, setSelectedOrgId] = useState<string>("");
  const [selectedGroupId, setSelectedGroupId] = useState<string>("");
  const [viewLevel, setViewLevel] = useState<ViewLevel>("domains");
  const [activeNav, setActiveNav] = useState<"directory" | "audit" | "jobs">(
    searchParams.get("view") === "audit"
      ? "audit"
      : searchParams.get("view") === "jobs"
      ? "jobs"
      : "directory",
  );
  const [loading, setLoading] = useState(true);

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
  const [statusTarget, setStatusTarget] = useState<StatusTarget | null>(null);
  const [reportTarget, setReportTarget] = useState<ReportTargetSpec | null>(null);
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
  const [moveBuTarget, setMoveBuTarget] = useState<{
    unit: BUABusinessUnitNode;
    groups: BUAGroupNode[];
  } | null>(null);
  const [syncTarget, setSyncTarget] = useState<{
    entityType: "GROUP" | "BUSINESS_UNIT";
    id: string;
    code: string;
    name: string;
    groupType?: string;
  } | null>(null);
  const [archiveTarget, setArchiveTarget] = useState<{
    id: string;
    code: string;
    name: string;
  } | null>(null);
  const [packTarget, setPackTarget] = useState<{
    entityType: "GROUP" | "BUSINESS_UNIT";
    sourceGroup: BUAGroupNode;
    initialUnit?: BUABusinessUnitNode;
  } | null>(null);
  const [convertLiveGroup, setConvertLiveGroup] = useState<BUAGroupNode | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<{
    id: string;
    code: string;
    name: string;
  } | null>(null);
  const [advancedModal, setAdvancedModal] = useState<{
    open: boolean;
    tab: AdvancedTabKey;
    scopeType: "DOMAIN" | "GROUP" | "BUSINESS_UNIT";
    groupId: string;
    buId: string;
  }>({
    open: false,
    tab: "integrity",
    scopeType: "DOMAIN",
    groupId: "",
    buId: "",
  });
  const [sessionContext, setSessionContext] = useState<BUASessionContext | null>(null);
  const [domainAddressesModal, setDomainAddressesModal] = useState<{
    open: boolean;
    addresses: BUAAddressRecord[];
  }>({ open: false, addresses: [] });

  const [auditLogs, setAuditLogs] = useState<BUAAuditLogEntry[]>([]);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditEntityFilter, setAuditEntityFilter] = useState<string>("");
  const [auditSearch, setAuditSearch] = useState("");
  const [auditEntityType, setAuditEntityType] = useState("ALL");
  const [auditGroupCode, setAuditGroupCode] = useState("");
  const [auditTargetBuCode, setAuditTargetBuCode] = useState("");
  const [auditActionCode, setAuditActionCode] = useState("");
  const [auditResultFilter, setAuditResultFilter] = useState("ALL");
  const [auditDateFrom, setAuditDateFrom] = useState("");
  const [auditDateTo, setAuditDateTo] = useState("");
  const [auditPage, setAuditPage] = useState(1);
  const [auditTotalCount, setAuditTotalCount] = useState(0);
  const [auditTotalPages, setAuditTotalPages] = useState(1);
  const [selectedAuditEntry, setSelectedAuditEntry] = useState<BUAAuditLogEntry | null>(null);

  // Operation Jobs Monitor state
  const [jobsList, setJobsList] = useState<BUAOperationJob[]>([]);
  const [jobsLoading, setJobsLoading] = useState(false);
  const [jobsOpTypeFilter, setJobsOpTypeFilter] = useState("ALL");
  const [jobsStatusFilter, setJobsStatusFilter] = useState("ALL");
  const [jobsSearch, setJobsSearch] = useState("");
  const [jobsAutoRefresh, setJobsAutoRefresh] = useState(false);
  const [selectedJobDetail, setSelectedJobDetail] = useState<BUAOperationJob | null>(null);

  const fetchDashboard = useCallback(async () => {
    setLoading(true);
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
      try {
        const ctxResp = await buaAPI.getSessionContext(selectedOrgId || data.selected_organization_id);
        setSessionContext(ctxResp.data);
      } catch {
        setSessionContext(null);
      }
    } catch (err: any) {
      if (err.response?.status === 401) {
        logout();
        navigate("/login");
        return;
      }
      pushToast(err.response?.data?.detail || "Failed to load Business Unit Administration.", "error");
    } finally {
      setLoading(false);
    }
  }, [selectedOrgId, search, groupTypeFilter, statusFilter, syncFilter, ordering, page, pageSize, logout, navigate, pushToast]);

  const fetchAuditLogs = useCallback(async (entityId?: string) => {
    setAuditLoading(true);
    try {
      const { data } = await buaAPI.getAuditLogs({
        organization_id: selectedOrgId || undefined,
        entity_id: entityId || undefined,
        entity_type: auditEntityType !== "ALL" ? auditEntityType : undefined,
        group_code: auditGroupCode.trim() || undefined,
        target_bu_code: auditTargetBuCode.trim() || undefined,
        action_code: auditActionCode.trim() || undefined,
        result: auditResultFilter !== "ALL" ? auditResultFilter : undefined,
        date_from: auditDateFrom || undefined,
        date_to: auditDateTo || undefined,
        search: auditSearch.trim() || undefined,
        page: auditPage,
        page_size: 25,
      });
      setAuditLogs(data.results || []);
      setAuditTotalCount(data.count || 0);
      setAuditTotalPages(data.total_pages || 1);
    } catch (err: any) {
      pushToast(err.response?.data?.detail || "Failed to load audit history.", "error");
    } finally {
      setAuditLoading(false);
    }
  }, [
    selectedOrgId,
    auditEntityType,
    auditGroupCode,
    auditTargetBuCode,
    auditActionCode,
    auditResultFilter,
    auditDateFrom,
    auditDateTo,
    auditSearch,
    auditPage,
    pushToast,
  ]);

  const fetchJobs = useCallback(async () => {
    setJobsLoading(true);
    try {
      const { data } = await buaAPI.listJobs(
        selectedOrgId || undefined,
        jobsOpTypeFilter !== "ALL" ? jobsOpTypeFilter : undefined,
        {
          status: jobsStatusFilter !== "ALL" ? jobsStatusFilter : undefined,
          search: jobsSearch.trim() || undefined,
          page_size: 50,
        },
      );
      setJobsList(data.results || []);
    } catch (err: any) {
      pushToast(err.response?.data?.detail || "Failed to load operation jobs.", "error");
    } finally {
      setJobsLoading(false);
    }
  }, [selectedOrgId, jobsOpTypeFilter, jobsStatusFilter, jobsSearch, pushToast]);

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
        .catch(() => {});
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
    if (activeNav === "audit" && dashboard?.permissions.can_view_audit) {
      void fetchAuditLogs(auditEntityFilter || undefined);
    }
  }, [activeNav, auditEntityFilter, dashboard?.permissions.can_view_audit, fetchAuditLogs]);

  useEffect(() => {
    if (activeNav === "jobs" && dashboard?.permissions.can_view_jobs) {
      void fetchJobs();
    }
  }, [activeNav, dashboard?.permissions.can_view_jobs, fetchJobs]);

  useEffect(() => {
    if (activeNav !== "jobs" || !jobsAutoRefresh) return;
    const t = window.setInterval(() => {
      void fetchJobs();
    }, 5000);
    return () => window.clearInterval(t);
  }, [activeNav, jobsAutoRefresh, fetchJobs]);

  const domainsList = useMemo(
    () => (dashboard?.domains && dashboard.domains.length > 0 ? dashboard.domains : dashboard?.domain ? [dashboard.domain] : []),
    [dashboard],
  );

  const selectedGroup = useMemo(
    () => dashboard?.groups.find((g) => g.id === selectedGroupId) || null,
    [dashboard, selectedGroupId],
  );

  const filteredUnitsInGroup = useMemo(() => {
    if (!selectedGroup) return [];
    const q = search.trim().toLowerCase();
    return selectedGroup.business_units.filter((u) => {
      if (statusFilter !== "ALL" && u.status !== statusFilter) return false;
      if (syncFilter === "true" && !u.synchronisation_required) return false;
      if (syncFilter === "false" && u.synchronisation_required) return false;
      if (q) {
        const hay = `${u.code} ${u.name} ${u.description || ""} ${u.lookup_code || ""} ${u.short_heading || ""} ${u.comment || ""} ${u.action_code || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [selectedGroup, search, statusFilter, syncFilter]);

  const visibleColumnsList = useMemo(
    () => ALL_COLUMNS.filter((c) => visibleCols[c.key]),
    [visibleCols],
  );

  const handleSelectDomain = (orgId: string) => {
    setSelectedOrgId(orgId);
    setSelectedGroupId("");
    setSearch("");
    setPage(1);
    setViewLevel("groups");
  };

  const handleSelectGroup = (groupId: string) => {
    setSelectedGroupId(groupId);
    setSearch("");
    setViewLevel("units");
  };

  const openReportForRow = (row: BUADomainNode | BUAGroupNode | BUABusinessUnitNode) => {
    const orgId =
      row.entity_type === "DOMAIN"
        ? row.organization_id
        : selectedOrgId || dashboard?.selected_organization_id;
    if (row.entity_type === "DOMAIN") {
      setReportTarget({
        organizationId: orgId,
        scopeType: "DOMAIN",
        label: row.name,
      });
      return;
    }
    if (row.entity_type === "GROUP") {
      setReportTarget({
        organizationId: orgId,
        scopeType: "GROUP",
        groupId: row.id,
        label: `${row.business_unit_code} — ${row.name}`,
      });
      return;
    }
    setReportTarget({
      organizationId: orgId,
      scopeType: "BUSINESS_UNIT",
      businessUnitId: row.id,
      label: `${row.business_unit_code} — ${row.name}`,
    });
  };

  const openMoveBusinessUnitModal = async (unit: BUABusinessUnitNode) => {
    try {
      const orgId = selectedOrgId || dashboard?.selected_organization_id;
      const { data } = await buaAPI.listGroups(orgId);
      setMoveBuTarget({ unit, groups: data.results || [] });
    } catch {
      pushToast("Failed to load destination groups for Move.", "error");
    }
  };

  const openCreateBusinessUnitModal = async (initialGroupId?: string) => {
    try {
      const orgId = selectedOrgId || dashboard?.selected_organization_id;
      const { data } = await buaAPI.listGroups(orgId);
      const allGroups = data.results || [];
      if (allGroups.length === 0) {
        pushToast("Create a Business Unit Group before creating a Business Unit.", "warning");
        return;
      }
      setCreateBuModal({ open: true, initialGroupId, groups: allGroups });
    } catch {
      pushToast("Failed to load Business Unit Groups.", "error");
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
        pushToast("No source Business Units available to copy.", "warning");
        return;
      }
      setCopyBuModal({ open: true, sourceUnitId, groups: allGroups, units: allUnits });
    } catch {
      pushToast("Failed to load groups and business units for copy.", "error");
    }
  };

  const navItems: BUANavItem[] = useMemo(() => {
    const items: BUANavItem[] = [
      { id: "directory", label: "BU Directory", icon: <Building2 className="h-4 w-4" /> },
    ];
    if (dashboard?.permissions.can_view_jobs) {
      items.push({ id: "jobs", label: "Operation Jobs", icon: <ListChecks className="h-4 w-4" /> });
    }
    if (dashboard?.permissions.can_view_audit) {
      items.push({ id: "audit", label: "Audit History", icon: <History className="h-4 w-4" /> });
    }
    if (canManageUsers) {
      items.push({ id: "users", label: "Users", icon: <Users className="h-4 w-4" />, to: "/users" });
    }
    return items;
  }, [dashboard?.permissions.can_view_audit, dashboard?.permissions.can_view_jobs, canManageUsers]);

  const renderCell = (
    colKey: ColumnKey,
    row: BUADomainNode | BUAGroupNode | BUABusinessUnitNode,
  ) => {
    switch (colKey) {
      case "code":
        return (
          <span className="font-mono text-xs font-semibold text-[#1F1F1F]">
            {row.business_unit_code}
          </span>
        );

      case "name":
        return (
          <div className="min-w-[150px]">
            <span className="block text-sm font-medium text-[#1F1F1F]">{row.name}</span>
            {row.entity_type === "DOMAIN" && (
              <span className="text-[11px] text-[#5F6368]">
                {row.organization_name} • {row.group_count ?? 0} groups • {row.business_unit_count ?? 0} units
              </span>
            )}
            {row.entity_type === "GROUP" && (
              <span className="text-[11px] text-[#5F6368]">
                {row.business_unit_count} / {row.max_business_units} business units
              </span>
            )}
            {row.entity_type === "BUSINESS_UNIT" && (
              <span className="text-[11px] text-[#5F6368]">
                Setup: {row.setup_status_display}
                {row.lookup_code ? ` • Lookup: ${row.lookup_code}` : ""}
                {row.has_posted_transactions ? " • Posted Records" : ""}
              </span>
            )}
          </div>
        );

      case "group":
        return <span className="text-xs text-[#444746]">{row.business_unit_group}</span>;

      case "group_type": {
        const badge = GROUP_TYPE_BADGE[row.group_type];
        return <span className={clsx("text-xs font-semibold", badge.cls)}>{badge.label}</span>;
      }

      case "status": {
        const badge = STATUS_BADGE[row.status];
        return (
          <span className={clsx("inline-flex items-center gap-1.5 text-xs font-semibold", badge.cls)}>
            <span className={clsx("h-1.5 w-1.5 rounded-full", badge.dot)} />
            {badge.label}
          </span>
        );
      }

      case "sync_required":
        return row.synchronisation_required ? (
          <span
            title={row.sync_reason || "Domain synchronization required"}
            className="inline-flex items-center gap-1 text-xs font-semibold text-amber-800"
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
              "inline-flex items-center gap-1 text-xs font-semibold",
              row.active_operators > 0 ? "text-[#287EAD]" : "text-slate-500",
            )}
          >
            <Activity className="h-3 w-3" />
            {row.active_operators}
          </span>
        );

      case "ssc_active":
        return renderSSCBadge(row.ssc_active, row.ssc_connectivity_status, row.ssc_connectivity_display);

      case "action_code":
        return <span className="font-mono text-xs text-[#444746]">{row.action_code || "—"}</span>;

      case "action_date":
        return <span className="whitespace-nowrap text-xs text-[#5F6368]">{row.action_date || "—"}</span>;

      case "action_time":
        return <span className="whitespace-nowrap font-mono text-xs text-[#5F6368]">{row.action_time || "—"}</span>;

      case "comment":
        return (
          <span className="block max-w-[220px] truncate text-xs text-[#5F6368]" title={row.comment}>
            {row.comment || "—"}
          </span>
        );

      case "language_description":
        return <span className="text-xs text-[#5F6368]">{row.language_description}</span>;
    }
  };

  const renderRowActions = (row: BUADomainNode | BUAGroupNode | BUABusinessUnitNode) => {
    const allowed = new Set(row.allowed_actions || []);
    return (
      <div className="flex items-center justify-end gap-1.5" onClick={(e) => e.stopPropagation()}>
        {row.entity_type === "DOMAIN" && (
          <button
            type="button"
            onClick={() => handleSelectDomain(row.organization_id)}
            className="inline-flex items-center gap-1 bg-[#287EAD] px-2.5 py-1 text-[11px] font-semibold text-white transition-colors hover:bg-[#1f6a92]"
          >
            Groups
            <ChevronRight className="h-3 w-3" />
          </button>
        )}

        {row.entity_type === "GROUP" && (
          <button
            type="button"
            onClick={() => handleSelectGroup(row.id)}
            className="inline-flex items-center gap-1 bg-[#287EAD] px-2.5 py-1 text-[11px] font-semibold text-white transition-colors hover:bg-[#1f6a92]"
          >
            Units
            <ChevronRight className="h-3 w-3" />
          </button>
        )}

        {row.entity_type === "GROUP" && (allowed.has("amend") || allowed.has("rename")) && (
          <button
            type="button"
            onClick={() => setGroupModal({ open: true, group: row })}
            className="inline-flex items-center gap-1 border border-[#C8CDD2] bg-white px-2.5 py-1 text-[11px] font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
            title="Amend / Rename Group"
          >
            <Pencil className="h-3 w-3" />
            <span>Amend</span>
          </button>
        )}

        {row.entity_type === "BUSINESS_UNIT" && (
          <button
            type="button"
            onClick={() => navigate(`/bua/units/${row.id}/setup`)}
            className="inline-flex items-center gap-1 bg-[#287EAD] px-2.5 py-1 text-[11px] font-semibold text-white transition-colors hover:bg-[#1f6a92]"
            title="Open Business Unit Setup"
          >
            <FolderOpen className="h-3 w-3" />
            <span>Open</span>
          </button>
        )}

        {allowed.has("copy") && row.entity_type === "BUSINESS_UNIT" && (
          <button
            type="button"
            onClick={() => void openCopyBusinessUnitModal(row.id)}
            className="border border-[#C8CDD2] bg-white p-1.5 text-[#444746] hover:bg-[#F6F8FC] hover:text-[#1F1F1F]"
            title="Copy Business Unit"
          >
            <Copy className="h-3.5 w-3.5" />
          </button>
        )}

        {allowed.has("move") && row.entity_type === "BUSINESS_UNIT" && (
          <button
            type="button"
            onClick={() => void openMoveBusinessUnitModal(row)}
            className="border border-[#C8CDD2] bg-white p-1.5 text-[#444746] hover:bg-[#F6F8FC] hover:text-[#1F1F1F]"
            title="Move Business Unit Between Groups"
          >
            <ArrowRightLeft className="h-3.5 w-3.5" />
          </button>
        )}

        {allowed.has("status") && row.entity_type !== "DOMAIN" && (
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
            className="border border-[#C8CDD2] bg-white px-2.5 py-1 text-[11px] font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
            title="Change connection status"
          >
            Status
          </button>
        )}

        {allowed.has("synchronize") && row.entity_type !== "DOMAIN" && (
          <button
            type="button"
            onClick={() =>
              setSyncTarget({
                entityType: row.entity_type as "GROUP" | "BUSINESS_UNIT",
                id: row.id,
                code: row.business_unit_code,
                name: row.name,
                groupType: row.group_type,
              })
            }
            className={clsx(
              "inline-flex items-center gap-1 border px-2.5 py-1 text-[11px] font-medium",
              row.synchronisation_required
                ? "border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100"
                : "border-[#C8CDD2] bg-white text-[#1F1F1F] hover:bg-[#F6F8FC]",
            )}
            title="Synchronize with Domain"
          >
            <RefreshCw className="h-3 w-3" />
            <span>Sync</span>
          </button>
        )}

        {allowed.has("archive") && row.entity_type === "BUSINESS_UNIT" && (
          <button
            type="button"
            onClick={() =>
              setArchiveTarget({
                id: row.id,
                code: row.business_unit_code,
                name: row.name,
              })
            }
            className="inline-flex items-center gap-1 border border-[#C8CDD2] bg-white px-2.5 py-1 text-[11px] font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
            title="Business Unit Archiving & History"
          >
            <Archive className="h-3 w-3" />
            <span>Archive</span>
          </button>
        )}

        {allowed.has("pack") && row.entity_type !== "DOMAIN" && (
          <button
            type="button"
            onClick={() => {
              if (row.entity_type === "GROUP") {
                setPackTarget({ entityType: "GROUP", sourceGroup: row });
              } else {
                const parentGrp = dashboard?.groups.find((g) => g.id === row.group_id);
                if (parentGrp) {
                  setPackTarget({ entityType: "BUSINESS_UNIT", sourceGroup: parentGrp, initialUnit: row });
                }
              }
            }}
            className="inline-flex items-center gap-1 border border-[#C8CDD2] bg-white px-2.5 py-1 text-[11px] font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
            title="Pack Business Unit(s) into Store / Packed Store"
          >
            <Package className="h-3 w-3" />
            <span>Pack</span>
          </button>
        )}

        {allowed.has("convert_to_live") && row.entity_type === "GROUP" && (
          <button
            type="button"
            onClick={() => setConvertLiveGroup(row)}
            className="inline-flex items-center gap-1 border border-emerald-300 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100"
            title="Convert Store / Packed Store Group to Live"
          >
            <ArrowUpRight className="h-3 w-3" />
            <span>Convert to Live</span>
          </button>
        )}

        {allowed.has("delete") && row.entity_type === "BUSINESS_UNIT" && (
          <button
            type="button"
            onClick={() =>
              setDeleteTarget({
                id: row.id,
                code: row.business_unit_code,
                name: row.name,
              })
            }
            className="border border-red-200 bg-white p-1.5 text-red-700 hover:bg-red-50"
            title="Controlled Delete Business Unit"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        )}

        {dashboard?.permissions.can_access_advanced_admin && row.entity_type !== "DOMAIN" && (
          <button
            type="button"
            onClick={() =>
              setAdvancedModal({
                open: true,
                tab: "integrity",
                scopeType: row.entity_type === "GROUP" ? "GROUP" : "BUSINESS_UNIT",
                groupId: row.entity_type === "GROUP" ? row.id : row.group_id,
                buId: row.entity_type === "BUSINESS_UNIT" ? row.id : "",
              })
            }
            className="border border-[#C8CDD2] bg-white p-1.5 text-[#444746] hover:bg-[#F6F8FC] hover:text-[#287EAD]"
            title="Advanced Administration Tools"
          >
            <Wrench className="h-3.5 w-3.5" />
          </button>
        )}

        {allowed.has("report") && (
          <button
            type="button"
            onClick={() => openReportForRow(row)}
            className="border border-[#C8CDD2] bg-white p-1.5 text-[#444746] hover:bg-[#F6F8FC] hover:text-[#1F1F1F]"
            title="Generate BUA Report (Preview / Print / PDF / Excel)"
          >
            <FileBarChart2 className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    );
  };

  return (
    <BUALayout
      title="Business Unit Administration"
      subtitle={
        activeNav === "audit"
          ? "Audit Trail & BUA History"
          : activeNav === "jobs"
          ? "Operation Jobs Monitor"
          : viewLevel === "domains"
          ? "Domains"
          : viewLevel === "groups"
          ? dashboard?.domain.name
          : selectedGroup?.name
      }
      navItems={navItems}
      activeId={activeNav}
      onSelectNav={(id) => {
        if (id === "directory" || id === "audit" || id === "jobs") setActiveNav(id);
      }}
      headerActions={
        <span className="hidden rounded-full bg-[#E9EEF6] px-3 py-1 text-[11px] font-medium text-[#444746] md:inline-flex">
          Active Operators: {dashboard?.summary.domain_active_operators ?? 0}
        </span>
      }
    >
      <ToastContainer toasts={toasts} onDismiss={dismissToast} />

      <div className="mx-auto max-w-[1360px] space-y-5">
        {/* Default BU Fallback, Setup-Readiness & All-Groups-Offline Controlled Banner */}
        {sessionContext && (sessionContext.all_units_offline || sessionContext.all_online_unready || sessionContext.fallback_required) && (
          <div className="flex flex-wrap items-center justify-between gap-3 border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs text-amber-900">
            <div className="space-y-0.5">
              <div className="font-semibold">
                {sessionContext.all_units_offline
                  ? "All Business Units Offline"
                  : sessionContext.all_online_unready
                  ? "Online Units Pending Operational Readiness"
                  : "Default Business Unit Unavailable"}
              </div>
              <div>{sessionContext.banner_message}</div>
            </div>
            <div className="flex items-center gap-2">
              {sessionContext.available_online_units.length > 0 && (
                <CustomListbox
                  ariaLabel="Switch default online business unit"
                  className="w-64"
                  value={sessionContext.default_business_unit?.usable ? sessionContext.default_business_unit.id : ""}
                  placeholder="Select Online fallback BU..."
                  options={sessionContext.available_online_units.map((u) => ({
                    value: u.id,
                    label: `${u.code} — ${u.name} (${u.group_name})`,
                  }))}
                  onChange={async (buId) => {
                    try {
                      const resp = await buaAPI.setDefaultBusinessUnit({
                        organization_id: selectedOrgId || dashboard?.selected_organization_id,
                        default_business_unit_id: buId,
                      });
                      setSessionContext(resp.data);
                      pushToast("Updated default Business Unit.", "success");
                    } catch {
                      pushToast("Failed to update default Business Unit.", "error");
                    }
                  }}
                />
              )}
              {(sessionContext.all_units_offline || sessionContext.all_online_unready) && !sessionContext.can_continue_in_bua && (
                <button
                  type="button"
                  onClick={() => {
                    logout();
                    navigate("/login");
                  }}
                  className="border border-amber-400 bg-white px-3 py-1.5 font-semibold text-amber-900 hover:bg-amber-100"
                >
                  Sign Out
                </button>
              )}
            </div>
          </div>
        )}

        {activeNav === "jobs" ? (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#C8CDD2] pb-4">
              <div>
                <span className="text-[11px] font-semibold uppercase tracking-wider text-[#5F6368]">
                  Background Processing Monitor
                </span>
                <h1 className="mt-0.5 text-xl font-semibold text-[#1F1F1F]">
                  BUA Operation Jobs
                </h1>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <label className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs text-[#444746]">
                  <input
                    type="checkbox"
                    checked={jobsAutoRefresh}
                    onChange={(e) => setJobsAutoRefresh(e.target.checked)}
                    className="accent-[#287EAD]"
                  />
                  <span>Auto-Refresh (5s)</span>
                </label>
                <button
                  type="button"
                  onClick={() => void fetchJobs()}
                  className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Refresh
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-2 md:grid-cols-3">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-[#5F6368]" />
                <input
                  type="text"
                  value={jobsSearch}
                  onChange={(e) => setJobsSearch(e.target.value)}
                  placeholder="Search target code, stage, comment..."
                  className="w-full border border-[#C8CDD2] bg-white py-1.5 pl-8 pr-3 text-xs focus:border-[#287EAD] focus:outline-none"
                />
              </div>
              <CustomListbox
                ariaLabel="Filter Operation Type"
                value={jobsOpTypeFilter}
                options={[
                  { value: "ALL", label: "All Operation Types" },
                  { value: "SYNC", label: "Synchronization" },
                  { value: "ARCHIVE", label: "Archive" },
                  { value: "ARCHIVE_DELETE", label: "Archive Delete Only" },
                  { value: "PACK", label: "Pack Unit/Group" },
                  { value: "CONVERT_GROUP", label: "Convert Store to Live" },
                  { value: "DELETE_BU", label: "Delete Business Unit" },
                  { value: "INTEGRITY_CHECK", label: "Referential Integrity" },
                  { value: "ENABLE_CONSTRAINTS", label: "Trusted Constraints" },
                  { value: "CLEAR_WORK_TABLES", label: "Clear Work Tables" },
                  { value: "HOUSEKEEPING", label: "Housekeeping" },
                  { value: "AMEND_BASE_LANGUAGE", label: "Amend Base Language" },
                  { value: "UPDATE_BASE_LANGUAGE", label: "Update Base Descriptions" },
                  { value: "RECREATE_FOREIGN_KEYS", label: "Recreate Foreign Keys" },
                ]}
                onChange={setJobsOpTypeFilter}
              />
              <CustomListbox
                ariaLabel="Filter Job Status"
                value={jobsStatusFilter}
                options={[
                  { value: "ALL", label: "All Statuses" },
                  { value: "RUNNING", label: "Running" },
                  { value: "COMPLETED", label: "Completed" },
                  { value: "COMPLETED_WITH_ERRORS", label: "Completed with Errors" },
                  { value: "COMPLETED_WITH_EXCLUSIONS", label: "Completed with Exclusions" },
                  { value: "FAILED", label: "Failed" },
                  { value: "CANCELLED", label: "Cancelled" },
                ]}
                onChange={setJobsStatusFilter}
              />
            </div>

            {jobsLoading ? (
              <div className="py-12 text-center text-sm text-[#5F6368]">Loading operation jobs...</div>
            ) : jobsList.length === 0 ? (
              <div className="border border-dashed border-[#C8CDD2] bg-white py-12 text-center text-sm text-[#5F6368]">
                No matching BUA operation jobs found.
              </div>
            ) : (
              <div className="overflow-x-auto border border-[#C8CDD2] bg-white">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase tracking-wider text-[#5F6368]">
                    <tr>
                      <th className="px-4 py-2.5">Created</th>
                      <th className="px-4 py-2.5">Operation</th>
                      <th className="px-4 py-2.5">Target</th>
                      <th className="px-4 py-2.5">Stage / Progress</th>
                      <th className="px-4 py-2.5">Counts</th>
                      <th className="px-4 py-2.5">Status</th>
                      <th className="px-4 py-2.5">Requested By</th>
                      <th className="px-4 py-2.5 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E3E8EF]">
                    {jobsList.map((job) => {
                      const canRetry = [
                        "HOUSEKEEPING",
                        "INTEGRITY_CHECK",
                        "ENABLE_CONSTRAINTS",
                        "RECREATE_FOREIGN_KEYS",
                      ].includes(job.operation_type);
                      return (
                        <tr key={job.id} className="hover:bg-[#F6F8FC]/70">
                          <td className="whitespace-nowrap px-4 py-2.5 font-mono text-[#5F6368]">
                            {new Date(job.created_at).toLocaleString()}
                          </td>
                          <td className="px-4 py-2.5 font-medium text-[#1F1F1F]">{job.operation_type}</td>
                          <td className="px-4 py-2.5 font-mono text-[#287EAD]">
                            {job.entity_code_snapshot || "DOMAIN"}
                          </td>
                          <td className="min-w-[160px] px-4 py-2.5">
                            <div className="text-[11px] text-[#444746]">{job.stage}</div>
                            <div className="mt-1 h-1.5 w-full bg-[#E3E8EF]">
                              <div
                                className="h-1.5 bg-[#287EAD]"
                                style={{ width: `${Math.min(100, Math.max(0, job.progress_percent))}%` }}
                              />
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-4 py-2.5 font-mono text-[11px] text-[#5F6368]">
                            {job.records_succeeded}/{job.records_total} ok
                            {job.records_failed > 0 && (
                              <span className="ml-1 text-red-700">({job.records_failed} err)</span>
                            )}
                          </td>
                          <td className="px-4 py-2.5">
                            <span
                              className={clsx(
                                "font-semibold",
                                job.status === "COMPLETED"
                                  ? "text-emerald-700"
                                  : job.status === "FAILED" || job.status === "COMPLETED_WITH_ERRORS"
                                  ? "text-red-700"
                                  : "text-[#287EAD]",
                              )}
                            >
                              {job.status_display || job.status}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 text-[#5F6368]">{job.requested_by_email || "system"}</td>
                          <td className="px-4 py-2.5 text-right">
                            <div className="inline-flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => setSelectedJobDetail(job)}
                                className="border border-[#C8CDD2] bg-white px-2 py-1 text-[11px] hover:bg-[#F6F8FC]"
                                title="Inspect Job Summary"
                              >
                                <Eye className="h-3.5 w-3.5" />
                              </button>
                              {canRetry && dashboard?.permissions.can_access_advanced_admin && (
                                <button
                                  type="button"
                                  onClick={async () => {
                                    try {
                                      await buaAPI.retryJob(job.id);
                                      pushToast(`Retried ${job.operation_type} successfully.`, "success");
                                      void fetchJobs();
                                    } catch (err: any) {
                                      pushToast(err.response?.data?.detail || "Retry failed.", "error");
                                    }
                                  }}
                                  className="border border-[#287EAD] bg-white px-2 py-1 text-[11px] font-semibold text-[#287EAD] hover:bg-[#F0F7FB]"
                                  title="Re-run Maintenance Job"
                                >
                                  <RotateCcw className="h-3.5 w-3.5" />
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        ) : activeNav === "audit" ? (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#C8CDD2] pb-4">
              <div>
                <span className="text-[11px] font-semibold uppercase tracking-wider text-[#5F6368]">
                  Durable BUA History & Audit Trail
                </span>
                <h1 className="mt-0.5 text-xl font-semibold text-[#1F1F1F]">
                  Immutable BUA Action Log ({auditTotalCount})
                </h1>
              </div>
              <div className="flex items-center gap-2">
                {(auditEntityFilter ||
                  auditSearch ||
                  auditEntityType !== "ALL" ||
                  auditGroupCode ||
                  auditTargetBuCode ||
                  auditActionCode ||
                  auditResultFilter !== "ALL" ||
                  auditDateFrom ||
                  auditDateTo) && (
                  <button
                    type="button"
                    onClick={() => {
                      setAuditEntityFilter("");
                      setAuditSearch("");
                      setAuditEntityType("ALL");
                      setAuditGroupCode("");
                      setAuditTargetBuCode("");
                      setAuditActionCode("");
                      setAuditResultFilter("ALL");
                      setAuditDateFrom("");
                      setAuditDateTo("");
                      setAuditPage(1);
                    }}
                    className="border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs font-medium text-[#444746] hover:bg-[#F6F8FC]"
                  >
                    Reset Filters
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => void fetchAuditLogs(auditEntityFilter || undefined)}
                  className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Refresh
                </button>
              </div>
            </div>

            {/* Enhanced BUA History Filter Bar */}
            <div className="grid grid-cols-1 gap-2 border border-[#C8CDD2] bg-[#F8FAFC] p-3 md:grid-cols-4 lg:grid-cols-7">
              <div className="relative md:col-span-2">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-[#5F6368]" />
                <input
                  type="text"
                  value={auditSearch}
                  onChange={(e) => {
                    setAuditSearch(e.target.value);
                    setAuditPage(1);
                  }}
                  placeholder="Search code, operator, description, env..."
                  className="w-full border border-[#C8CDD2] bg-white py-1.5 pl-8 pr-2.5 text-xs focus:border-[#287EAD] focus:outline-none"
                />
              </div>
              <CustomListbox
                ariaLabel="Entity Type Filter"
                value={auditEntityType}
                options={[
                  { value: "ALL", label: "All Entities" },
                  { value: "BUSINESS_UNIT", label: "Business Unit" },
                  { value: "GROUP", label: "Group" },
                  { value: "DOMAIN", label: "Domain" },
                  { value: "SYNCHRONIZATION", label: "Synchronization" },
                  { value: "ARCHIVE", label: "Archive" },
                  { value: "PACK", label: "Pack" },
                  { value: "CONVERT_GROUP", label: "Store Convert" },
                  { value: "LANGUAGE", label: "Base Language" },
                  { value: "MAINTENANCE", label: "Advanced Maint." },
                ]}
                onChange={(v) => {
                  setAuditEntityType(v);
                  setAuditPage(1);
                }}
              />
              <input
                type="text"
                value={auditGroupCode}
                onChange={(e) => {
                  setAuditGroupCode(e.target.value.toUpperCase());
                  setAuditPage(1);
                }}
                placeholder="Group Code..."
                className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs uppercase focus:border-[#287EAD] focus:outline-none"
              />
              <input
                type="text"
                value={auditTargetBuCode}
                onChange={(e) => {
                  setAuditTargetBuCode(e.target.value.toUpperCase());
                  setAuditPage(1);
                }}
                placeholder="Target BU..."
                className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs uppercase focus:border-[#287EAD] focus:outline-none"
              />
              <input
                type="text"
                value={auditActionCode}
                onChange={(e) => {
                  setAuditActionCode(e.target.value.toUpperCase());
                  setAuditPage(1);
                }}
                placeholder="Action Code..."
                className="border border-[#C8CDD2] bg-white px-2.5 py-1.5 text-xs uppercase focus:border-[#287EAD] focus:outline-none"
              />
              <CustomListbox
                ariaLabel="Result Filter"
                value={auditResultFilter}
                options={[
                  { value: "ALL", label: "All Results" },
                  { value: "SUCCESS", label: "Success" },
                  { value: "FAILURE", label: "Failure" },
                  { value: "BLOCKED", label: "Blocked" },
                ]}
                onChange={(v) => {
                  setAuditResultFilter(v);
                  setAuditPage(1);
                }}
              />
              <div className="flex items-center gap-1.5 md:col-span-2">
                <input
                  type="date"
                  value={auditDateFrom}
                  onChange={(e) => {
                    setAuditDateFrom(e.target.value);
                    setAuditPage(1);
                  }}
                  title="From Date"
                  className="w-full border border-[#C8CDD2] bg-white px-2 py-1 text-xs focus:border-[#287EAD] focus:outline-none"
                />
                <span className="text-xs text-[#5F6368]">to</span>
                <input
                  type="date"
                  value={auditDateTo}
                  onChange={(e) => {
                    setAuditDateTo(e.target.value);
                    setAuditPage(1);
                  }}
                  title="To Date"
                  className="w-full border border-[#C8CDD2] bg-white px-2 py-1 text-xs focus:border-[#287EAD] focus:outline-none"
                />
              </div>
            </div>

            {auditLoading ? (
              <div className="py-12 text-center text-sm text-[#5F6368]">Loading audit history...</div>
            ) : auditLogs.length === 0 ? (
              <div className="border border-dashed border-[#C8CDD2] bg-white py-12 text-center text-sm text-[#5F6368]">
                No audit entries match the current filters.
              </div>
            ) : (
              <div className="space-y-2">
                <div className="overflow-x-auto border border-[#C8CDD2] bg-white">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase tracking-wider text-[#5F6368]">
                      <tr>
                        <th className="px-4 py-2.5">Date / Time</th>
                        <th className="px-4 py-2.5">Entity</th>
                        <th className="px-4 py-2.5">Group / Target</th>
                        <th className="px-4 py-2.5">Action Code</th>
                        <th className="px-4 py-2.5">Description</th>
                        <th className="px-4 py-2.5">Operator</th>
                        <th className="px-4 py-2.5">Result</th>
                        <th className="px-4 py-2.5 text-right">Details</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E3E8EF]">
                      {auditLogs.map((entry) => (
                        <tr key={entry.id} className="hover:bg-[#F6F8FC]/70">
                          <td className="whitespace-nowrap px-4 py-2.5 font-mono text-[#5F6368]">
                            {entry.action_date} {entry.action_time}
                          </td>
                          <td className="px-4 py-2.5 font-medium text-[#1F1F1F]">
                            {entry.entity_type} ({entry.entity_code})
                            {entry.post_action_status && (
                              <span className="ml-1.5 text-[10px] font-semibold uppercase text-[#5F6368]">
                                [{entry.post_action_status}]
                              </span>
                            )}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[11px] text-[#5F6368]">
                            {entry.group_code_snapshot || "—"}
                            {entry.target_bu_code ? ` → ${entry.target_bu_code}` : ""}
                            {entry.target_group_code && !entry.target_bu_code ? ` → ${entry.target_group_code}` : ""}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[#287EAD]">{entry.action_code}</td>
                          <td className="px-4 py-2.5 text-[#444746]">{entry.action_description}</td>
                          <td className="px-4 py-2.5 text-[#5F6368]">
                            {entry.operator_email || "system"}
                            {entry.is_cross_organization && (
                              <span className="ml-1.5 text-[11px] font-semibold text-amber-800">
                                • Cross-Org
                              </span>
                            )}
                          </td>
                          <td className="px-4 py-2.5">
                            <span
                              className={clsx(
                                "text-xs font-semibold",
                                entry.result === "SUCCESS" ? "text-emerald-700" : "text-amber-800",
                              )}
                            >
                              {entry.result}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 text-right">
                            <button
                              type="button"
                              onClick={() => setSelectedAuditEntry(entry)}
                              className="border border-[#C8CDD2] bg-white p-1 text-[#444746] hover:bg-[#F6F8FC] hover:text-[#287EAD]"
                              title="Inspect Audit Payload"
                            >
                              <Eye className="h-3.5 w-3.5" />
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <div className="flex items-center justify-between text-xs text-[#5F6368]">
                  <span>
                    Page {auditPage} of {auditTotalPages} ({auditTotalCount} total records)
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={auditPage <= 1}
                      onClick={() => setAuditPage((p) => Math.max(1, p - 1))}
                      className="border border-[#C8CDD2] bg-white px-3 py-1 disabled:opacity-40"
                    >
                      Previous
                    </button>
                    <button
                      type="button"
                      disabled={auditPage >= auditTotalPages}
                      onClick={() => setAuditPage((p) => p + 1)}
                      className="border border-[#C8CDD2] bg-white px-3 py-1 disabled:opacity-40"
                    >
                      Next
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>
        ) : (
          <>
            {/* Minimalist Breadcrumb & Primary Action Header */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#C8CDD2] pb-4">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-1.5 text-xs text-[#5F6368]">
                  <button
                    type="button"
                    onClick={() => {
                      setViewLevel("domains");
                      setSelectedGroupId("");
                      setSearch("");
                    }}
                    className={clsx(
                      "hover:text-[#1F1F1F]",
                      viewLevel === "domains" && "font-semibold text-[#287EAD]",
                    )}
                  >
                    Domains
                  </button>
                  {viewLevel !== "domains" && dashboard && (
                    <>
                      <ChevronRight className="h-3.5 w-3.5" />
                      <button
                        type="button"
                        onClick={() => {
                          setViewLevel("groups");
                          setSelectedGroupId("");
                          setSearch("");
                        }}
                        className={clsx(
                          "hover:text-[#1F1F1F]",
                          viewLevel === "groups" && "font-semibold text-[#287EAD]",
                        )}
                      >
                        {dashboard.domain.name}
                      </button>
                    </>
                  )}
                  {viewLevel === "units" && selectedGroup && (
                    <>
                      <ChevronRight className="h-3.5 w-3.5" />
                      <span className="font-semibold text-[#287EAD]">{selectedGroup.name}</span>
                    </>
                  )}
                </div>

                <h1 className="text-xl font-semibold tracking-tight text-[#1F1F1F]">
                  {viewLevel === "domains"
                    ? "Select a Domain"
                    : viewLevel === "groups"
                    ? `${dashboard?.domain.name || "Domain"} — Business Unit Groups`
                    : `${selectedGroup?.name || "Group"} — Business Units`}
                </h1>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {viewLevel !== "domains" && (
                  <button
                    type="button"
                    onClick={() => {
                      if (viewLevel === "units") {
                        setViewLevel("groups");
                        setSelectedGroupId("");
                      } else {
                        setViewLevel("domains");
                      }
                      setSearch("");
                    }}
                    className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
                  >
                    <ArrowLeft className="h-3.5 w-3.5" />
                    Back
                  </button>
                )}

                {/* Domain Quick-Select Dropdown using CustomListbox */}
                {domainsList.length > 0 && (
                  <CustomListbox
                    ariaLabel="Select Domain"
                    className="w-56"
                    value={viewLevel === "domains" ? "" : selectedOrgId || dashboard?.selected_organization_id || ""}
                    placeholder="Jump to Domain..."
                    options={domainsList.map((d) => ({
                      value: d.organization_id,
                      label: `${d.name} (${d.organization_code})`,
                    }))}
                    onChange={(orgId) => handleSelectDomain(orgId)}
                  />
                )}

                {viewLevel === "groups" && dashboard && (
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        const { data } = await buaAPI.listAddresses({
                          organization_id: dashboard.selected_organization_id,
                        });
                        setDomainAddressesModal({ open: true, addresses: data.results || [] });
                      } catch {
                        pushToast("Failed to load Domain addresses.", "error");
                      }
                    }}
                    className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
                  >
                    <MapPin className="h-3.5 w-3.5 text-[#287EAD]" />
                    Addresses
                  </button>
                )}

                {viewLevel !== "domains" && dashboard?.permissions.can_generate_report && (
                  <button
                    type="button"
                    onClick={() =>
                      setReportTarget({
                        organizationId: selectedOrgId || dashboard?.selected_organization_id,
                        scopeType: viewLevel === "units" && selectedGroup ? "GROUP" : "DOMAIN",
                        groupId: viewLevel === "units" && selectedGroup ? selectedGroup.id : undefined,
                        groupType: groupTypeFilter,
                        statusFilter,
                        label:
                          viewLevel === "units" && selectedGroup
                            ? `${selectedGroup.code} — ${selectedGroup.name}`
                            : dashboard?.domain.name || "Domain",
                      })
                    }
                    className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
                    title="Generate scoped Business Unit Administration Report"
                  >
                    <FileBarChart2 className="h-3.5 w-3.5 text-[#287EAD]" />
                    Report
                  </button>
                )}

                {viewLevel !== "domains" && dashboard?.permissions.can_access_advanced_admin && (
                  <button
                    type="button"
                    onClick={() =>
                      setAdvancedModal({
                        open: true,
                        tab: "integrity",
                        scopeType: viewLevel === "units" && selectedGroup ? "GROUP" : "DOMAIN",
                        groupId: selectedGroup?.id || "",
                        buId: "",
                      })
                    }
                    className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
                    title="Open Advanced Business Unit Administration"
                  >
                    <Wrench className="h-3.5 w-3.5 text-[#287EAD]" />
                    Advanced
                  </button>
                )}

                {viewLevel === "groups" && dashboard?.permissions.can_create_group && (
                  <button
                    type="button"
                    onClick={() => setGroupModal({ open: true, group: null })}
                    className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-[#1f6a92]"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    New Group
                  </button>
                )}

                {viewLevel === "units" && dashboard?.permissions.can_create_bu && selectedGroup && (
                  <button
                    type="button"
                    disabled={selectedGroup.business_unit_count >= selectedGroup.max_business_units}
                    onClick={() => void openCreateBusinessUnitModal(selectedGroup.id)}
                    title={
                      selectedGroup.business_unit_count >= selectedGroup.max_business_units
                        ? "Group has reached the 100-business-unit limit"
                        : "Create Business Unit"
                    }
                    className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-[#1f6a92] disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    New Business Unit
                  </button>
                )}
              </div>
            </div>

            {/* Minimalist Filter & Column Toolbar (for Groups & Units levels) */}
            {viewLevel !== "domains" && (
              <div className="flex flex-wrap items-center justify-between gap-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="relative w-60">
                    <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#5F6368]" />
                    <input
                      type="text"
                      value={search}
                      onChange={(e) => {
                        setSearch(e.target.value);
                        setPage(1);
                      }}
                      placeholder={viewLevel === "groups" ? "Search groups..." : "Search units, code or lookup code..."}
                      className="w-full border border-[#C8CDD2] bg-white py-1.5 pl-8 pr-7 text-xs outline-none focus:border-[#287EAD]"
                    />
                    {search && (
                      <button
                        type="button"
                        onClick={() => {
                          setSearch("");
                          setPage(1);
                        }}
                        className="absolute right-2 top-1/2 -translate-y-1/2 text-[#5F6368] hover:text-[#1F1F1F]"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>

                  {viewLevel === "groups" && (
                    <CustomListbox
                      ariaLabel="Filter by group type"
                      className="w-40"
                      value={groupTypeFilter}
                      onChange={(val) => {
                        setGroupTypeFilter(val);
                        setPage(1);
                      }}
                      options={[
                        { value: "ALL", label: "All Group Types" },
                        { value: "LIVE", label: "Live" },
                        { value: "STORE", label: "Store" },
                        { value: "PACKED_STORE", label: "Packed Store" },
                      ]}
                    />
                  )}

                  {viewLevel === "units" && dashboard && dashboard.groups.length > 1 && (
                    <CustomListbox
                      ariaLabel="Switch group"
                      className="w-48"
                      value={selectedGroupId}
                      onChange={(gid) => handleSelectGroup(gid)}
                      options={dashboard.groups.map((g) => ({
                        value: g.id,
                        label: `${g.name} (${g.business_unit_count}/${g.max_business_units})`,
                      }))}
                    />
                  )}

                  <CustomListbox
                    ariaLabel="Filter by status"
                    className="w-36"
                    value={statusFilter}
                    onChange={(val) => {
                      setStatusFilter(val);
                      setPage(1);
                    }}
                    options={[
                      { value: "ALL", label: "All Statuses" },
                      { value: "ONLINE", label: "Online" },
                      { value: "GOING_OFFLINE", label: "Going Offline" },
                      { value: "OFFLINE", label: "Offline" },
                    ]}
                  />

                  <CustomListbox
                    ariaLabel="Filter by synchronization"
                    className="w-36"
                    value={syncFilter}
                    onChange={(val) => {
                      setSyncFilter(val);
                      setPage(1);
                    }}
                    options={[
                      { value: "ALL", label: "All Sync States" },
                      { value: "true", label: "Sync Required" },
                      { value: "false", label: "In Sync" },
                    ]}
                  />

                  <CustomListbox
                    ariaLabel="Sort order"
                    className="w-40"
                    value={ordering}
                    onChange={(val) => setOrdering(val)}
                    options={[
                      { value: "alpha", label: "Order: A → Z" },
                      { value: "-name", label: "Order: Z → A" },
                      { value: "status", label: "Order: Status" },
                    ]}
                  />
                </div>

                <div className="flex items-center gap-2">
                  <div className="relative">
                    <button
                      type="button"
                      onClick={() => setShowColumnMenu((v) => !v)}
                      className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
                    >
                      <Columns3 className="h-3.5 w-3.5 text-[#5F6368]" />
                      Columns
                    </button>
                    {showColumnMenu && (
                      <div className="absolute right-0 z-30 mt-1 w-56 border border-[#C8CDD2] bg-white p-2.5 shadow-lg">
                        <div className="mb-1.5 flex items-center justify-between border-b border-[#E3E8EF] pb-1 text-[11px] font-semibold uppercase text-[#5F6368]">
                          <span>Columns</span>
                          <button type="button" onClick={() => setShowColumnMenu(false)}>
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </div>
                        <div className="max-h-64 space-y-1 overflow-y-auto">
                          {ALL_COLUMNS.map((col) => (
                            <label
                              key={col.key}
                              className="flex cursor-pointer items-center gap-2 px-1.5 py-1 text-xs text-[#1F1F1F] hover:bg-[#F6F8FC]"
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
                              <span className={col.locked ? "text-[#9AA0A6]" : ""}>{col.label}</span>
                            </label>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={() => void fetchDashboard()}
                    className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
                  >
                    <RefreshCw className="h-3.5 w-3.5 text-[#5F6368]" />
                    Refresh
                  </button>
                </div>
              </div>
            )}

            {/* Main Minimalist Table Canvas */}
            <div className="overflow-hidden border border-[#C8CDD2] bg-white">
              {loading && !dashboard ? (
                <div className="p-12 text-center text-sm text-[#5F6368]">
                  Loading Business Unit Administration...
                </div>
              ) : viewLevel === "domains" ? (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-[#E3E8EF] bg-[#F6F8FC] text-[11px] font-semibold uppercase tracking-wider text-[#5F6368]">
                      <tr>
                        <th className="px-4 py-3">Domain</th>
                        <th className="px-4 py-3">Organization</th>
                        <th className="px-4 py-3">Status</th>
                        <th className="px-4 py-3">Sync</th>
                        <th className="px-4 py-3">Operators</th>
                        <th className="px-4 py-3 text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E3E8EF]">
                      {domainsList.length === 0 ? (
                        <tr>
                          <td colSpan={6} className="px-4 py-10 text-center text-sm text-[#5F6368]">
                            No authorized Domains found.
                          </td>
                        </tr>
                      ) : (
                        domainsList.map((dom) => (
                          <tr
                            key={dom.id}
                            onClick={() => handleSelectDomain(dom.organization_id)}
                            className="cursor-pointer transition-colors hover:bg-[#F6F8FC]"
                          >
                            <td className="px-4 py-3">
                              <div className="flex items-center gap-2.5">
                                <div className="flex h-8 w-8 items-center justify-center bg-[#EEF6FC] text-[#287EAD]">
                                  <Globe className="h-4 w-4" />
                                </div>
                                <div>
                                  <span className="block font-semibold text-[#1F1F1F]">{dom.name}</span>
                                  <span className="text-[11px] text-[#5F6368]">
                                    {dom.group_count ?? 0} groups • {dom.business_unit_count ?? 0} business units
                                  </span>
                                </div>
                              </div>
                            </td>
                            <td className="px-4 py-3 text-xs text-[#444746]">
                              {dom.organization_name} ({dom.organization_code})
                            </td>
                            <td className="px-4 py-3">{renderCell("status", dom)}</td>
                            <td className="px-4 py-3">{renderCell("sync_required", dom)}</td>
                            <td className="px-4 py-3">{renderCell("active_operators", dom)}</td>
                            <td className="px-4 py-3 text-right">{renderRowActions(dom)}</td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              ) : viewLevel === "groups" ? (
                <>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-sm">
                      <thead className="border-b border-[#E3E8EF] bg-[#F6F8FC] text-[11px] font-semibold uppercase tracking-wider text-[#5F6368]">
                        <tr>
                          {visibleColumnsList
                            .filter((c) => c.key !== "group")
                            .map((col) => (
                              <th key={col.key} className="whitespace-nowrap px-4 py-3">
                                {col.label}
                              </th>
                            ))}
                          <th className="whitespace-nowrap px-4 py-3 text-right">Actions</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E3E8EF]">
                        {!dashboard || dashboard.groups.length === 0 ? (
                          <tr>
                            <td
                              colSpan={visibleColumnsList.length + 1}
                              className="px-4 py-10 text-center text-sm text-[#5F6368]"
                            >
                              No Business Unit Groups in this view.
                            </td>
                          </tr>
                        ) : (
                          dashboard.groups.map((group) => (
                            <tr
                              key={group.id}
                              onClick={() => handleSelectGroup(group.id)}
                              className="cursor-pointer transition-colors hover:bg-[#F6F8FC]"
                            >
                              {visibleColumnsList
                                .filter((c) => c.key !== "group")
                                .map((col) => (
                                  <td key={col.key} className="px-4 py-3 align-middle">
                                    {col.key === "name" ? (
                                      <div className="flex items-center gap-2.5">
                                        <FolderKanban className="h-4 w-4 shrink-0 text-[#287EAD]" />
                                        {renderCell("name", group)}
                                      </div>
                                    ) : (
                                      renderCell(col.key, group)
                                    )}
                                  </td>
                                ))}
                              <td className="px-4 py-3 text-right align-middle">
                                {renderRowActions(group)}
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>

                  {dashboard && (
                    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#E3E8EF] bg-[#F6F8FC] px-4 py-2.5 text-xs text-[#5F6368]">
                      <div>
                        Page <strong>{dashboard.pagination.page}</strong> of{" "}
                        <strong>{dashboard.pagination.total_pages}</strong> ({dashboard.pagination.total_groups}{" "}
                        group{dashboard.pagination.total_groups === 1 ? "" : "s"})
                      </div>
                      <div className="flex items-center gap-2">
                        <CustomListbox
                          ariaLabel="Page size"
                          className="w-36"
                          value={String(pageSize)}
                          onChange={(val) => {
                            setPageSize(Number(val));
                            setPage(1);
                          }}
                          options={[
                            { value: "10", label: "10 / page" },
                            { value: "25", label: "25 / page" },
                            { value: "50", label: "50 / page" },
                          ]}
                        />
                        <button
                          type="button"
                          disabled={page <= 1}
                          onClick={() => setPage((p) => Math.max(1, p - 1))}
                          className="border border-[#C8CDD2] bg-white px-3 py-1.5 font-medium text-[#1F1F1F] disabled:opacity-40"
                        >
                          Previous
                        </button>
                        <button
                          type="button"
                          disabled={page >= dashboard.pagination.total_pages}
                          onClick={() => setPage((p) => p + 1)}
                          className="border border-[#C8CDD2] bg-white px-3 py-1.5 font-medium text-[#1F1F1F] disabled:opacity-40"
                        >
                          Next
                        </button>
                      </div>
                    </div>
                  )}
                </>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-[#E3E8EF] bg-[#F6F8FC] text-[11px] font-semibold uppercase tracking-wider text-[#5F6368]">
                      <tr>
                        {visibleColumnsList.map((col) => (
                          <th key={col.key} className="whitespace-nowrap px-4 py-3">
                            {col.label}
                          </th>
                        ))}
                        <th className="whitespace-nowrap px-4 py-3 text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E3E8EF]">
                      {filteredUnitsInGroup.length === 0 ? (
                        <tr>
                          <td
                            colSpan={visibleColumnsList.length + 1}
                            className="px-4 py-10 text-center text-sm text-[#5F6368]"
                          >
                            No Business Units in this group match the current filters.
                          </td>
                        </tr>
                      ) : (
                        filteredUnitsInGroup.map((bu) => (
                          <tr
                            key={bu.id}
                            onClick={() => navigate(`/bua/units/${bu.id}/setup`)}
                            className="cursor-pointer transition-colors hover:bg-[#F6F8FC]"
                          >
                            {visibleColumnsList.map((col) => (
                              <td key={col.key} className="px-4 py-3 align-middle">
                                {renderCell(col.key, bu)}
                              </td>
                            ))}
                            <td className="px-4 py-3 text-right align-middle">{renderRowActions(bu)}</td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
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
            pushToast(msg, "success");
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
            pushToast(msg, "success");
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
            pushToast(`Copied business unit to ${bu.code} (${bu.name}) in ${bu.business_unit_group}.`, "success");
            void fetchDashboard();
          }}
        />
      )}

      {/* Business Unit Move Between Groups Modal */}
      {moveBuTarget && (
        <BusinessUnitMoveModal
          unit={moveBuTarget.unit}
          groups={moveBuTarget.groups}
          onClose={() => setMoveBuTarget(null)}
          onMoved={(msg) => {
            setMoveBuTarget(null);
            pushToast(msg, "success");
            void fetchDashboard();
          }}
        />
      )}

      {/* Domain-Scoped Master Addresses Administration Modal */}
      {domainAddressesModal.open && dashboard && (
        <AddressMasterModal
          organizationId={dashboard.selected_organization_id}
          addresses={domainAddressesModal.addresses}
          canAdmin={Boolean(dashboard.permissions.can_manage_addresses)}
          onClose={() => setDomainAddressesModal({ open: false, addresses: [] })}
          onSaved={(savedAddr, isNew) => {
            setDomainAddressesModal((prev) => ({
              ...prev,
              addresses: isNew
                ? [...prev.addresses, savedAddr].sort((a, b) => a.address_code.localeCompare(b.address_code))
                : prev.addresses.map((x) => (x.id === savedAddr.id ? savedAddr : x)),
            }));
            pushToast(`${isNew ? "Created" : "Updated"} address ${savedAddr.address_code}.`, "success");
          }}
        />
      )}

      {/* Synchronization Engine Modal */}
      <SyncWorkflowModal
        open={Boolean(syncTarget)}
        target={syncTarget}
        onClose={() => setSyncTarget(null)}
        onSuccess={(msg) => {
          pushToast(msg, "success");
          void fetchDashboard();
        }}
        onError={(msg) => pushToast(msg, "error")}
      />

      {/* Archiving Workflow Modal */}
      <ArchiveWorkflowModal
        open={Boolean(archiveTarget)}
        target={archiveTarget}
        organizationId={selectedOrgId || dashboard?.selected_organization_id}
        onClose={() => setArchiveTarget(null)}
        onSuccess={(msg) => {
          pushToast(msg, "success");
          void fetchDashboard();
        }}
        onError={(msg) => pushToast(msg, "error")}
      />

      {/* Pack Workflow Modal */}
      <PackWorkflowModal
        open={Boolean(packTarget)}
        target={packTarget}
        storeGroups={(dashboard?.groups || []).filter(
          (g) => g.group_type === "STORE" || g.group_type === "PACKED_STORE",
        )}
        organizationId={selectedOrgId || dashboard?.selected_organization_id}
        onClose={() => setPackTarget(null)}
        onSuccess={(msg) => {
          pushToast(msg, "success");
          void fetchDashboard();
        }}
        onError={(msg) => pushToast(msg, "error")}
      />

      {/* Store-to-Live Group Conversion Modal */}
      <ConvertGroupToLiveModal
        open={Boolean(convertLiveGroup)}
        group={convertLiveGroup}
        onClose={() => setConvertLiveGroup(null)}
        onSuccess={(msg) => {
          pushToast(msg, "success");
          void fetchDashboard();
        }}
        onError={(msg) => pushToast(msg, "error")}
      />

      {/* Controlled Business Unit Deletion Modal */}
      <BusinessUnitDeleteModal
        open={Boolean(deleteTarget)}
        target={deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onSuccess={(msg) => {
          pushToast(msg, "success");
          void fetchDashboard();
        }}
        onError={(msg) => pushToast(msg, "error")}
      />

      {/* Advanced Business Unit Administration Hub */}
      {dashboard && (
        <AdvancedAdminModal
          open={advancedModal.open}
          initialTab={advancedModal.tab}
          organizationId={selectedOrgId || dashboard.selected_organization_id}
          domain={dashboard.domain}
          groups={dashboard.groups}
          units={dashboard.groups.flatMap((g) => g.business_units)}
          permissions={dashboard.permissions}
          initialScopeType={advancedModal.scopeType}
          initialGroupId={advancedModal.groupId}
          initialBuId={advancedModal.buId}
          onClose={() => setAdvancedModal((prev) => ({ ...prev, open: false }))}
          onSuccess={(msg) => {
            pushToast(msg, "success");
            void fetchDashboard();
          }}
          onError={(msg) => pushToast(msg, "error")}
        />
      )}

      {/* Audit Entry Diff / Snapshot Modal */}
      {selectedAuditEntry && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <div className="flex max-h-[85vh] w-full max-w-2xl flex-col border border-[#C8CDD2] bg-white shadow-xl">
            <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3.5">
              <div>
                <h3 className="text-sm font-semibold text-[#1F1F1F]">
                  Audit Record • {selectedAuditEntry.action_code}
                </h3>
                <p className="text-[11px] text-[#5F6368]">
                  {selectedAuditEntry.entity_type} ({selectedAuditEntry.entity_code}) • {selectedAuditEntry.action_date}{" "}
                  {selectedAuditEntry.action_time}
                </p>
              </div>
              <button type="button" onClick={() => setSelectedAuditEntry(null)}>
                <X className="h-4 w-4 text-[#5F6368]" />
              </button>
            </div>
            <div className="flex-1 space-y-3 overflow-y-auto p-5 text-xs">
              <div className="grid grid-cols-2 gap-2 border border-[#E3E8EF] bg-[#F8FAFC] p-3">
                <div>Operator: <strong>{selectedAuditEntry.operator_email || "system"}</strong></div>
                <div>Post Status: <strong>{selectedAuditEntry.post_action_status || "—"}</strong></div>
                <div>Source Env: <strong>{selectedAuditEntry.source_environment || "—"}</strong></div>
                <div>Target Env: <strong>{selectedAuditEntry.target_environment || "—"}</strong></div>
                <div className="col-span-2">Comment: <strong>{selectedAuditEntry.comment || "—"}</strong></div>
              </div>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                <div>
                  <div className="mb-1 text-[11px] font-semibold uppercase text-[#5F6368]">Previous Values</div>
                  <pre className="max-h-56 overflow-auto border border-[#C8CDD2] bg-[#F8FAFC] p-2.5 text-[11px]">
                    {JSON.stringify(selectedAuditEntry.previous_values, null, 2)}
                  </pre>
                </div>
                <div>
                  <div className="mb-1 text-[11px] font-semibold uppercase text-[#5F6368]">New Values</div>
                  <pre className="max-h-56 overflow-auto border border-[#C8CDD2] bg-[#F8FAFC] p-2.5 text-[11px]">
                    {JSON.stringify(selectedAuditEntry.new_values, null, 2)}
                  </pre>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Operation Job Summary Modal */}
      {selectedJobDetail && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <div className="flex max-h-[85vh] w-full max-w-2xl flex-col border border-[#C8CDD2] bg-white shadow-xl">
            <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3.5">
              <div>
                <h3 className="text-sm font-semibold text-[#1F1F1F]">
                  Job Summary • {selectedJobDetail.operation_type} ({selectedJobDetail.entity_code_snapshot || "DOMAIN"})
                </h3>
                <p className="text-[11px] text-[#5F6368]">Status: {selectedJobDetail.status} • {selectedJobDetail.stage}</p>
              </div>
              <button type="button" onClick={() => setSelectedJobDetail(null)}>
                <X className="h-4 w-4 text-[#5F6368]" />
              </button>
            </div>
            <div className="flex-1 space-y-3 overflow-y-auto p-5 text-xs">
              {selectedJobDetail.error_details && (
                <div className="border border-red-300 bg-red-50 p-3 text-red-800">
                  {selectedJobDetail.error_details}
                </div>
              )}
              <pre className="max-h-72 overflow-auto border border-[#C8CDD2] bg-[#F8FAFC] p-3 text-[11px]">
                {JSON.stringify(selectedJobDetail.result_summary_json, null, 2)}
              </pre>
            </div>
          </div>
        </div>
      )}

      {/* Business Unit Administration Report Modal (Preview, Print, PDF, Excel) */}
      <BUAReportModal
        open={Boolean(reportTarget)}
        target={reportTarget}
        onClose={() => setReportTarget(null)}
      />
    </BUALayout>
  );
}
