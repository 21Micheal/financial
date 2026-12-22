import { useEffect, useMemo, useState, type ComponentType, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, BookOpen, Building2, FileBarChart2 } from "lucide-react";
import { Search, X, AlertTriangle, Users } from "../components/ui/icons";
import { clsx } from "../components/ui/clsx";
import { useAuthStore } from "../store/authStore";
import { launcherAPI } from "../services/api";
import { Layout } from "../components/shared/Layout";
import { WorkspaceCommandBar } from "../components/shared/WorkspaceCommandBar";
import { GlobalFunctionSearch } from "../components/shared/GlobalFunctionSearch";

type AccessStatus = "ready" | "not_provisioned" | "unavailable";
type IconType = ComponentType<{ className?: string }>;

interface LicensedSystem {
  system: string;
  display: string;
  description?: string;
  info_url?: string;
  public_url?: string;
  licensed: boolean;
  expires_at?: string | null;
  status?: AccessStatus;
  provisioned?: boolean;
  access_message?: string | null;
}

const ACCESS_STATUSES: readonly AccessStatus[] = ["ready", "not_provisioned", "unavailable"];

const STATUS_CONFIG: Record<AccessStatus, { label: string; textClass: string; dotClass: string }> = {
  ready: { label: "Ready to open", textClass: "text-emerald-700", dotClass: "bg-emerald-600" },
  not_provisioned: { label: "Account not set up", textClass: "text-amber-700", dotClass: "bg-amber-600" },
  unavailable: { label: "Unavailable", textClass: "text-slate-600", dotClass: "bg-slate-400" },
};

function getSystemStatus(system: LicensedSystem): AccessStatus {
  if (system.status) return system.status;
  if (system.provisioned) return "ready";
  if (system.licensed) return "not_provisioned";
  return "unavailable";
}

