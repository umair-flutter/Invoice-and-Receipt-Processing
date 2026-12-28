"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import Comments from "@/components/Comments";
import Shell from "@/components/Shell";
import { API_URL, ApiError, api, currentUser, type InvoiceDetail, type Issue, type LineItem } from "@/lib/api";
import { STATUS_LABEL, STATUS_STYLE, day, money } from "@/lib/format";

type Form = {
  document_type: string; vendor_name: string; vendor_address: string; vendor_tax_id: string; invoice_number: string;
  invoice_date: string; due_date: string; currency: string; subtotal: string; tax: string; total: string;
  po_number: string; payment_terms: string; category: string; category_name: string; notes: string;
};
type Account = { id: string; name: string };
type AuditRow = { actor: string; action: string; details: Record<string, unknown>; created_at: string };

const EDITABLE = ["NEEDS_REVIEW", "READY", "PENDING_APPROVAL", "FAILED", "ERROR"];
const APPROVABLE = ["NEEDS_REVIEW", "READY", "PENDING_APPROVAL"];
const s = (v: unknown) => (v === null || v === undefined ? "" : String(v));
const n = (v: string) => (v.trim() === "" ? null : Number(v.replace(/,/g, "")));

function toForm(inv: InvoiceDetail): Form {
  return {
    document_type: s(inv.document_type || "invoice"), vendor_name: s(inv.vendor_name), vendor_address: s(inv.vendor_address),
    vendor_tax_id: s(inv.vendor_tax_id), invoice_number: s(inv.invoice_number), invoice_date: s(inv.invoice_date),
    due_date: s(inv.due_date), currency: s(inv.currency), subtotal: s(inv.subtotal), tax: s(inv.tax), total: s(inv.total),
    po_number: s(inv.po_number), payment_terms: s(inv.payment_terms), category: s(inv.category),
    category_name: s(inv.category_name), notes: s(inv.notes),
  };
}

