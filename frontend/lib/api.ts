export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export type Issue = { code: string; severity: "error" | "warning" | "info"; field: string | null; message: string; ref?: string | null };
export type LineItem = { id?: string; position?: number; description: string; quantity: number | null; unit_price: number | null; amount: number; category?: string | null };
export type Comment = { id: string; user_email: string; body: string; created_at: string };
export type Approval = { user_email: string; level: number; action: string; comment: string | null; created_at: string };

export type InvoiceSummary = {
  id: string; status: string; source: string; file_name: string; document_type: string | null;
  vendor_name: string | null; invoice_number: string | null; invoice_date: string | null; due_date: string | null;
  currency: string | null; total: number | null; category_name: string | null; payment_status: string;
  external_id: string | null; min_confidence: number | null; issue_count: number; created_at: string;
};

export type InvoiceDetail = InvoiceSummary & {
  source_email: string | null; source_subject: string | null; file_mime: string; page_count: number;
  extraction_method: string | null; vendor_id: string | null; vendor_address: string | null; vendor_tax_id: string | null;
  subtotal: number | null; tax: number | null; po_number: string | null; payment_terms: string | null;
  category: string | null; category_source: string | null; confidence: Record<string, number>; validation: Issue[];
  notes: string | null; error: string | null; purchase_order_id: string | null; required_approval_levels: number;
  approved_by: string | null; approved_at: string | null; auto_approved: boolean; external_provider: string | null;
  synced_at: string | null; paid_at: string | null; line_items: LineItem[]; approvals: Approval[]; comments?: Comment[]; duplicate_of: string | null;
};

export type User = { id: string; email: string; name: string; role: string; approval_limit: number | null; is_active: boolean };

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, detail: unknown) {
    super(typeof detail === "string" ? detail : (detail as { message?: string })?.message || `Request failed (${status})`);
    this.status = status;
    this.detail = detail;
  }
}

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("token");
}

export function setSession(token: string, user: User) {
  localStorage.setItem("token", token);
  localStorage.setItem("user", JSON.stringify(user));
}

export function clearSession() {
  localStorage.removeItem("token");
  localStorage.removeItem("user");
}

export function currentUser(): User | null {
  if (typeof window === "undefined") return null;
  const raw = localStorage.getItem("user");
  return raw ? (JSON.parse(raw) as User) : null;
}

export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let body = init.body;
  if (init.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(init.json);
  }
  const res = await fetch(`${API_URL}${path}`, { ...init, headers, body });
  if (res.status === 401 && typeof window !== "undefined" && !path.startsWith("/auth/login")) {
    clearSession();
    window.location.href = "/login";
  }
  if (!res.ok) {
    let detail: unknown = res.statusText;
    try {
      detail = (await res.json()).detail;
    } catch {
      /* not json */
    }
    throw new ApiError(res.status, detail);
  }
  const type = res.headers.get("content-type") || "";
  return (type.includes("application/json") ? res.json() : res.text()) as Promise<T>;
}

export async function download(path: string, fallbackName: string) {
  const res = await fetch(`${API_URL}${path}`, { headers: { Authorization: `Bearer ${getToken()}` } });
  if (!res.ok) throw new ApiError(res.status, "Download failed");
  const blob = await res.blob();
  const cd = res.headers.get("content-disposition") || "";
  const name = /filename="([^"]+)"/.exec(cd)?.[1] || fallbackName;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}
