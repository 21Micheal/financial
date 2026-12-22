import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, Search } from "lucide-react";
import { buildCanonicalFunctionRoute } from "../../lib/erpFunctionRegistry";
import { erpRegistryAPI, type ERPFunctionEntry } from "../../services/api";

interface Props {
  businessUnitId?: string;
  compact?: boolean;
  darkSurface?: boolean;
}

export function GlobalFunctionSearch({ businessUnitId, compact = false, darkSurface = false }: Props) {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<ERPFunctionEntry[]>([]);
  const [open, setOpen] = useState(false);
  const [activeIdx, setActiveIdx] = useState(0);
  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        inputRef.current?.focus();
        setOpen(true);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    const onClickOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onClickOutside);
    return () => document.removeEventListener("mousedown", onClickOutside);
  }, []);

  useEffect(() => {
    if (!open) return;
    let active = true;
    const timer = window.setTimeout(async () => {
      try {
        const { data } = await erpRegistryAPI.listFunctions(
          query.trim() ? { q: query.trim() } : undefined,
        );
        if (active) {
          setResults(data.results || []);
          setActiveIdx(0);
        }
      } catch {
        if (active) setResults([]);
      }
    }, 120);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [query, open]);

  const navigateToFunction = (fn: ERPFunctionEntry) => {
    setOpen(false);
    setQuery("");
    navigate(buildCanonicalFunctionRoute(fn, businessUnitId));
  };

  return (
    <div ref={containerRef} className={compact ? "relative w-56 sm:w-64" : "relative w-64 sm:w-80"}>
      <div className="relative">
        <Search
          className={
            darkSurface
              ? "pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-white/75"
              : "pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#5F6368]"
          }
        />
        <input
          ref={inputRef}
          type="text"
          value={query}
          onFocus={() => setOpen(true)}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
          }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") {
              e.preventDefault();
              setActiveIdx((i) => Math.min(results.length - 1, i + 1));
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              setActiveIdx((i) => Math.max(0, i - 1));
            } else if (e.key === "Enter" && results[activeIdx]) {
              e.preventDefault();
              navigateToFunction(results[activeIdx]);
            } else if (e.key === "Escape") {
              setOpen(false);
              inputRef.current?.blur();
            }
          }}
          placeholder="Function search (e.g. LES, LGB, RMD)..."
          aria-label="Global ERP function search"
          className={
            darkSurface
              ? "w-full border border-white/30 bg-white/15 py-1.5 pl-8 pr-10 text-xs text-white placeholder:text-white/75 focus:bg-white focus:text-[#1F1F1F] focus:placeholder:text-[#5F6368] focus:outline-none"
              : "w-full border border-[#DDE3EA] bg-white py-1.5 pl-8 pr-10 text-xs text-[#1F1F1F] placeholder:text-[#5F6368] focus:border-[#287EAD] focus:outline-none"
          }
        />
        <span
          className={
            darkSurface
              ? "pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 border border-white/30 px-1 text-[10px] text-white/80"
              : "pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 border border-[#DDE3EA] px-1 text-[10px] text-[#5F6368]"
          }
        >
          Ctrl+K
        </span>
      </div>

      {open && (
        <div className="absolute right-0 z-50 mt-1 max-h-80 w-96 overflow-y-auto border border-[#C8CDD2] bg-white text-left text-xs shadow-xl">
          {results.length === 0 ? (
            <div className="px-4 py-3 text-[#5F6368]">No accessible ERP function matched "{query}".</div>
          ) : (
            <ul className="divide-y divide-[#E3E8EF]">
              {results.map((fn, idx) => (
                <li key={fn.function_id}>
                  <button
                    type="button"
                    onClick={() => navigateToFunction(fn)}
                    className={
                      idx === activeIdx
                        ? "flex w-full items-center justify-between gap-2 bg-[#EEF6FC] px-3 py-2 text-left"
                        : "flex w-full items-center justify-between gap-2 px-3 py-2 text-left hover:bg-[#F6F8FC]"
                    }
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="bg-[#287EAD] px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
                          {fn.lookup_code}
                        </span>
                        <span className="truncate font-semibold text-[#1F1F1F]">{fn.name}</span>
                      </div>
                      <div className="mt-0.5 truncate text-[10px] text-[#5F6368]">{fn.navigation_group}</div>
                    </div>
                    <ArrowRight className="h-3.5 w-3.5 shrink-0 text-[#287EAD]" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
