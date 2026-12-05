export type PageParams = Record<string, string | string[] | undefined>;
export const value = (params: PageParams, key: string): string => {
  const entry = params[key];
  return typeof entry === "string" ? entry : "";
};
export function link(
  path: string,
  values: Record<string, string | number | undefined>,
): string {
  const query = new URLSearchParams();
  for (const [key, entry] of Object.entries(values)) {
    if (entry !== undefined && entry !== "") query.set(key, String(entry));
  }
  return query.size ? `${path}?${query}` : path;
}
export const date = (
  timestamp: string,
  zone: string,
  options: Intl.DateTimeFormatOptions,
) =>
  new Intl.DateTimeFormat("ru-RU", { timeZone: zone, ...options }).format(
    new Date(timestamp),
  );
export const dayLabel = (isoDay: string, options: Intl.DateTimeFormatOptions) =>
  date(isoDay + "T12:00:00Z", "UTC", options);
export function initials(name: string) {
  return name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part[0])
    .join("")
    .toUpperCase();
}

// Keep ledger integer precision even above JavaScript's safe integer range.
export function money(minor: string, currency: string) {
  const format = new Intl.NumberFormat("ru-RU", {
    style: "currency",
    currency,
  });
  const digits = format.resolvedOptions().maximumFractionDigits ?? 2;
  const amount = BigInt(minor),
    unit = BigInt("1" + "0".repeat(digits)),
    zero = BigInt(0),
    whole = amount / unit;
  const remainder = (amount < zero ? -amount : amount) % unit;
  return format
    .formatToParts(whole === zero && amount < zero ? -0 : whole)
    .map((part) =>
      part.type === "fraction"
        ? remainder.toString().padStart(digits, "0")
        : part.value,
    )
    .join("");
}
