import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import {
  BookOpen,
  FileSpreadsheet,
  Layers,
  LayoutDashboard,
  Settings2,
  Tag,
} from "lucide-react";
import { GLLayout, type GLNavItem } from "../components/gl/GLLayout";
import { MultiLedgerWorkspace, type MultiLedgerSection } from "../components/ledger/MultiLedgerWorkspace";
import { buildCanonicalFunctionRoute, fetchAuthorizedFunctionsForModule } from "../lib/erpFunctionRegistry";
import type { ERPFunctionEntry } from "../services/api";
import { useAuthStore } from "../store/authStore";

function iconForFunction(functionId: string): ReactNode {
  switch (functionId) {
    case "gl.dashboard":
      return <LayoutDashboard className="h-4 w-4" />;
    case "gl.setup.ledger_books":
      return <Layers className="h-4 w-4" />;
    case "gl.setup.budget_labels":
      return <Tag className="h-4 w-4" />;
    case "gl.setup.ledger_setup":
      return <Settings2 className="h-4 w-4" />;
    case "gl.accounts":
      return <BookOpen className="h-4 w-4" />;
    case "gl.journals":
      return <FileSpreadsheet className="h-4 w-4" />;
    default:
      return <BookOpen className="h-4 w-4" />;
  }
}

export default function GeneralLedgerPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const buIdParam = searchParams.get("business_unit_id") || undefined;

  const { user } = useAuthStore();
  const canAdmin = user?.role === "platform_admin" || user?.role === "admin";

  const [functions, setFunctions] = useState<ERPFunctionEntry[]>([]);
  const [loadingNav, setLoadingNav] = useState(true);

  useEffect(() => {
    let mounted = true;
    fetchAuthorizedFunctionsForModule("General Ledger")
      .then((list) => {
        if (mounted) setFunctions(list);
      })
      .finally(() => {
        if (mounted) setLoadingNav(false);
      });
    return () => {
      mounted = false;
    };
  }, []);

  const navItems: GLNavItem[] = useMemo(
    () =>
      functions
        .filter((f) => f.show_in_sidebar)
        .map((fn) => ({
          id: fn.function_id,
          label: `${fn.name} (${fn.lookup_code})`,
          icon: iconForFunction(fn.function_id),
        })),
    [functions],
  );

  const activeFn = useMemo(() => {
    const p = location.pathname.toLowerCase();
    return (
      functions.find((fn) => fn.canonical_route.toLowerCase() === p) ||
      functions.find((fn) => fn.function_id === "gl.dashboard") ||
      functions[0]
    );
  }, [functions, location.pathname]);

  const handleSelectNav = (fnId: string) => {
    const fn = functions.find((f) => f.function_id === fnId);
    if (!fn) return;
    navigate(buildCanonicalFunctionRoute(fn, buIdParam));
  };

  const multiLedgerSection: MultiLedgerSection | null =
    activeFn?.function_id === "gl.setup.ledger_books"
      ? "ledger-books"
      : activeFn?.function_id === "gl.setup.budget_labels"
      ? "budget-labels"
      : activeFn?.function_id === "gl.setup.ledger_setup"
      ? "ledger-setup"
      : null;

  return (
    <GLLayout
      navItems={navItems}
      activeId={activeFn?.function_id || "gl.dashboard"}
      onSelectNav={handleSelectNav}
    >
      <div className="mx-auto flex h-full max-w-6xl flex-col">
        {loadingNav && navItems.length === 0 ? (
          <div className="py-12 text-center text-sm text-[#5F6368]">
            Loading General Ledger functions...
          </div>
        ) : multiLedgerSection ? (
          <MultiLedgerWorkspace
            section={multiLedgerSection}
            initialBusinessUnitId={buIdParam}
            canAdmin={canAdmin}
          />
        ) : (
          <>
            <div className="border-b border-[#E3E8EF] pb-4">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-[#287EAD]">
                {activeFn?.navigation_group || "General Ledger"} ({activeFn?.lookup_code || "GLD"})
              </span>
              <h1 className="mt-1 text-2xl font-semibold tracking-tight text-[#1F1F1F]">
                {activeFn?.name || "General Ledger Overview"}
              </h1>
            </div>

            <div className="mt-6 flex flex-1 items-center justify-center border border-dashed border-[#D3DCE6] bg-[#F6F8FC]/60 p-12 text-center">
              <div className="max-w-md space-y-2">
                <div className="mx-auto flex h-11 w-11 items-center justify-center bg-[#C2E7FF] text-[#001D35]">
                  {activeFn ? iconForFunction(activeFn.function_id) : <LayoutDashboard className="h-4 w-4" />}
                </div>
                <h2 className="text-base font-semibold text-[#1F1F1F]">
                  {activeFn?.name || "General Ledger Workspace"}
                </h2>
                <p className="text-sm text-[#5F6368]">
                  {activeFn?.description ||
                    "Use General Ledger > Setup to configure Ledger Books (LGB), Budget Labels (BGL), and Ledger Setup (LES)."}
                </p>
              </div>
            </div>
          </>
        )}
      </div>
    </GLLayout>
  );
}
