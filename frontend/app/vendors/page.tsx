"use client";

import { useEffect, useState } from "react";
import Shell from "@/components/Shell";
import { api } from "@/lib/api";
import { money } from "@/lib/format";

type Vendor = {
  id: string; name: string; aliases: string[]; email: string | null; tax_id: string | null;
  default_category: string | null; default_category_name: string | null;
  category_stats: Record<string, { name: string; count: number }>; invoice_count: number;
};
type VendorDetail = Vendor & { extraction_hints: string | null; spend: { currency: string; total: number; count: number }[] };
type Account = { id: string; name: string };

export default function VendorsPage() {
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<VendorDetail | null>(null);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [mergeId, setMergeId] = useState("");
  const [msg, setMsg] = useState("");

  const load = () => api<Vendor[]>(`/vendors${q ? `?q=${encodeURIComponent(q)}` : ""}`).then(setVendors);
  useEffect(() => { load(); }, [q]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { api<{ accounts: Account[] }>("/integrations/accounts").then((r) => setAccounts(r.accounts)).catch(() => {}); }, []);

  async function openVendor(id: string) {
    setOpen(await api<VendorDetail>(`/vendors/${id}`));
    setMergeId("");
    setMsg("");
  }

  async function save() {
    if (!open) return;
    await api(`/vendors/${open.id}`, { method: "PATCH", json: {
      name: open.name, email: open.email, tax_id: open.tax_id, default_category: open.default_category || null,
      default_category_name: open.default_category_name || null, extraction_hints: open.extraction_hints || null,
    } });
    setMsg("Saved");
    load();
  }

  async function merge() {
    if (!open || !mergeId) return;
    if (!confirm("Merge the selected vendor into this one? Its invoices move here.")) return;
    await api(`/vendors/${open.id}/merge/${mergeId}`, { method: "POST" });
    await openVendor(open.id);
    load();
  }

  return (
    <Shell>
      <div className="grid gap-4 lg:grid-cols-[1fr_420px]">
        <div className="card">
          <div className="flex items-center gap-2 border-b border-gray-200 p-3">
            <h1 className="font-semibold">Vendors</h1>
            <input className="input ml-auto max-w-xs" placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          <table className="min-w-full divide-y divide-gray-100">
            <thead className="bg-gray-50"><tr><th className="th">Name</th><th className="th">Default category</th><th className="th">Learned categories</th><th className="th text-right">Bills</th></tr></thead>
            <tbody className="divide-y divide-gray-100">
              {vendors.map((v) => (
                <tr key={v.id} className={`cursor-pointer hover:bg-gray-50 ${open?.id === v.id ? "bg-brand-50" : ""}`} onClick={() => openVendor(v.id)}>
                  <td className="td font-medium">{v.name}{v.aliases.length > 0 && <span className="ml-1 text-xs text-gray-400">+{v.aliases.length} alias</span>}</td>
                  <td className="td">{v.default_category_name || "—"}</td>
                  <td className="td text-xs text-gray-600">
                    {Object.values(v.category_stats || {}).sort((a, b) => b.count - a.count).slice(0, 3).map((c) => `${c.name} (${c.count})`).join(", ") || "—"}
                  </td>
                  <td className="td text-right">{v.invoice_count}</td>
                </tr>
              ))}
              {vendors.length === 0 && <tr><td colSpan={4} className="p-8 text-center text-sm text-gray-500">Vendors are created automatically from processed invoices.</td></tr>}
            </tbody>
          </table>
        </div>

        {open && (
          <div className="card h-fit space-y-3 p-4">
            <div>
              <label className="label">Name</label>
              <input className="input" value={open.name} onChange={(e) => setOpen({ ...open, name: e.target.value })} />
            </div>
            {open.aliases.length > 0 && <p className="text-xs text-gray-500">Also seen as: {open.aliases.join(", ")}</p>}
            <div className="grid grid-cols-2 gap-2">
              <div><label className="label">Email</label><input className="input" value={open.email || ""} onChange={(e) => setOpen({ ...open, email: e.target.value })} /></div>
              <div><label className="label">Tax ID</label><input className="input" value={open.tax_id || ""} onChange={(e) => setOpen({ ...open, tax_id: e.target.value })} /></div>
            </div>
            <div>
              <label className="label">Default expense category (overrides learning)</label>
              {accounts.length ? (
                <select className="input" value={open.default_category || ""} onChange={(e) => {
                  const a = accounts.find((x) => x.id === e.target.value);
                  setOpen({ ...open, default_category: e.target.value, default_category_name: a?.name || null });
                }}>
                  <option value="">— learn automatically —</option>
                  {accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
                </select>
              ) : (
                <div className="grid grid-cols-2 gap-2">
                  <input className="input" placeholder="Account id" value={open.default_category || ""} onChange={(e) => setOpen({ ...open, default_category: e.target.value })} />
                  <input className="input" placeholder="Name" value={open.default_category_name || ""} onChange={(e) => setOpen({ ...open, default_category_name: e.target.value })} />
                </div>
              )}
            </div>
            <div>
              <label className="label">Extraction hints (sent to the AI for this vendor)</label>
              <textarea className="input" rows={3} value={open.extraction_hints || ""} placeholder="e.g. Dates are DD/MM/YYYY. The invoice number is labelled 'Ref'."
                onChange={(e) => setOpen({ ...open, extraction_hints: e.target.value })} />
            </div>
            <div className="text-sm text-gray-600">Spend: {open.spend.map((s) => `${money(s.total, s.currency)} (${s.count})`).join(" · ") || "—"}</div>
            <div className="flex items-center gap-2">
              <button className="btn-primary" onClick={save}>Save</button>
              {msg && <span className="text-sm text-emerald-700">{msg}</span>}
            </div>
            <div className="border-t border-gray-200 pt-3">
              <label className="label">Merge a duplicate vendor into this one</label>
              <div className="flex gap-2">
                <select className="input" value={mergeId} onChange={(e) => setMergeId(e.target.value)}>
                  <option value="">Choose…</option>
                  {vendors.filter((v) => v.id !== open.id).map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
                </select>
                <button className="btn-ghost" disabled={!mergeId} onClick={merge}>Merge</button>
              </div>
            </div>
          </div>
        )}
      </div>
    </Shell>
  );
}
