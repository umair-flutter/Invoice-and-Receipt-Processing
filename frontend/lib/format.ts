export function money(v: number | null | undefined, currency?: string | null) {
  if (v === null || v === undefined) return "—";
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: currency || "USD" }).format(v);
  } catch {
    return `${currency ?? ""} ${v.toFixed(2)}`;
  }
}

export function day(v: string | null | undefined) {
  if (!v) return "—";
  const d = new Date(v.length === 10 ? v + "T00:00:00" : v);
  return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

export function daysUntil(v: string | null | undefined) {
  if (!v) return null;
  const d = new Date(v + "T00:00:00").getTime();
  const t = new Date(new Date().toDateString()).getTime();
  return Math.round((d - t) / 86400000);
}

export const STATUS_STYLE: Record<string, string> = {
  NEW: "bg-gray-100 text-gray-700",
  PROCESSING: "bg-blue-50 text-blue-700 animate-pulse",
  NEEDS_REVIEW: "bg-amber-100 text-amber-800",
  READY: "bg-emerald-50 text-emerald-700",
  PENDING_APPROVAL: "bg-violet-100 text-violet-700",
  APPROVED: "bg-emerald-100 text-emerald-800",
  SYNCED: "bg-brand-100 text-brand-700",
  FAILED: "bg-red-100 text-red-700",
  REJECTED: "bg-gray-200 text-gray-600",
  ERROR: "bg-red-100 text-red-700",
};

export const STATUS_LABEL: Record<string, string> = {
  NEW: "New",
  PROCESSING: "Processing",
  NEEDS_REVIEW: "Needs review",
  READY: "Ready",
  PENDING_APPROVAL: "Pending approval",
  APPROVED: "Approved",
  SYNCED: "Synced",
  FAILED: "Sync failed",
  REJECTED: "Rejected",
  ERROR: "Extraction error",
};
