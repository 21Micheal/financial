export function normalizeBUCode(raw: string): string {
  return (raw || "").trim().toUpperCase();
}

export function validateBUCode(raw: string): string | null {
  const code = normalizeBUCode(raw);
  if (!code) {
    return "Business unit code is required.";
  }
  if (code.length !== 3) {
    return "Business unit code must be exactly 3 characters.";
  }
  if (/^\d/.test(code)) {
    return "The first character of a business unit code must not be numeric.";
  }
  if (!/^[A-Z][A-Z0-9]{2}$/.test(code)) {
    return "Business unit code must start with A–Z followed by two alphanumeric characters (A–Z, 0–9).";
  }
  if (code === "ZZZ") {
    return "Business unit code 'ZZZ' is reserved and cannot be used.";
  }
  return null;
}

export function extractApiError(err: any, fallback: string): string {
  const data = err?.response?.data;
  if (!data) return fallback;
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail) && data.detail.length > 0) return String(data.detail[0]);
  const firstKey = Object.keys(data)[0];
  if (firstKey) {
    const val = data[firstKey];
    if (Array.isArray(val) && val.length > 0) return `${firstKey}: ${val[0]}`;
    if (typeof val === "string") return val;
  }
  return fallback;
}
