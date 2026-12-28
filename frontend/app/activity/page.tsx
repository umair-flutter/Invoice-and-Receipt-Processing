"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import Shell from "@/components/Shell";
import { api } from "@/lib/api";

type Row = { id: string; invoice_id: string | null; invoice: string | null; actor: string; action: string; details: Record<string, unknown>; created_at: string };

const ACTIONS = ["", "uploaded", "extracted", "edited", "approved", "auto_approved", "rejected", "synced", "sync_failed",
  "commented", "settings_updated", "deleted"];

const TONE: Record<string, string> = {
  approved: "text-emerald-700", auto_approved: "text-emerald-700", synced: "text-brand-700",
  rejected: "text-red-700", sync_failed: "text-red-700", extraction_failed: "text-red-700", deleted: "text-red-700",
};

function describe(r: Row) {
  const d = r.details || {};
  if (r.action === "edited" && d.changes) return `changed ${Object.keys(d.changes as object).join(", ")}`;
  if (r.action === "extracted") return `${d.status ?? ""} · ${d.method ?? ""}`;
  if (r.action === "rejected" && d.reason) return String(d.reason);
  if ((r.action === "sync_failed" || r.action === "extraction_failed") && d.error) return String(d.error);
  if (r.action === "synced" && d.external_id) return `${d.provider} #${d.external_id}`;
  if (r.action === "uploaded") return `${d.file ?? ""}${d.sender ? ` from ${d.sender}` : ""}`;
  return "";
}

export default function ActivityPage() {
  const [rows, setRows] = useState<Row[]>([]);
  const [action, setAction] = useState("");
  const [actor, setActor] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    const p = new URLSearchParams({ limit: "200" });
    if (action) p.set("action", action);
    if (actor) p.set("actor", actor);
    api<Row[]>(`/reports/activity?${p}`).then((r) => { setRows(r); setError(""); }).catch((e) => setError(e.message));
  }, [action, actor]);

  return (
    <Shell>
      <div className="card">
        <div className="flex flex-wrap items-center gap-2 border-b border-gray-200 p-3">
          <h1 className="font-semibold">Activity</h1>
          <span className="text-xs text-gray-500">Audit trail of everything that happened</span>
          <select className="input ml-auto w-44" value={action} onChange={(e) => setAction(e.target.value)} aria-label="Action">
            {ACTIONS.map((a) => <option key={a} value={a}>{a ? a.replace(/_/g, " ") : "All actions"}</option>)}
          </select>
          <input className="input w-56" placeholder="Filter by person…" value={actor} onChange={(e) => setActor(e.target.value)} />
        </div>
        {error && <p className="p-4 text-sm text-red-700">{error}</p>}
        <table className="min-w-full divide-y divide-gray-100">
          <thead><tr><th className="th">When</th><th className="th">Who</th><th className="th">What</th><th className="th">Invoice</th><th className="th">Details</th></tr></thead>
          <tbody className="divide-y divide-gray-100">
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="td whitespace-nowrap text-gray-500">{new Date(r.created_at).toLocaleString()}</td>
                <td className="td">{r.actor}</td>
                <td className={`td font-medium ${TONE[r.action] ?? ""}`}>{r.action.replace(/_/g, " ")}</td>
                <td className="td">{r.invoice_id ? <Link className="text-brand-700 hover:underline" href={`/invoices/${r.invoice_id}`}>{r.invoice || "open"}</Link> : "—"}</td>
                <td className="td max-w-md truncate text-gray-600">{describe(r)}</td>
              </tr>
            ))}
            {!rows.length && !error && <tr><td colSpan={5} className="p-6 text-center text-sm text-gray-500">Nothing yet.</td></tr>}
          </tbody>
        </table>
      </div>
    </Shell>
  );
}
