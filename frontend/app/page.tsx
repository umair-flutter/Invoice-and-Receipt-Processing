"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import Shell from "@/components/Shell";
import { api, download, type InvoiceSummary } from "@/lib/api";
import { STATUS_LABEL, STATUS_STYLE, day, daysUntil, money } from "@/lib/format";

type Stats = {
  by_status: Record<string, number>; to_review: number; failed: number; unpaid_count: number;
  unpaid_by_currency: Record<string, number>; overdue_count: number; due_7_days: number;
  processed_this_month: number; auto_approval_rate: number;
};

const TABS = [
  { key: "review", label: "To review", status: "NEEDS_REVIEW,READY,PENDING_APPROVAL,ERROR" },
  { key: "approved", label: "Approved", status: "APPROVED" },
  { key: "synced", label: "Synced", status: "SYNCED" },
  { key: "failed", label: "Failed", status: "FAILED,ERROR" },
  { key: "due", label: "Due soon", due: "soon" },
  { key: "rejected", label: "Rejected", status: "REJECTED" },
  { key: "all", label: "All" },
];

function Dashboard() {
  const params = useSearchParams();
  const router = useRouter();
  const tab = TABS.find((t) => t.key === (params.get("filter") || "review")) || TABS[0];
  const [q, setQ] = useState("");
  const [items, setItems] = useState<InvoiceSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [stats, setStats] = useState<Stats | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [msg, setMsg] = useState("");

  const query = useCallback(() => {
    const sp = new URLSearchParams({ page: String(page), page_size: "50" });
    if (tab.status) sp.set("status", tab.status);
    if (tab.due) sp.set("due", tab.due);
    if (q) sp.set("q", q);
    if (tab.key === "due") sp.set("sort", "due_date");
    return sp;
  }, [page, q, tab]);

  const load = useCallback(async () => {
    const [list, s] = await Promise.all([
      api<{ items: InvoiceSummary[]; total: number }>(`/invoices?${query()}`),
      api<Stats>("/invoices/stats"),
    ]);
    setItems(list.items);
    setTotal(list.total);
    setStats(s);
  }, [query]);

  useEffect(() => { load(); }, [load]);
  // refresh while something is processing
  useEffect(() => {
    if (!items.some((i) => i.status === "PROCESSING" || i.status === "NEW")) return;
    const t = setTimeout(load, 3000);
    return () => clearTimeout(t);
  }, [items, load]);

  async function bulk(action: string) {
    if (!selected.size) return;
    let reason: string | undefined;
    if (action === "reject") {
      reason = prompt("Reason for rejecting?") || undefined;
      if (!reason) return;
    }
    if (action === "delete" && !confirm(`Delete ${selected.size} invoice(s)? This cannot be undone.`)) return;
    const r = await api<{ results: { ok: boolean; error?: unknown }[] }>("/invoices/bulk", {
      method: "POST", json: { ids: [...selected], action, reason },
    });
    const failed = r.results.filter((x) => !x.ok).length;
    setMsg(`${r.results.length - failed} done${failed ? `, ${failed} failed (open them to see why)` : ""}.`);
    setSelected(new Set());
    load();
  }

  function exportFile(format: "csv" | "xlsx") {
    const sp = query();
    sp.delete("page"); sp.delete("page_size"); sp.delete("sort");
    sp.set("format", format);
    if (selected.size) sp.set("ids", [...selected].join(","));
    download(`/invoices/export?${sp}`, `invoices.${format}`);
  }

  const allChecked = items.length > 0 && items.every((i) => selected.has(i.id));

  return (
    <div className="space-y-4">
      {stats && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
          <StatCard label="To review" value={stats.to_review} tone={stats.to_review ? "amber" : undefined} href="/?filter=review" />
          <StatCard label="Failed" value={stats.failed} tone={stats.failed ? "red" : undefined} href="/?filter=failed" />
          <StatCard label="Overdue / due in 7 days" value={`${stats.overdue_count} / ${stats.due_7_days}`} tone={stats.overdue_count ? "red" : undefined} href="/?filter=due" />
          <StatCard label="Unpaid approved bills"
            value={Object.entries(stats.unpaid_by_currency).map(([c, v]) => money(v, c)).join(" · ") || "—"} />
          <StatCard label="This month (auto-approved)" value={`${stats.processed_this_month} (${Math.round(stats.auto_approval_rate * 100)}%)`} />
        </div>
      )}

      <div className="card">
        <div className="flex flex-wrap items-center gap-2 border-b border-gray-200 p-3">
          <div className="flex flex-wrap gap-1">
            {TABS.map((t) => (
              <button key={t.key} onClick={() => { setPage(1); setSelected(new Set()); router.push(`/?filter=${t.key}`); }}
                className={`rounded-md px-3 py-1.5 text-sm ${t.key === tab.key ? "bg-gray-900 text-white" : "text-gray-600 hover:bg-gray-100"}`}>
                {t.label}
                {t.key === "review" && stats ? <span className="ml-1 opacity-70">{stats.to_review}</span> : null}
              </button>
            ))}
          </div>
          <input className="input ml-auto max-w-xs" placeholder="Search vendor, number, PO, file…" value={q}
            onChange={(e) => { setPage(1); setQ(e.target.value); }} />
          <button className="btn-ghost" onClick={() => exportFile("csv")}>Export CSV</button>
          <button className="btn-ghost" onClick={() => exportFile("xlsx")}>Export Excel</button>
          <Link href="/upload" className="btn-primary">Upload</Link>
        </div>

        {selected.size > 0 && (
          <div className="flex items-center gap-2 border-b border-gray-200 bg-brand-50 px-3 py-2 text-sm">
            <span className="font-medium">{selected.size} selected</span>
            <button className="btn-success" onClick={() => bulk("approve")}>Approve</button>
            <button className="btn-ghost" onClick={() => bulk("sync")}>Sync</button>
            <button className="btn-ghost" onClick={() => bulk("reprocess")}>Re-extract</button>
            <button className="btn-ghost" onClick={() => bulk("mark_paid")}>Toggle paid</button>
            <button className="btn-danger" onClick={() => bulk("reject")}>Reject</button>
            <button className="btn-danger" onClick={() => bulk("delete")}>Delete</button>
          </div>
        )}
        {msg && <div className="border-b border-gray-200 px-3 py-2 text-sm text-gray-700">{msg}</div>}

        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-100">
            <thead className="bg-gray-50">
              <tr>
                <th className="th w-8">
                  <input type="checkbox" checked={allChecked}
                    onChange={() => setSelected(allChecked ? new Set() : new Set(items.map((i) => i.id)))} />
                </th>
                <th className="th">Status</th><th className="th">Vendor</th><th className="th">Number</th>
                <th className="th">Date</th><th className="th">Due</th><th className="th text-right">Total</th>
                <th className="th">Category</th><th className="th">Checks</th><th className="th">Source</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {items.map((i) => {
                const d = daysUntil(i.due_date);
                return (
                  <tr key={i.id} className="cursor-pointer hover:bg-gray-50" onClick={() => router.push(`/invoices/${i.id}`)}>
                    <td className="td" onClick={(e) => e.stopPropagation()}>
                      <input type="checkbox" checked={selected.has(i.id)} onChange={() => {
                        const s = new Set(selected); if (s.has(i.id)) s.delete(i.id); else s.add(i.id); setSelected(s);
                      }} />
                    </td>
                    <td className="td"><span className={`badge ${STATUS_STYLE[i.status]}`}>{STATUS_LABEL[i.status] || i.status}</span>
                      {i.payment_status === "paid" && <span className="badge ml-1 bg-gray-100 text-gray-600">Paid</span>}</td>
                    <td className="td font-medium">{i.vendor_name || <span className="text-gray-400">{i.file_name}</span>}
                      {i.document_type && i.document_type !== "invoice" && <span className="ml-1 text-xs text-gray-500">({i.document_type.replace("_", " ")})</span>}</td>
                    <td className="td">{i.invoice_number || "—"}</td>
                    <td className="td">{day(i.invoice_date)}</td>
                    <td className={`td ${i.payment_status === "unpaid" && d !== null && d < 0 && ["APPROVED", "SYNCED"].includes(i.status) ? "font-medium text-red-600" : ""}`}>{day(i.due_date)}</td>
                    <td className="td text-right tabular-nums">{money(i.total, i.currency)}</td>
                    <td className="td text-gray-600">{i.category_name || "—"}</td>
                    <td className="td">
                      {i.issue_count > 0 ? <span className="text-amber-700">{i.issue_count} issue{i.issue_count > 1 ? "s" : ""}</span>
                        : i.min_confidence !== null ? <span className="text-emerald-700">✓</span> : "—"}
                      {i.min_confidence !== null && <span className="ml-1 text-xs text-gray-400">{Math.round(i.min_confidence * 100)}%</span>}
                    </td>
                    <td className="td text-xs text-gray-500">{i.source}</td>
                  </tr>
                );
              })}
              {items.length === 0 && (
                <tr><td colSpan={10} className="p-10 text-center text-sm text-gray-500">Nothing here. <Link href="/upload" className="text-brand-600 underline">Upload invoices</Link> or forward them to your invoices inbox.</td></tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="flex items-center justify-between p-3 text-sm text-gray-600">
          <span>{total} invoice(s)</span>
          <div className="flex gap-2">
            <button className="btn-ghost" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
            <button className="btn-ghost" disabled={page * 50 >= total} onClick={() => setPage(page + 1)}>Next</button>
          </div>
        </div>
      </div>
    </div>
  );
}

function StatCard({ label, value, tone, href }: { label: string; value: React.ReactNode; tone?: "amber" | "red"; href?: string }) {
  const color = tone === "amber" ? "text-amber-700" : tone === "red" ? "text-red-600" : "text-gray-900";
  const body = (
    <div className="card p-3">
      <div className="text-xs text-gray-500">{label}</div>
      <div className={`mt-1 truncate text-xl font-semibold ${color}`}>{value}</div>
    </div>
  );
  return href ? <Link href={href}>{body}</Link> : body;
}

export default function Page() {
  return (
    <Shell>
      <Suspense>
        <Dashboard />
      </Suspense>
    </Shell>
  );
}