export default function ReviewPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [inv, setInv] = useState<InvoiceDetail | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [lines, setLines] = useState<LineItem[]>([]);
  const [dirty, setDirty] = useState(false);
  const [fileUrl, setFileUrl] = useState("");
  const [threshold, setThreshold] = useState(0.8);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [queue, setQueue] = useState<string[]>([]);
  const [audit, setAudit] = useState<AuditRow[]>([]);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState<string>("");
  const [blocking, setBlocking] = useState<Issue[]>([]);
  const [zoom, setZoom] = useState(1);
  const [rotate, setRotate] = useState(0);
  const user = typeof window !== "undefined" ? currentUser() : null;

  const load = useCallback(async () => {
    const data = await api<InvoiceDetail>(`/invoices/${id}`);
    setInv(data);
    setForm(toForm(data));
    setLines(data.line_items.map((l) => ({ ...l })));
    setDirty(false);
    api<AuditRow[]>(`/invoices/${id}/audit`).then(setAudit).catch(() => {});
  }, [id]);

  useEffect(() => {
    load().catch((e) => setError(e.message));
    api<{ token: string }>(`/invoices/${id}/file-token`).then((t) => setFileUrl(`${API_URL}/invoices/${id}/file?token=${t.token}`)).catch(() => {});
    api<Record<string, number>>("/settings").then((st) => setThreshold(Number(st.low_confidence_threshold) || 0.8)).catch(() => {});
    api<{ accounts: Account[] }>("/integrations/accounts").then((r) => setAccounts(r.accounts)).catch(() => {});
    api<{ items: { id: string }[] }>("/invoices?status=NEEDS_REVIEW,READY,PENDING_APPROVAL&sort=created_at&page_size=200")
      .then((r) => setQueue(r.items.map((i) => i.id))).catch(() => {});
  }, [id, load]);

  // poll while processing
  useEffect(() => {
    if (!inv || !["NEW", "PROCESSING"].includes(inv.status)) return;
    const t = setTimeout(() => load(), 2500);
    return () => clearTimeout(t);
  }, [inv, load]);

  const editable = inv ? EDITABLE.includes(inv.status) : false;
  const nextId = useMemo(() => {
    const rest = queue.filter((q) => q !== id);
    const idx = queue.indexOf(id);
    return idx >= 0 && idx < queue.length - 1 ? queue[idx + 1] : rest[0];
  }, [queue, id]);

  // live math in the browser, same rules as the server
  const sums = useMemo(() => {
    const lineSum = Math.round(lines.reduce((a, l) => a + (Number(l.amount) || 0), 0) * 100) / 100;
    const sub = form ? n(form.subtotal) : null;
    const tax = form ? n(form.tax) ?? 0 : 0;
    const tot = form ? n(form.total) : null;
    return {
      lineSum,
      linesOk: sub === null || lines.length === 0 || Math.abs(lineSum - sub) <= 0.01 || (tot !== null && Math.abs(lineSum - tot) <= 0.01),
      totalOk: sub === null || tot === null || Math.abs(sub + tax - tot) <= 0.01,
      expected: sub !== null ? Math.round((sub + tax) * 100) / 100 : null,
      missingTotal: tot === null,
    };
  }, [lines, form]);

  function set<K extends keyof Form>(k: K, v: string) {
    if (!form) return;
    setForm({ ...form, [k]: v });
    setDirty(true);
  }

  function setLine(i: number, k: keyof LineItem, v: string) {
    const copy = [...lines];
    const row = { ...copy[i] } as LineItem;
    if (k === "description" || k === "category") (row[k] as string | null) = v;
    else (row[k] as number | null) = v === "" ? null : Number(v);
    if ((k === "quantity" || k === "unit_price") && row.quantity != null && row.unit_price != null) {
      row.amount = Math.round(row.quantity * row.unit_price * 100) / 100;
    }
    copy[i] = row;
    setLines(copy);
    setDirty(true);
  }

  async function save(): Promise<boolean> {
    if (!form || !inv) return false;
    setBusy("save");
    setError("");
    try {
      const body = {
        ...form,
        vendor_address: form.vendor_address || null, vendor_tax_id: form.vendor_tax_id || null,
        invoice_number: form.invoice_number || null, invoice_date: form.invoice_date || null,
        due_date: form.due_date || null, currency: form.currency || null, po_number: form.po_number || null,
        payment_terms: form.payment_terms || null, category: form.category || null,
        category_name: form.category_name || null, notes: form.notes || null,
        subtotal: n(form.subtotal), tax: n(form.tax), total: n(form.total),
        line_items: lines.map((l) => ({ description: l.description || "", quantity: l.quantity, unit_price: l.unit_price,
          amount: Number(l.amount) || 0, category: l.category || null })),
      };
      const data = await api<InvoiceDetail>(`/invoices/${id}`, { method: "PATCH", json: body });
      setInv(data); setForm(toForm(data)); setLines(data.line_items); setDirty(false);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy("");
    }
  }

  async function act(action: "approve" | "reject" | "sync" | "reprocess" | "mark-paid", body: object = {}) {
    setBusy(action);
    setError("");
    setBlocking([]);
    try {
      if (dirty && action === "approve" && !(await save())) return;
      const data = await api<InvoiceDetail>(`/invoices/${id}/${action}`, { method: "POST", json: body });
      setInv(data); setForm(toForm(data)); setLines(data.line_items);
      api<AuditRow[]>(`/invoices/${id}/audit`).then(setAudit).catch(() => {});
      if (action === "approve" && ["APPROVED", "SYNCED"].includes(data.status) && nextId) router.push(`/invoices/${nextId}`);
    } catch (e) {
      const err = e as ApiError;
      setError(err.message);
      const d = err.detail as { issues?: Issue[] } | undefined;
      if (d?.issues) setBlocking(d.issues);
    } finally {
      setBusy("");
    }
  }

  // keyboard: Ctrl+S save, Ctrl+Enter approve, Alt+→ next invoice
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); if (editable) save(); }
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); if (inv && APPROVABLE.includes(inv.status)) act("approve"); }
      if (e.altKey && e.key === "ArrowRight" && nextId) router.push(`/invoices/${nextId}`);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  if (!inv || !form) {
    return <Shell><div className="p-10 text-center text-gray-500">{error || "Loading…"}</div></Shell>;
  }

  const conf = inv.confidence || {};
  const low = (f: string) => conf[f] !== undefined && conf[f] < threshold;
  const fieldIssues = (f: string) => inv.validation.filter((i) => i.field === f && i.severity !== "info");
  const fieldCls = (f: string) =>
    `input ${fieldIssues(f).some((i) => i.severity === "error") ? "border-red-400 bg-red-50" : low(f) ? "border-amber-400 bg-amber-50" : ""}`;
  const isImage = inv.file_mime.startsWith("image/");

  const field = (f: keyof Form, label: string, type = "text", confKey?: string) => (
    <div key={f}>
      <label className="label flex justify-between">
        <span>{label}</span>
        {conf[confKey || f] !== undefined && (
          <span className={low(confKey || f) ? "font-semibold text-amber-700" : "text-gray-400"}>{Math.round(conf[confKey || f] * 100)}%</span>
        )}
      </label>
      <input className={fieldCls(confKey || f)} type={type} value={form[f]} disabled={!editable}
        onChange={(e) => set(f, e.target.value)} />
      {fieldIssues(confKey || f).map((i, k) => (
        <p key={k} className={`mt-0.5 text-xs ${i.severity === "error" ? "text-red-600" : "text-amber-700"}`}>{i.message}</p>
      ))}
    </div>
  );

  return (
    <Shell>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <Link href="/" className="text-sm text-gray-500 hover:underline">← Invoices</Link>
        <h1 className="text-lg font-semibold">{inv.vendor_name || inv.file_name}</h1>
        <span className={`badge ${STATUS_STYLE[inv.status]}`}>{STATUS_LABEL[inv.status] || inv.status}</span>
        {inv.auto_approved && <span className="badge bg-emerald-50 text-emerald-700">auto-approved</span>}
        {inv.payment_status === "paid" && <span className="badge bg-gray-100 text-gray-600">paid</span>}
        <span className="text-xs text-gray-500">
          {inv.source === "email" ? `from ${inv.source_email}` : inv.source} · {inv.extraction_method || "—"} · {inv.page_count} page(s)
        </span>
        <div className="ml-auto flex flex-wrap gap-2">
          {editable && <button className="btn-ghost" disabled={!dirty || !!busy} onClick={save}>{busy === "save" ? "Saving…" : "Save"}</button>}
          {!["APPROVED", "SYNCED", "PROCESSING"].includes(inv.status) &&
            <button className="btn-ghost" disabled={!!busy} onClick={() => act("reprocess")}>{busy === "reprocess" ? "Re-extracting…" : "Re-extract"}</button>}
          {["APPROVED", "FAILED"].includes(inv.status) &&
            <button className="btn-primary" disabled={!!busy} onClick={() => act("sync")}>{busy === "sync" ? "Syncing…" : inv.status === "FAILED" ? "Retry sync" : "Sync to accounting"}</button>}
          {["APPROVED", "SYNCED"].includes(inv.status) &&
            <button className="btn-ghost" disabled={!!busy} onClick={() => act("mark-paid")}>{inv.payment_status === "paid" ? "Mark unpaid" : "Mark paid"}</button>}
          {!["SYNCED", "REJECTED"].includes(inv.status) &&
            <button className="btn-danger" disabled={!!busy} onClick={() => { const r = prompt("Reason for rejecting?"); if (r) act("reject", { reason: r }); }}>Reject</button>}
          {APPROVABLE.includes(inv.status) &&
            <button className="btn-success" disabled={!!busy} onClick={() => act("approve")} title="Ctrl+Enter">
              {busy === "approve" ? "Approving…" : inv.required_approval_levels > 1
                ? `Approve (level ${inv.approvals.filter((a) => a.action === "approved").length + 1}/${inv.required_approval_levels})` : "Approve"}
            </button>}
          {nextId && <button className="btn-ghost" onClick={() => router.push(`/invoices/${nextId}`)} title="Alt+→">Next →</button>}
        </div>
      </div>

      {error && (
        <div className="mb-3 rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700">
          {error}
          {blocking.length > 0 && <ul className="mt-1 list-disc pl-5">{blocking.map((b, i) => <li key={i}>{b.message}</li>)}</ul>}
          {blocking.some((b) => b.code === "duplicate") && user?.role === "admin" && (
            <button className="btn-ghost mt-2" onClick={() => act("approve", { override_duplicate: true })}>Not a duplicate — approve anyway</button>
          )}
        </div>
      )}
      {inv.error && !error && (
        <div className={`mb-3 rounded-md border p-3 text-sm ${inv.status === "SYNCED" ? "border-amber-200 bg-amber-50 text-amber-800" : "border-red-200 bg-red-50 text-red-700"}`}>
          {inv.error}{inv.status === "ERROR" && " — you can type the fields in by hand and save, or re-extract."}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        {/* ---------- document viewer ---------- */}
        <div className="card sticky top-16 flex h-[calc(100vh-8rem)] flex-col overflow-hidden">
          <div className="flex items-center gap-2 border-b border-gray-200 px-3 py-2 text-xs text-gray-600">
            <span className="truncate">{inv.file_name}</span>
            {isImage && (
              <div className="ml-auto flex gap-1">
                <button className="btn-ghost px-2 py-0.5" onClick={() => setZoom(Math.max(0.5, zoom - 0.25))}>−</button>
                <button className="btn-ghost px-2 py-0.5" onClick={() => setZoom(Math.min(4, zoom + 0.25))}>+</button>
                <button className="btn-ghost px-2 py-0.5" onClick={() => setRotate((rotate + 90) % 360)}>⟳</button>
              </div>
            )}
            {fileUrl && <a className={`${isImage ? "" : "ml-auto"} text-brand-600 underline`} href={fileUrl} target="_blank">Open</a>}
          </div>
          <div className="flex-1 overflow-auto bg-gray-100">
            {!fileUrl ? <div className="p-10 text-center text-sm text-gray-500">Loading document…</div>
              : isImage ? (
                <div className="p-3">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={fileUrl} alt={inv.file_name} style={{ transform: `scale(${zoom}) rotate(${rotate}deg)`, transformOrigin: "top left" }} className="max-w-full shadow" />
                </div>
              ) : <iframe src={fileUrl} className="h-full w-full" title="Invoice PDF" />}
          </div>
        </div>

        {/* ---------- extracted fields ---------- */}
        <div className="space-y-4">
          {["NEW", "PROCESSING"].includes(inv.status) && (
            <div className="card p-6 text-center text-sm text-gray-600">Reading the document… this takes a few seconds.</div>
          )}

          {inv.validation.length > 0 && (
            <div className="card divide-y divide-gray-100">
              {inv.validation.map((i, k) => (
                <div key={k} className="flex items-start gap-2 px-3 py-2 text-sm">
                  <span className={`badge mt-0.5 ${i.severity === "error" ? "bg-red-100 text-red-700" : i.severity === "warning" ? "bg-amber-100 text-amber-800" : "bg-gray-100 text-gray-600"}`}>{i.severity}</span>
                  <span className="flex-1">{i.message}</span>
                  {i.ref && (i.code === "duplicate" || i.code === "possible_duplicate") && <Link className="text-brand-600 underline" href={`/invoices/${i.ref}`}>open</Link>}
                </div>
              ))}
            </div>
          )}

          <div className="card space-y-3 p-4">
            <div className="grid grid-cols-2 gap-3">
              <div className="col-span-2">{field("vendor_name", "Vendor")}</div>
              {field("invoice_number", "Invoice number")}
              <div>
                <label className="label">Document type</label>
                <select className="input" value={form.document_type} disabled={!editable} onChange={(e) => set("document_type", e.target.value)}>
                  {["invoice", "receipt", "credit_note", "statement", "other"].map((t) => <option key={t} value={t}>{t.replace("_", " ")}</option>)}
                </select>
              </div>
              {field("invoice_date", "Invoice date", "date")}
              {field("due_date", "Due date", "date")}
              {field("currency", "Currency")}
              {field("po_number", "PO number")}
              {field("subtotal", "Subtotal")}
              {field("tax", "Tax")}
              <div className="col-span-2">{field("total", "Total")}</div>
            </div>
            <div className={`rounded-md px-3 py-2 text-xs ${sums.missingTotal ? "bg-amber-50 text-amber-800" : sums.linesOk && sums.totalOk ? "bg-emerald-50 text-emerald-800" : "bg-red-50 text-red-700"}`}>
              Lines add up to <b>{money(sums.lineSum, form.currency)}</b>{" · "}
              subtotal + tax = <b>{money(sums.expected, form.currency)}</b>
              {sums.missingTotal ? " · enter the total to check the numbers" : sums.linesOk && sums.totalOk ? " ✓ everything adds up" : " ✗ numbers do not add up"}
            </div>
            <div>
              <label className="label flex justify-between">
                <span>Expense category</span>
                {inv.category_source && <span className="text-gray-400">{inv.category_source === "learned" ? "learned from past bills" : inv.category_source.replace("_", " ")}</span>}
              </label>
              {accounts.length > 0 ? (
                <select className="input" value={form.category} disabled={!editable} onChange={(e) => {
                  const a = accounts.find((x) => x.id === e.target.value);
                  setForm({ ...form, category: e.target.value, category_name: a?.name || "" }); setDirty(true);
                }}>
                  <option value="">— default account —</option>
                  {accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
                </select>
              ) : (
                <div className="grid grid-cols-2 gap-2">
                  <input className="input" placeholder="Account id / code" value={form.category} disabled={!editable} onChange={(e) => set("category", e.target.value)} />
                  <input className="input" placeholder="Account name" value={form.category_name} disabled={!editable} onChange={(e) => set("category_name", e.target.value)} />
                </div>
              )}
            </div>
            <details>
              <summary className="cursor-pointer text-xs text-gray-500">More fields</summary>
              <div className="mt-2 grid grid-cols-2 gap-3">
                <div className="col-span-2">{field("vendor_address", "Vendor address")}</div>
                {field("vendor_tax_id", "Vendor tax ID")}
                {field("payment_terms", "Payment terms")}
                <div className="col-span-2">
                  <label className="label">Notes</label>
                  <textarea className="input" rows={2} value={form.notes} disabled={!editable} onChange={(e) => set("notes", e.target.value)} />
                </div>
              </div>
            </details>
          </div>

          <div className="card">
            <div className="flex items-center justify-between border-b border-gray-200 px-3 py-2">
              <span className={`text-sm font-medium ${low("line_items") ? "text-amber-700" : ""}`}>
                Line items {conf.line_items !== undefined && <span className="text-xs font-normal text-gray-400">({Math.round(conf.line_items * 100)}%)</span>}
              </span>
              {editable && <button className="btn-ghost px-2 py-0.5 text-xs" onClick={() => { setLines([...lines, { description: "", quantity: 1, unit_price: 0, amount: 0 }]); setDirty(true); }}>+ Add line</button>}
            </div>
            <table className="min-w-full">
              <thead className="bg-gray-50"><tr><th className="th">Description</th><th className="th w-20">Qty</th><th className="th w-28">Unit</th><th className="th w-28">Amount</th><th className="w-8" /></tr></thead>
              <tbody className="divide-y divide-gray-100">
                {lines.map((l, i) => (
                  <tr key={i}>
                    <td className="px-2 py-1"><input className="input" value={l.description} disabled={!editable} onChange={(e) => setLine(i, "description", e.target.value)} /></td>
                    <td className="px-2 py-1"><input className="input" type="number" step="any" value={l.quantity ?? ""} disabled={!editable} onChange={(e) => setLine(i, "quantity", e.target.value)} /></td>
                    <td className="px-2 py-1"><input className="input" type="number" step="any" value={l.unit_price ?? ""} disabled={!editable} onChange={(e) => setLine(i, "unit_price", e.target.value)} /></td>
                    <td className="px-2 py-1"><input className="input" type="number" step="any" value={l.amount ?? ""} disabled={!editable} onChange={(e) => setLine(i, "amount", e.target.value)} /></td>
                    <td className="px-1">{editable && <button className="text-gray-400 hover:text-red-600" onClick={() => { setLines(lines.filter((_, k) => k !== i)); setDirty(true); }}>✕</button>}</td>
                  </tr>
                ))}
                {lines.length === 0 && <tr><td colSpan={5} className="p-4 text-center text-sm text-gray-500">No line items</td></tr>}
              </tbody>
            </table>
          </div>

          <div className="card p-4 text-sm">
            <div className="mb-2 font-medium">History</div>
            {inv.external_id && <p className="mb-2 text-gray-700">In {inv.external_provider}: bill <b>{inv.external_id}</b> · synced {day(inv.synced_at)}</p>}
            {inv.approvals.length > 0 && (
              <ul className="mb-2 space-y-1">
                {inv.approvals.map((a, i) => (
                  <li key={i} className={a.action === "rejected" ? "text-red-700" : "text-emerald-700"}>
                    {a.action === "rejected" ? "Rejected" : `Approved (level ${a.level})`} by {a.user_email} · {new Date(a.created_at).toLocaleString()}{a.comment ? ` — ${a.comment}` : ""}
                  </li>
                ))}
              </ul>
            )}
            <ul className="space-y-0.5 text-xs text-gray-500">
              {audit.map((a, i) => <li key={i}>{new Date(a.created_at).toLocaleString()} · {a.actor} · {a.action.replace(/_/g, " ")}</li>)}
            </ul>
          </div>
          <Comments key={inv.id} invoiceId={inv.id} initial={inv.comments ?? []} />
          <p className="text-xs text-gray-400">Shortcuts: Ctrl+S save · Ctrl+Enter approve · Alt+→ next invoice. Yellow fields have low confidence.</p>
        </div>
      </div>
    </Shell>
  );
}
