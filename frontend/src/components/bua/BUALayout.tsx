import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, LogOut, Menu, User as UserIcon } from "lucide-react";
import { clsx } from "../ui/clsx";
import { GlobalFunctionSearch } from "../shared/GlobalFunctionSearch";
import { useAuthStore } from "../../store/authStore";
import { useSignOut } from "../../lib/useSignOut";

export interface BUANavItem {
  id: string;
  label: string;
  icon: ReactNode;
  to?: string;
}

interface BUALayoutProps {
  title?: string;
  subtitle?: string;
  navItems: BUANavItem[];
  activeId: string;
  onSelectNav?: (id: string) => void;
  headerActions?: ReactNode;
  children: ReactNode;
}

/**
 * Clean light workspace shell for Business Unit Administration (#F6F8FC frame,
 * #C2E7FF / #001D35 active pill, #FFFFFF rounded canvas) without the blue command bar.
 */
export function BUALayout({
  title = "Business Unit Administration",
  subtitle,
  navItems,
  activeId,
  onSelectNav,
  headerActions,
  children,
}: BUALayoutProps) {
  const [collapsed, setCollapsed] = useState(false);
  const { user } = useAuthStore();
  const handleLogout = useSignOut();

  return (
    <div className="flex h-screen flex-col bg-[#F6F8FC] text-[#1F1F1F]">
      {/* ── Top Workspace Chrome (#F6F8FC) ──────────────────────────────── */}
      <header className="flex h-16 shrink-0 items-center justify-between gap-4 bg-[#F6F8FC] px-3 sm:px-4">
        <div className="flex min-w-0 items-center gap-2 sm:gap-3">
          <button
            type="button"
            onClick={() => setCollapsed((prev) => !prev)}
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-[#444746] transition-colors hover:bg-[#E9EEF6]"
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!collapsed}
          >
            <Menu className="h-5 w-5" />
          </button>

          <Link
            to="/launcher"
            className="inline-flex items-center gap-1.5 rounded-full border border-[#DDE3EA] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1F1F] transition-colors hover:bg-[#EAF1FB]"
            title="Return to Systems Launcher"
          >
            <ArrowLeft className="h-3.5 w-3.5 text-[#444746]" />
            <span>Systems Launcher</span>
          </Link>

          <div className="hidden h-5 w-px bg-[#DDE3EA] sm:block" aria-hidden="true" />

          <div className="hidden min-w-0 items-center gap-2 sm:flex">
            <span className="truncate text-base font-semibold tracking-tight text-[#1F1F1F]">
              {title}
            </span>
            {subtitle && (
              <span className="rounded-full bg-[#E9EEF6] px-2.5 py-0.5 text-[11px] font-medium text-[#444746]">
                {subtitle}
              </span>
            )}
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2.5">
          <GlobalFunctionSearch compact />
          {headerActions}

          <div className="hidden flex-col text-right sm:flex">
            <span className="text-xs font-medium leading-tight text-[#1F1F1F]">
              {user?.first_name ? `${user.first_name} ${user.last_name || ""}`.trim() : "Authenticated User"}
            </span>
            <span className="text-[11px] text-[#5F6368]">{user?.email || "Active Session"}</span>
          </div>

          <div className="flex h-9 w-9 items-center justify-center rounded-full bg-[#287EAD] text-xs font-semibold text-white">
            {user?.first_name ? user.first_name[0].toUpperCase() : <UserIcon className="h-4 w-4" />}
          </div>

          <button
            type="button"
            onClick={handleLogout}
            className="inline-flex items-center gap-1.5 rounded-full border border-[#DDE3EA] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1F1F] transition-colors hover:bg-[#EAF1FB]"
            title="Sign out"
          >
            <LogOut className="h-3.5 w-3.5 text-[#444746]" />
            <span className="hidden sm:inline">Sign out</span>
          </button>
        </div>
      </header>

      {/* ── Body: Left Sidebar + Rounded White Canvas ───────────────────── */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        <aside
          className={clsx(
            "flex shrink-0 flex-col bg-[#F6F8FC] pb-4 transition-[width] duration-200",
            collapsed ? "w-[72px] px-2" : "w-[244px] px-3",
          )}
        >
          <nav className="flex-1 space-y-1 overflow-y-auto pt-1" aria-label="Business Unit Administration navigation">
            {navItems.map((item) => {
              const isActive = item.id === activeId;
              const cls = clsx(
                "flex w-full items-center rounded-full text-sm transition-colors",
                collapsed ? "justify-center px-0 py-2.5" : "gap-3 px-4 py-2.5 text-left",
                isActive
                  ? "bg-[#C2E7FF] font-semibold text-[#001D35] shadow-sm"
                  : "font-medium text-[#444746] hover:bg-[#E9EEF6] hover:text-[#1F1F1F]",
              );
              const inner = (
                <>
                  <span className={clsx("shrink-0", isActive ? "text-[#001D35]" : "text-[#444746]")}>
                    {item.icon}
                  </span>
                  {!collapsed && <span className="truncate">{item.label}</span>}
                </>
              );

              if (item.to) {
                return (
                  <Link key={item.id} to={item.to} title={collapsed ? item.label : undefined} className={cls}>
                    {inner}
                  </Link>
                );
              }

              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onSelectNav?.(item.id)}
                  title={collapsed ? item.label : undefined}
                  className={cls}
                >
                  {inner}
                </button>
              );
            })}
          </nav>

          <div className="mt-auto border-t border-[#E3E8EF] pt-3">
            <Link
              to="/launcher"
              title="Back to Systems Launcher"
              className={clsx(
                "flex w-full items-center rounded-full text-xs font-medium text-[#444746] transition-colors hover:bg-[#E9EEF6] hover:text-[#1F1F1F]",
                collapsed ? "justify-center py-2.5" : "gap-3 px-4 py-2.5",
              )}
            >
              <ArrowLeft className="h-4 w-4 shrink-0" />
              {!collapsed && <span>Back to Systems Launcher</span>}
            </Link>
          </div>
        </aside>

        {/* ── Main Content Canvas (plain #EDEDED background, square corners) ── */}
        <main className="flex min-w-0 flex-1 flex-col overflow-y-auto border-l border-t border-[#DDE3EA] bg-[#EDEDED] p-5 sm:p-6">
          {children}
        </main>
      </div>
    </div>
  );
}
