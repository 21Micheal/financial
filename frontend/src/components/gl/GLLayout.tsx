import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, LogOut, Menu, User as UserIcon } from "lucide-react";
import { clsx } from "../ui/clsx";
import { GlobalFunctionSearch } from "../shared/GlobalFunctionSearch";
import { useAuthStore } from "../../store/authStore";
import { useSignOut } from "../../lib/useSignOut";

export interface GLNavItem {
  id: string;
  label: string;
  icon: ReactNode;
}

interface GLLayoutProps {
  navItems: GLNavItem[];
  activeId: string;
  onSelectNav: (id: string) => void;
  children: ReactNode;
}

/**
 * Dedicated General Ledger workspace shell using the Gmail Workspace light palette:
 * - #F6F8FC chrome (top bar & sidebar)
 * - #C2E7FF / #001D35 active pill (Gmail Compose button color)
 * - #FFFFFF rounded main dashboard canvas
 */
export function GLLayout({ navItems, activeId, onSelectNav, children }: GLLayoutProps) {
  const [collapsed, setCollapsed] = useState(false);
  const { user } = useAuthStore();
  const handleLogout = useSignOut();

  return (
    <div className="flex h-screen flex-col bg-[#F6F8FC] text-[#1F1F1F]">
      {/* ── Top Workspace Bar (#F6F8FC) ─────────────────────────────────── */}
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
              General Ledger
            </span>
            <span className="rounded-full bg-[#E9EEF6] px-2.5 py-0.5 text-[11px] font-medium text-[#444746]">
              Financial System
            </span>
          </div>
        </div>

        {/* User profile & sign out */}
        <div className="flex shrink-0 items-center gap-2.5">
          <GlobalFunctionSearch compact />
          <div className="hidden flex-col text-right sm:flex">
            <span className="text-xs font-medium leading-tight text-[#1F1F1F]">
              {user?.first_name ? `${user.first_name} ${user.last_name || ""}`.trim() : "Authenticated User"}
            </span>
            <span className="text-[11px] text-[#5F6368]">{user?.email || "Active Session"}</span>
          </div>

          <div className="flex h-9 w-9 items-center justify-center rounded-full bg-[#C2E7FF] text-xs font-semibold text-[#001D35]">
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

      {/* ── Body: Left Sidebar (#F6F8FC) + Rounded White Dashboard Surface ── */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        <aside
          className={clsx(
            "flex shrink-0 flex-col bg-[#F6F8FC] pb-4 transition-[width] duration-200",
            collapsed ? "w-[72px] px-2" : "w-[256px] px-3",
          )}
        >
          <nav className="flex-1 space-y-1 overflow-y-auto pt-1" aria-label="General Ledger navigation">
            {navItems.map((item) => {
              const isActive = item.id === activeId;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onSelectNav(item.id)}
                  title={collapsed ? item.label : undefined}
                  className={clsx(
                    "flex w-full items-center rounded-full text-sm transition-colors",
                    collapsed ? "justify-center px-0 py-2.5" : "gap-3.5 px-4 py-2.5 text-left",
                    isActive
                      ? "bg-[#C2E7FF] font-semibold text-[#001D35] shadow-sm"
                      : "font-medium text-[#444746] hover:bg-[#E9EEF6] hover:text-[#1F1F1F]",
                  )}
                >
                  <span className={clsx("shrink-0", isActive ? "text-[#001D35]" : "text-[#444746]")}>
                    {item.icon}
                  </span>
                  {!collapsed && <span className="truncate">{item.label}</span>}
                </button>
              );
            })}
          </nav>

          {/* Bottom Launcher switch link */}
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

        {/* ── Main Dashboard Canvas (#FFFFFF inside #F6F8FC frame) ───────── */}
        <main className="flex min-w-0 flex-1 flex-col pb-4 pr-3 sm:pr-4">
          <div className="flex-1 overflow-y-auto rounded-2xl border border-[#E3E8EF] bg-white p-6 sm:p-8">
            {children}
          </div>
        </main>
      </div>
    </div>
  );
}
