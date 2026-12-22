import { erpRegistryAPI, type ERPFunctionEntry } from "../services/api";

/**
 * Resolve canonical route with optional Business Unit context without duplicating functions.
 */
export function buildCanonicalFunctionRoute(
  fnOrRoute: Pick<ERPFunctionEntry, "canonical_route" | "requires_bu_context"> | string,
  businessUnitId?: string,
): string {
  const rawRoute = typeof fnOrRoute === "string" ? fnOrRoute : fnOrRoute.canonical_route;
  let resolved = rawRoute;
  if (resolved.includes("{business_unit_id}")) {
    resolved = businessUnitId
      ? resolved.replace("{business_unit_id}", encodeURIComponent(businessUnitId))
      : "/bua";
  } else if (
    businessUnitId &&
    (typeof fnOrRoute === "string" || fnOrRoute.requires_bu_context) &&
    !resolved.includes("business_unit_id=")
  ) {
    resolved += (resolved.includes("?") ? "&" : "?") + `business_unit_id=${encodeURIComponent(businessUnitId)}`;
  }
  return resolved;
}

export async function fetchAuthorizedFunctionsForModule(moduleName?: string): Promise<ERPFunctionEntry[]> {
  const { data } = await erpRegistryAPI.listFunctions(moduleName ? { module: moduleName } : undefined);
  return data.results || [];
}
