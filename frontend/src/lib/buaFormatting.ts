export type BUADateFormat = "EUROPEAN" | "AMERICAN" | "ORIENTAL";
export type BUAMonthFormat = "NUMERICAL" | "ALPHABETICAL";

const MONTH_ABBR = [
  "Jan", "Feb", "Mar", "Apr", "May", "Jun",
  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
];

export function formatBUNumber(
  amount: number | string,
  opts: {
    decimal_separator: string;
    thousand_separator: string;
    order_fulfilment_decimal_places: number;
  },
): string {
  const num = Number(amount);
  if (!Number.isFinite(num)) return String(amount);
  const places = Math.max(0, Math.min(5, Math.floor(opts.order_fulfilment_decimal_places || 0)));
  const fixed = Math.abs(num).toFixed(places);
  const [intRaw, fracPart] = fixed.split(".");
  const grouped = intRaw.replace(/\B(?=(\d{3})+(?!\d))/g, opts.thousand_separator ?? ",");
  const sign = num < 0 ? "-" : "";
  return places > 0 ? `${sign}${grouped}${opts.decimal_separator || "."}${fracPart}` : `${sign}${grouped}`;
}

export function formatBUDate(
  isoDate: string,
  opts: {
    date_format: BUADateFormat;
    month_format: BUAMonthFormat;
    date_separator: string;
  },
): string {
  const [yStr, mStr, dStr] = isoDate.split("-");
  const monthIdx = Math.max(0, Math.min(11, Number(mStr) - 1));
  const month = opts.month_format === "ALPHABETICAL" ? MONTH_ABBR[monthIdx] : mStr;
  const sep = opts.date_separator ?? "/";
  if (opts.date_format === "AMERICAN") return `${month}${sep}${dStr}${sep}${yStr}`;
  if (opts.date_format === "ORIENTAL") return `${yStr}${sep}${month}${sep}${dStr}`;
  return `${dStr}${sep}${month}${sep}${yStr}`;
}