function getInitials(name: string): string {
  return name
    .replace(/\(.*?\)/g, "")
    .split(/[\s–&-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => word.charAt(0).toUpperCase())
    .join("");
}

/* ── Shared class strings ─────────────────────────────────────────────── */

const navItemBase =
  "flex w-full items-center gap-2.5 border-l-2 border-transparent text-left text-[13px] transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-[#287EAD]";
const navItemIdle = "text-[#1F2933] hover:bg-[#E8EAEC]";
const navItemActive = "border-[#287EAD] bg-[#C5E6F5] font-semibold text-[#0B3B60]";

const cardBase =
  "group flex h-full w-full flex-col border border-[#C8CDD2] bg-white p-5 text-left transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#287EAD]";

/* ── Small presentational pieces ──────────────────────────────────────── */

function SidebarLabel({ collapsed, children }: { collapsed: boolean; children: ReactNode }) {
  if (collapsed) return <div className="mx-auto my-2 h-px w-6 bg-[#C8CDD2]" aria-hidden="true" />;
  return (
    <p className="px-4 pb-1 pt-4 text-[11px] font-semibold uppercase tracking-wider text-slate-600 first:pt-1">
      {children}
    </p>
  );
}

function SidebarLink({
  to,
  label,
  icon: Icon,
  collapsed,
}: {
  to: string;
  label: string;
  icon: IconType;
  collapsed: boolean;
}) {
  return (
    <Link
      to={to}
      title={collapsed ? label : undefined}
      aria-label={collapsed ? label : undefined}
      className={clsx(navItemBase, navItemIdle, collapsed ? "h-9 justify-center" : "px-4 py-2")}
    >
      <Icon className="h-4 w-4 shrink-0 text-[#287EAD]" />
      {!collapsed && <span className="truncate">{label}</span>}
    </Link>
  );
}

function SectionHeading({ children }: { children: ReactNode }) {
  return <h2 className="text-[11px] font-semibold uppercase tracking-wider text-slate-600">{children}</h2>;
}

function Stat({ value, label, className }: { value: number; label: string; className?: string }) {
  return (
    <div className="flex flex-row-reverse items-baseline gap-1.5">
      <dt className="text-xs text-slate-600">{label}</dt>
      <dd className={clsx("text-xl font-semibold tabular-nums", className)}>{value}</dd>
    </div>
  );
}

function ModuleCard({
  to,
  icon: Icon,
  name,
  description,
}: {
  to: string;
  icon: IconType;
  name: string;
  description: string;
}) {
  return (
    <Link to={to} className={clsx(cardBase, "hover:border-[#287EAD]")}>
      <div className="flex items-center gap-3">
        <Icon className="h-5 w-5 shrink-0 text-[#287EAD]" />
        <h3 className="min-w-0 flex-1 truncate text-sm font-semibold">{name}</h3>
        <ArrowRight className="h-4 w-4 shrink-0 text-slate-500 transition-colors group-hover:text-[#287EAD]" />
      </div>
      <p className="mt-2 text-[13px] leading-relaxed text-slate-600">{description}</p>
    </Link>
  );
}

function SystemCard({
  system,
  selected,
  connecting,
  disabled,
  onOpen,
}: {
  system: LicensedSystem;
  selected: boolean;
  connecting: boolean;
  disabled: boolean;
  onOpen: () => void;
}) {
  const status = getSystemStatus(system);
  const config = STATUS_CONFIG[status];
  const isReady = status === "ready";

  const body = (
    <>
      <div className="flex items-center gap-3">
        <span
          className={clsx(
            "flex h-8 w-8 shrink-0 items-center justify-center bg-[#E8EAEC] text-xs font-semibold",
            isReady ? "text-[#182332]" : "text-slate-600",
          )}
        >
          {getInitials(system.display)}
        </span>
        <h3 className="min-w-0 flex-1 truncate text-sm font-semibold">{system.display}</h3>
        {isReady && (
          <ArrowRight className="h-4 w-4 shrink-0 text-slate-500 transition-colors group-hover:text-[#287EAD]" />
        )}
      </div>

      {system.description && (
        <p className="mt-3 line-clamp-2 text-[13px] leading-relaxed text-slate-600">{system.description}</p>
      )}
      {!isReady && system.access_message && (
        <p className="mt-2 text-xs leading-relaxed text-[#182332]">{system.access_message}</p>
      )}

      <div className="mt-auto flex items-center justify-between gap-3 pt-4 text-xs">
        <span className={clsx("inline-flex items-center gap-1.5 font-medium", config.textClass)}>
          <span className={clsx("h-1.5 w-1.5 rounded-full", config.dotClass)} />
          {connecting ? "Connecting…" : config.label}
        </span>
        {system.expires_at && (
          <span className="text-slate-600">
            Expires{" "}
            {new Date(system.expires_at).toLocaleDateString("en-GB", {
              day: "numeric",
              month: "short",
              year: "numeric",
              timeZone: "UTC",
            })}
          </span>
        )}
      </div>
    </>
  );

  if (!isReady) {
    return <div className={clsx(cardBase, "bg-white/50")}>{body}</div>;
  }

  return (
    <button
      type="button"
      onClick={onOpen}
      disabled={disabled}
      aria-label={`Open ${system.display}`}
      className={clsx(
        cardBase,
        "hover:border-[#287EAD] disabled:cursor-wait",
        selected && "border-[#287EAD]",
      )}
    >
      {body}
    </button>
  );
}

/* ── Page ─────────────────────────────────────────────────────────────── */

export default function LauncherPage() {
  const [systems, setSystems] = useState<LicensedSystem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selectedSystem, setSelectedSystem] = useState<string | null>(null);
  const [redirecting, setRedirecting] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedFilter, setSelectedFilter] = useState<"ALL" | AccessStatus>("ALL");

  const navigate = useNavigate();
  const { logout, user } = useAuthStore();
  const canManageUsers = user?.role === "platform_admin" || user?.role === "admin";

  useEffect(() => {
    const fetchSystems = async () => {
      try {
        const { data } = await launcherAPI.getLicensedSystems();
        setSystems(data.systems || []);
      } catch (err: any) {
        setError(err.response?.data?.detail || "Failed to load licensed systems");
        if (err.response?.status === 401) {
          logout();
          navigate("/login");
        }
      } finally {
        setLoading(false);
      }
    };
    fetchSystems();
  }, [navigate, logout]);

  const handleSystemClick = async (system: LicensedSystem) => {
    if (redirecting || getSystemStatus(system) !== "ready") return;

    setSelectedSystem(system.system);
    setRedirecting(true);
    setError("");

    try {
      const { data } = await launcherAPI.initiateSSO(system.system);
      if (!data.redirect_url) {
        setError(data.access_message || "SSO launch authorization was denied");
        setRedirecting(false);
        setSelectedSystem(null);
        return;
      }
      window.location.href = data.redirect_url;
    } catch (err: any) {
      setError(
        err.response?.data?.access_message ||
        err.response?.data?.detail ||
        "Failed to initiate SSO with the selected system",
      );
      setRedirecting(false);
      setSelectedSystem(null);
    }
  };

  const counts = useMemo(() => {
    const byStatus: Record<AccessStatus, number> = { ready: 0, not_provisioned: 0, unavailable: 0 };
    for (const system of systems) byStatus[getSystemStatus(system)] += 1;
    return byStatus;
  }, [systems]);
  const readyCount = counts.ready;
  const attentionCount = systems.length - readyCount;

  const filteredSystems = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    return systems.filter((system) => {
      if (selectedFilter !== "ALL" && getSystemStatus(system) !== selectedFilter) return false;
      return !query || `${system.display} ${system.description || ""}`.toLowerCase().includes(query);
    });
  }, [searchQuery, selectedFilter, systems]);

  const filters: { key: "ALL" | AccessStatus; label: string; count: number }[] = [
    { key: "ALL", label: "All", count: systems.length },
    ...ACCESS_STATUSES.map((status) => ({
      key: status,
      label: STATUS_CONFIG[status].label,
      count: counts[status],
    })),
  ];

  return (
    <Layout
      sidebarTitle="Systems directory"
      sidebar={(collapsed) => (
        <div>
          {!collapsed && <SidebarLabel collapsed={false}>Financial modules</SidebarLabel>}
          <SidebarLink to="/gl" label="General Ledger" icon={BookOpen} collapsed={collapsed} />
          <SidebarLink to="/bua" label="Business Unit Admin" icon={Building2} collapsed={collapsed} />
          <SidebarLink to="/reporting/setup/report-models" label="Reporting Setup" icon={FileBarChart2} collapsed={collapsed} />

          <SidebarLabel collapsed={collapsed}>Service providers</SidebarLabel>
          {systems.map((system) => {
            const status = getSystemStatus(system);
            const isReady = status === "ready";
            const config = STATUS_CONFIG[status];
            return (
              <button
                key={system.system}
                type="button"
                disabled={!isReady || redirecting}
                onClick={() => handleSystemClick(system)}
                title={`${system.display} · ${config.label}`}
                className={clsx(
                  navItemBase,
                  collapsed ? "relative h-9 justify-center" : "px-4 py-2",
                  selectedSystem === system.system ? navItemActive : navItemIdle,
                  !isReady && "cursor-not-allowed text-slate-500 hover:bg-transparent",
                )}
              >
                {collapsed ? (
                  <>
                    <span className="text-[11px] font-semibold">{getInitials(system.display)}</span>
                    <span className={clsx("absolute right-2.5 top-2 h-1.5 w-1.5 rounded-full", config.dotClass)} />
                  </>
                ) : (
                  <>
                    <span className={clsx("h-1.5 w-1.5 shrink-0 rounded-full", config.dotClass)} />
                    <span className="truncate">{system.display}</span>
                  </>
                )}
              </button>
            );
          })}
          {systems.length === 0 && !loading && !collapsed && (
            <p className="px-4 py-2 text-xs text-slate-500">No licensed systems found.</p>
          )}

          {canManageUsers && (
            <>
              <SidebarLabel collapsed={collapsed}>Administration</SidebarLabel>
              <SidebarLink to="/users" label="Manage users" icon={Users} collapsed={collapsed} />
            </>
          )}
        </div>
      )}
    >
      {/* ── Top blue command bar ── */}
      <WorkspaceCommandBar actions={<GlobalFunctionSearch darkSurface compact />}>
        <span className="truncate text-sm font-semibold tracking-wide text-white">Financial Systems Hub</span>
      </WorkspaceCommandBar>

      <div className="mx-auto max-w-5xl">
        {/* Heading and summary */}
        <header className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
          <div className="min-w-0">
            <h1 className="text-2xl font-semibold tracking-tight">Licensed Services Directory</h1>
            <p className="mt-1 text-sm text-slate-600">
              Open a core module or a connected system you are licensed for.
            </p>
          </div>
          <dl className="flex shrink-0 items-baseline gap-6" aria-label="Connected systems summary">
            <Stat value={systems.length} label="Total" />
            <Stat value={readyCount} label="Ready" className="text-emerald-700" />
            <Stat value={attentionCount} label="Attention" className="text-amber-700" />
          </dl>
        </header>

        {/* Error */}
        {error && (
          <div
            className="mt-6 flex items-start justify-between gap-3 border-l-2 border-red-600 bg-white px-4 py-3 text-sm text-red-800"
            role="alert"
          >
            <div className="flex items-start gap-2">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" />
              <span>{error}</span>
            </div>
            <button
              type="button"
              onClick={() => setError("")}
              aria-label="Dismiss"
              className="text-slate-500 hover:text-[#182332]"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        )}

        {/* Financial modules */}
        <section className="mt-10">
          <SectionHeading>Financial modules</SectionHeading>
          <div className="mt-3 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <ModuleCard
              to="/gl"
              icon={BookOpen}
              name="General Ledger"
              description="Chart of accounts, journal entries, trial balance and financial reporting."
            />
            <ModuleCard
              to="/bua"
              icon={Building2}
              name="Business Unit Administration"
              description="Domains, store groups, business units and operators."
            />
            <ModuleCard
              to="/reporting/setup/report-models"
              icon={FileBarChart2}
              name="Reporting Setup"
              description="Domain Report Models, Business Unit reporting prerequisites and conditional PK1 dictionary."
            />
          </div>
        </section>

        {/* Connected service providers */}
        <section className="mt-10">
          <SectionHeading>Connected service providers</SectionHeading>

          <div className="mt-3 flex flex-col gap-3 border-b border-[#C8CDD2] sm:flex-row sm:items-center sm:justify-between">
            <div role="group" aria-label="Filter by status" className="flex gap-5 overflow-x-auto">
              {filters.map((filter) => {
                const active = filter.key === selectedFilter;
                return (
                  <button
                    key={filter.key}
                    type="button"
                    aria-pressed={active}
                    onClick={() => setSelectedFilter(filter.key)}
                    className={clsx(
                      "-mb-px whitespace-nowrap border-b-2 py-2 text-[13px] transition-colors",
                      active
                        ? "border-[#287EAD] font-semibold text-[#182332]"
                        : "border-transparent text-slate-600 hover:text-[#182332]",
                    )}
                  >
                    {filter.label}
                    <span className="ml-1.5 tabular-nums text-slate-500">{filter.count}</span>
                  </button>
                );
              })}
            </div>

            <div className="relative mb-2 w-full sm:mb-1.5 sm:w-60">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
              <input
                type="text"
                value={searchQuery}
                onChange={(event) => setSearchQuery(event.target.value)}
                placeholder="Search systems"
                aria-label="Search systems"
                className="h-8 w-full border border-[#C8CDD2] bg-white pl-8 pr-8 text-[13px] text-[#182332] placeholder:text-slate-500 focus:border-[#287EAD] focus:outline-none focus:ring-1 focus:ring-[#287EAD]"
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={() => setSearchQuery("")}
                  aria-label="Clear search"
                  className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-500 hover:text-[#182332]"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>

          {loading ? (
            <div className="py-16 text-center">
              <div className="mx-auto mb-3 h-6 w-6 animate-spin rounded-full border-2 border-[#C8CDD2] border-t-[#287EAD]" />
              <p className="text-sm text-slate-600">Loading licensed services…</p>
            </div>
          ) : filteredSystems.length > 0 ? (
            <ul className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {filteredSystems.map((system) => {
                const isSelected = selectedSystem === system.system;
                return (
                  <li key={system.system}>
                    <SystemCard
                      system={system}
                      selected={isSelected}
                      connecting={redirecting && isSelected}
                      disabled={redirecting}
                      onOpen={() => handleSystemClick(system)}
                    />
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="py-12 text-center text-sm text-slate-600">
              No systems match this view.{" "}
              <button
                type="button"
                onClick={() => {
                  setSearchQuery("");
                  setSelectedFilter("ALL");
                }}
                className="font-medium text-[#287EAD] hover:underline"
              >
                Clear filters
              </button>
            </p>
          )}
        </section>
      </div>
    </Layout>
  );
}