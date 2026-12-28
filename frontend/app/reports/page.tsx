"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import Shell from "@/components/Shell";
import { api, download } from "@/lib/api";
import { money } from "@/lib/format";

type Row = { name: string; total: number; count: number; vendor_id?: string | null };
type Month = { month: string; total: number; count: number };
type Spend = {
  currency: string; currencies: Record<string, number>; total: number; tax: number; count: number; average: number;
  auto_approved: number; by_vendor: Row[]; by_category: Row[]; by_month: Month[];
};

const RANGES: { label: string; from: () => string | null }[] = [
  { label: "This month", from: () => iso(new Date(new Date().getFullYear(), new Date().getMonth(), 1)) },
  { label: "Last 90 days", from: () => iso(new Date(Date.now() - 90 * 86400000)) },
  { label: "This year", from: () => iso(new Date(new Date().getFullYear(), 0, 1)) },
  { label: "All time", from: () => null },
];

function iso(d: Date) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function Bars({ rows, currency }: { rows: Row[]; currency: string }) {
  const max = Math.max(1, ...rows.map((r) => r.total));
  if (!rows.length) return <p className="p-4 text-sm text-gray-500">No approved invoices in this period.</p>;
  return (
    <ul className="space-y-2 p-4">
      {rows.map((r) => (
        <li key={r.name}>
          <div className="flex justify-between text-sm">
            <span className="truncate pr-2 text-gray-800">{r.name}</span>
            <span className="shrink-0 tabular-nums text-gray-700">{money(r.total, currency)} <span className="text-xs text-gray-400">· {r.count}</span></span>
          </div>
          <div className="mt-1 h-2 rounded-full bg-gray-100">
            <div className="h-2 rounded-full bg-brand-600" style={{ width: `${(r.total / max) * 100}%` }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

export default function ReportsPage() {
  const [range, setRange] = useState(3);
  const [currency, setCurrency] = useState("");
  const [data, setData] = useState<Spend | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const p = new URLSearchParams();
    const from = RANGES[range].from();
    if (from) p.set("date_from", from);
    if (currency) p.set("currency", currency);
    api<Spend>(`/reports/spend?${p}`).then(setData).catch((e) => setError(e.message));
  }, [range, currency]);

  const maxMonth = Math.max(1, ...(data?.by_month.map((m) => m.total) ?? [1]));
  const exportFrom = RANGES[range].from();

  return (
    <Shell>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <h1 className="text-lg font-semibold">Spend report</h1>
        <div className="ml-auto flex flex-wrap gap-1">
          {RANGES.map((r, i) => (
            <button key={r.label} className={i === range ? "btn-primary" : "btn-ghost"} onClick={() => setRange(i)}>{r.label}</button>
          ))}
          {data && Object.keys(data.currencies).length > 1 && (
            <select className="input w-24" value={currency || data.currency} onChange={(e) => setCurrency(e.target.value)} aria-label="Currency">
              {Object.keys(data.currencies).map((c) => <option key={c}>{c}</option>)}
            </select>
          )}
          <button className="btn-ghost" onClick={() => download(`/invoices/export?format=xlsx&status=APPROVED,SYNCED${exportFrom ? `&date_from=${exportFrom}` : ""}`, "spend.xlsx")}>Export Excel</button>
        </div>
      </div>
      {error && <div className="card mb-4 p-3 text-sm text-red-700">{error}</div>}
      {data && (
        <>
          <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-5">
            {[
              ["Approved spend", money(data.total, data.currency)],
              ["Invoices", String(data.count)],
              ["Average invoice", money(data.average, data.currency)],
              ["Tax paid", money(data.tax, data.currency)],
              ["Auto-approved", data.count ? `${Math.round((data.auto_approved / data.count) * 100)}%` : "—"],
            ].map(([label, value]) => (
              <div key={label} className="card p-4">
                <div className="text-xs font-medium text-gray-500">{label}</div>
                <div className="mt-1 text-xl font-semibold tabular-nums">{value}</div>
              </div>
            ))}
          </div>

          <div className="card mb-4">
            <div className="border-b border-gray-200 p-3 font-medium">Spend by month</div>
            {data.by_month.length === 0 ? <p className="p-4 text-sm text-gray-500">No data.</p> : (
              <div className="flex h-56 items-end gap-2 overflow-x-auto p-4">
                {data.by_month.map((m) => (
                  <div key={m.month} className="flex min-w-[48px] flex-1 flex-col items-center gap-1" title={`${m.month}: ${money(m.total, data.currency)} (${m.count})`}>
                    <span className="text-[10px] tabular-nums text-gray-500">{Math.round(m.total).toLocaleString()}</span>
                    <div className="w-full rounded-t bg-brand-600" style={{ height: `${Math.max(2, (m.total / maxMonth) * 160)}px` }} />
                    <span className="text-xs text-gray-600">{m.month}</span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <div className="card">
              <div className="flex border-b border-gray-200 p-3 font-medium">Top vendors <Link href="/vendors" className="ml-auto text-sm font-normal text-brand-700">All vendors →</Link></div>
              <Bars rows={data.by_vendor} currency={data.currency} />
            </div>
            <div className="card">
              <div className="border-b border-gray-200 p-3 font-medium">By expense category</div>
              <Bars rows={data.by_category} currency={data.currency} />
            </div>
          </div>
          <p className="mt-3 text-xs text-gray-400">Counts approved and synced invoices by invoice date, in {data.currency}.</p>
        </>
      )}
    </Shell>
  );
}
