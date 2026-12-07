import { useState } from "react";
import {
  BarChart3,
  BookOpen,
  CalendarRange,
  FileSpreadsheet,
  LayoutDashboard,
  Scale,
} from "lucide-react";
import { GLLayout, type GLNavItem } from "../components/gl/GLLayout";

const GL_NAV_ITEMS: GLNavItem[] = [
  { id: "dashboard", label: "Dashboard", icon: <LayoutDashboard className="h-4 w-4" /> },
  { id: "accounts", label: "Chart of Accounts", icon: <BookOpen className="h-4 w-4" /> },
  { id: "journals", label: "Journal Entries", icon: <FileSpreadsheet className="h-4 w-4" /> },
  { id: "trial-balance", label: "Trial Balance", icon: <Scale className="h-4 w-4" /> },
  { id: "reports", label: "Financial Reports", icon: <BarChart3 className="h-4 w-4" /> },
  { id: "periods", label: "Fiscal Periods", icon: <CalendarRange className="h-4 w-4" /> },
];

export default function GeneralLedgerPage() {
  const [activeSection, setActiveSection] = useState<string>("dashboard");
  const currentItem = GL_NAV_ITEMS.find((item) => item.id === activeSection) ?? GL_NAV_ITEMS[0];

  return (
    <GLLayout navItems={GL_NAV_ITEMS} activeId={activeSection} onSelectNav={setActiveSection}>
      <div className="mx-auto flex h-full max-w-6xl flex-col">
        <div className="border-b border-[#E3E8EF] pb-4">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-[#5F6368]">
            General Ledger
          </span>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight text-[#1F1F1F]">
            {currentItem.label}
          </h1>
        </div>

        {/* Empty starting workspace */}
        <div className="mt-6 flex flex-1 items-center justify-center rounded-xl border border-dashed border-[#D3DCE6] bg-[#F6F8FC]/60 p-12 text-center">
          <div className="max-w-md space-y-2">
            <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-full bg-[#C2E7FF] text-[#001D35]">
              {currentItem.icon}
            </div>
            <h2 className="text-base font-semibold text-[#1F1F1F]">
              {activeSection === "dashboard"
                ? "General Ledger Dashboard"
                : `${currentItem.label} Workspace`}
            </h2>
            <p className="text-sm text-[#5F6368]">
              This workspace is ready for General Ledger modules and metrics.
            </p>
          </div>
        </div>
      </div>
    </GLLayout>
  );
}
