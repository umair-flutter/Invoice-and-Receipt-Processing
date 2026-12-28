"use client";

import { useEffect, useState } from "react";
import Shell from "@/components/Shell";
import { api } from "@/lib/api";
import { day, money } from "@/lib/format";

type PO = { id: string; po_number: string; vendor_name: string; total: number; currency: string; status: string;
  description: string | null; billed_amount: number; created_at: string };

const EMPTY = { po_number: "", vendor_name: "", total: "", currency: "USD", description: "" };

export default function PurchaseOrdersPage() {
  const [pos, setPos] = useState<PO[]>([]);
  const [form, setForm] = useState(EMPTY);
  const [error, setError] = useState("");

  const load = () => api<PO[]>("/purchase-orders").then(setPos);
  useEffect(() => { load(); }, []);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      await api("/purchase-orders", { method: "POST", json: { ...form, total: Number(form.total) } });
      setForm(EMPTY);
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function importCsv(file: File) {
    // columns: po_number,vendor_name,total,currency,description
    const rows = (await file.text()).split(/\r?\n/).slice(1).filter(Boolean);
    let ok = 0;
    for (const r of rows) {
      const [po_number, vendor_name, total, currency, description] = r.split(",").map((x) => x.trim().replace(/^"|"$/g, ""));
      try {
        await api("/purchase-orders", { method: "POST", json: { po_number, vendor_name, total: Number(total), currency: currency || "USD", description } });
        ok++;
      } catch { /* skip duplicates */ }
    }
    setError(`Imported ${ok} of ${rows.length} rows.`);
    load();
  }

  return (
    <Shell>
      <div className="space-y-4">
        <form onSubmit={create} className="card grid grid-cols-2 items-end gap-3 p-4 md:grid-cols-6">
          <div><label className="label">PO number</label><input className="input" required value={form.po_number} onChange={(e) => setForm({ ...form, po_number: e.target.value })} /></div>
          <div className="md:col-span-2"><label className="label">Vendor</label><input className="input" required value={form.vendor_name} onChange={(e) => setForm({ ...form, vendor_name: e.target.value })} /></div>
          <div><label className="label">Total</label><input className="input" required type="number" step="0.01" value={form.total} onChange={(e) => setForm({ ...form, total: e.target.value })} /></div>
          <div><label className="label">Currency</label><input className="input" value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase() })} /></div>
          <button className="btn-primary">Add PO</button>
          <div className="col-span-full flex items-center gap-3 text-sm text-gray-600">
            <label className="btn-ghost cursor-pointer">Import CSV<input type="file" accept=".csv" className="hidden" onChange={(e) => e.target.files?.[0] && importCsv(e.target.files[0])} /></label>
            <span className="text-xs text-gray-400">Columns: po_number, vendor_name, total, currency, description</span>
            {error && <span className="text-amber-700">{error}</span>}
          </div>
        </form>

        <div className="card">
          <table className="min-w-full divide-y divide-gray-100">
            <thead className="bg-gray-50"><tr><th className="th">PO</th><th className="th">Vendor</th><th className="th text-right">Total</th><th className="th text-right">Billed</th><th className="th">Status</th><th className="th">Created</th><th /></tr></thead>
            <tbody className="divide-y divide-gray-100">
              {pos.map((p) => (
                <tr key={p.id}>
                  <td className="td font-medium">{p.po_number}</td>
                  <td className="td">{p.vendor_name}</td>
                  <td className="td text-right">{money(p.total, p.currency)}</td>
                  <td className="td text-right">{money(p.billed_amount, p.currency)}</td>
                  <td className="td"><span className={`badge ${p.status === "open" ? "bg-emerald-50 text-emerald-700" : p.status === "matched" ? "bg-amber-50 text-amber-700" : "bg-gray-100 text-gray-600"}`}>{p.status}</span></td>
                  <td className="td">{day(p.created_at)}</td>
                  <td className="td text-right">
                    <button className="text-xs text-gray-500 hover:text-red-600" onClick={async () => { if (confirm(`Delete ${p.po_number}?`)) { await api(`/purchase-orders/${p.id}`, { method: "DELETE" }); load(); } }}>Delete</button>
                  </td>
                </tr>
              ))}
              {pos.length === 0 && <tr><td colSpan={7} className="p-8 text-center text-sm text-gray-500">Add purchase orders so invoices can be matched against them automatically.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </Shell>
  );
}
