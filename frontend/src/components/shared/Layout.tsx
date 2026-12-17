import { useEffect, useState, type ReactNode } from "react";
import { ChevronLeft, ChevronRight, LogOut, User as UserIcon } from "../ui/icons";
import { clsx } from "../ui/clsx";
import { useAuthStore } from "../../store/authStore";
import { useSignOut } from "../../lib/useSignOut";

interface LayoutProps {
  children: ReactNode;
  sidebar?: (collapsed: boolean) => ReactNode;
  sidebarTitle?: string;
  sidebarSubtitle?: string;
  sidebarFooter?: (collapsed: boolean) => ReactNode;
}

export function Layout({
  children,
  sidebar,
  sidebarTitle = "Systems directory",
  sidebarSubtitle,
  sidebarFooter,
}: LayoutProps) {
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const { user } = useAuthStore();
  const handleLogout = useSignOut();

  // Start collapsed on narrow screens so the content keeps its room.
  useEffect(() => {
    if (window.innerWidth < 768) setSidebarCollapsed(true);
  }, []);

  const fullName = user?.first_name ? `${user.first_name} ${user.last_name || ""}`.trim() : "";

  return (
    <div className="flex h-screen flex-col bg-[#EDEDED] text-[#182332]">
      {/* ── Blue command bar (full width) ── */}
      <header className="z-30 flex h-12 shrink-0 items-center bg-[#287EAD] text-white">
        {/* Portal mount — WorkspaceCommandBar from each page renders here */}
        <div id="wcb-slot" className="flex h-full min-w-0 flex-1 items-center" />

        <div className="flex shrink-0 items-center gap-3 pr-4">
          <div className="flex items-center gap-2">
            <span className="flex h-7 w-7 items-center justify-center rounded-full bg-white/15 text-xs font-semibold">
              {user?.first_name ? user.first_name[0].toUpperCase() : <UserIcon className="h-4 w-4" />}
            </span>
            {fullName && <span className="hidden text-xs font-medium sm:inline">{fullName}</span>}
          </div>
          <button
            type="button"
            onClick={handleLogout}
            aria-label="Sign out"
            title="Sign out"
            className="flex h-8 w-8 items-center justify-center text-white/80 transition-colors hover:bg-white/15 hover:text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-white"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </header>

      {/* ── Body: sidebar on the left, content on the right ── */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        <aside
          className={clsx(
            "z-20 flex shrink-0 flex-col overflow-hidden border-r border-[#C8CDD2] bg-[#F6F7F8] text-[#1F2933] transition-[width] duration-200",
            sidebarCollapsed ? "w-[52px]" : "w-60",
          )}
        >
          <div
            className={clsx(
              "flex h-11 shrink-0 items-center",
              sidebarCollapsed ? "justify-center" : "justify-between pl-4 pr-2",
            )}
          >
            {!sidebarCollapsed && (
              <div className="min-w-0 pr-2">
                <span className="block truncate text-[11px] font-semibold uppercase tracking-wider text-slate-600">
                  {sidebarTitle}
                </span>
                {sidebarSubtitle && <p className="truncate text-xs text-slate-600">{sidebarSubtitle}</p>}
              </div>
            )}
            <button
              type="button"
              onClick={() => setSidebarCollapsed((prev) => !prev)}
              className="flex h-8 w-8 shrink-0 items-center justify-center text-slate-600 transition-colors hover:bg-[#E8EAEC] hover:text-[#182332]"
              title={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
              aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
              aria-expanded={!sidebarCollapsed}
            >
              {sidebarCollapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
            </button>
          </div>

          <nav aria-label="Systems" className="scrollbar-minimal flex-1 overflow-y-auto pb-3">
            {sidebar ? sidebar(sidebarCollapsed) : null}
          </nav>

          {sidebarFooter && <div className="border-t border-[#C8CDD2]">{sidebarFooter(sidebarCollapsed)}</div>}
        </aside>

        <main className="min-w-0 flex-1 overflow-y-auto px-5 py-8 sm:px-8 lg:px-12">{children}</main>
      </div>
    </div>
  );
}