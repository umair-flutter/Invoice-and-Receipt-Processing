"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import Shell from "@/components/Shell";
import { api, currentUser, type User } from "@/lib/api";

type Integrations = { active_provider: string; providers: Record<string, { configured: boolean; connected: boolean; tenant_name: string | null }> };
type Rule = { id?: string; name: string; level: number; min_amount: number; approver_role: string; is_active: boolean };
type Settings = Record<string, number | boolean | string>;

const LABELS: Record<string, [string, string]> = {
  auto_approve_enabled: ["Auto-approve clean invoices", "All checks pass and confidence is high"],
  auto_approve_min_confidence: ["Auto-approve: minimum confidence", "0-1, every field must reach this"],
  auto_approve_max_total: ["Auto-approve: maximum total", "Larger bills always need a person"],
  auto_sync_on_approve: ["Send to accounting on approval", "Otherwise use the Sync button"],
  low_confidence_threshold: ["Highlight fields below confidence", "0-1"],
  amount_tolerance: ["Rounding tolerance", "Allowed difference when checking totals"],
  po_match_tolerance_pct: ["PO match tolerance (%)", "How far an invoice may differ from its PO"],
  reminder_days_before_due: ["Payment reminder (days before due)", ""],
  anomaly_factor: ["Unusual amount warning (x vendor median)", "Warn when a bill is this many times the vendor's usual amount"],
};

function PasswordCard() {
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [msg, setMsg] = useState("");
  async function change() {
    if (next !== again) { setMsg("The new passwords do not match."); return; }
    if (next.length < 8) { setMsg("Use at least 8 characters."); return; }
    try {
      await api("/auth/change-password", { method: "POST", json: { current_password: cur, new_password: next } });
      setMsg("Password changed.");
      setCur(""); setNext(""); setAgain("");
    } catch (e) {
      setMsg((e as Error).message);
    }
  }
  return (
    <section className="card p-4">
      <h2 className="mb-3 font-semibold">Your password</h2>
      <div className="grid gap-3 md:grid-cols-3">
        <div><label className="label" htmlFor="pw-cur">Current password</label><input id="pw-cur" type="password" className="input" value={cur} onChange={(e) => setCur(e.target.value)} autoComplete="current-password" /></div>
        <div><label className="label" htmlFor="pw-new">New password</label><input id="pw-new" type="password" className="input" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" /></div>
        <div><label className="label" htmlFor="pw-again">Repeat new password</label><input id="pw-again" type="password" className="input" value={again} onChange={(e) => setAgain(e.target.value)} autoComplete="new-password" /></div>
      </div>
      <div className="mt-3 flex items-center gap-3">
        <button className="btn-primary" disabled={!cur || !next} onClick={change}>Change password</button>
        {msg && <span className="text-sm text-gray-600">{msg}</span>}
      </div>
    </section>
  );
}

function SettingsInner() {
  const params = useSearchParams();
  const me = currentUser();
  const isAdmin = me?.role === "admin";
  const [integ, setInteg] = useState<Integrations | null>(null);
  const [settings, setSettings] = useState<Settings>({});
  const [rules, setRules] = useState<Rule[]>([]);
  const [users, setUsers] = useState<User[]>([]);
  const [newUser, setNewUser] = useState({ email: "", name: "", password: "", role: "reviewer", approval_limit: "" });
  const [msg, setMsg] = useState(params.get("connected") ? `Connected to ${params.get("connected")}.` : params.get("error") || "");

  const load = () => {
    api<Integrations>("/integrations").then(setInteg);
    api<Settings>("/settings").then(setSettings);
    api<Rule[]>("/approval-rules").then(setRules);
    if (isAdmin) api<User[]>("/users").then(setUsers);
  };
  useEffect(load, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function connect(p: string) {
    const r = await api<{ url: string }>(`/integrations/${p}/connect`).catch((e) => { setMsg(e.message); return null; });
    if (r) window.location.href = r.url;
  }

  async function saveSettings() {
    const body: Settings = {};
    for (const [k, v] of Object.entries(settings)) body[k] = typeof v === "string" && k !== "accounting_provider" && v !== "" && !isNaN(Number(v)) ? Number(v) : v;
    setSettings(await api<Settings>("/settings", { method: "PUT", json: body }));
    setMsg("Settings saved.");
  }

  async function saveRule(r: Rule) {
    if (r.id) await api(`/approval-rules/${r.id}`, { method: "PUT", json: r });
    else await api("/approval-rules", { method: "POST", json: r });
    load();
  }

  async function addUser(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api("/users", { method: "POST", json: { ...newUser, approval_limit: newUser.approval_limit ? Number(newUser.approval_limit) : null } });
      setNewUser({ email: "", name: "", password: "", role: "reviewer", approval_limit: "" });
      load();
    } catch (err) { setMsg((err as Error).message); }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      {msg && <div className="rounded-md border border-brand-100 bg-brand-50 p-3 text-sm text-brand-700">{msg}</div>}

      <section className="card p-4">
        <h2 className="mb-3 font-semibold">Accounting software</h2>
        <div className="grid gap-3 md:grid-cols-2">
          {integ && Object.entries(integ.providers).map(([name, p]) => (
            <div key={name} className="rounded-md border border-gray-200 p-3">
              <div className="flex items-center justify-between">
                <span className="font-medium capitalize">{name === "quickbooks" ? "QuickBooks Online" : "Xero"}</span>
                <span className={`badge ${p.connected ? "bg-emerald-100 text-emerald-800" : "bg-gray-100 text-gray-600"}`}>{p.connected ? "Connected" : "Not connected"}</span>
              </div>
              {p.tenant_name && <p className="mt-1 text-xs text-gray-500">{p.tenant_name}</p>}
              {!p.configured && <p className="mt-1 text-xs text-amber-700">Add the client id/secret to backend/.env first.</p>}
              {isAdmin && (
                <div className="mt-2 flex gap-2">
                  <button className="btn-primary" disabled={!p.configured} onClick={() => connect(name)}>{p.connected ? "Reconnect" : "Connect"}</button>
                  {p.connected && <button className="btn-ghost" onClick={async () => { await api(`/integrations/${name}`, { method: "DELETE" }); load(); }}>Disconnect</button>}
                </div>
              )}
            </div>
          ))}
        </div>
        <div className="mt-3 flex items-center gap-2 text-sm">
          <span>Send approved bills to:</span>
          <select className="input max-w-xs" disabled={!isAdmin} value={String(settings.accounting_provider || "none")}
            onChange={(e) => setSettings({ ...settings, accounting_provider: e.target.value })}>
            <option value="quickbooks">QuickBooks Online</option><option value="xero">Xero</option><option value="none">Nothing (export only)</option>
          </select>
        </div>
      </section>

      <section className="card p-4">
        <h2 className="mb-3 font-semibold">Automation rules</h2>
        <div className="grid gap-3 md:grid-cols-2">
          {Object.entries(LABELS).map(([k, [label, hint]]) => (
            <div key={k}>
              <label className="label">{label}</label>
              {typeof settings[k] === "boolean" ? (
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" disabled={!isAdmin} checked={Boolean(settings[k])} onChange={(e) => setSettings({ ...settings, [k]: e.target.checked })} /> {hint}</label>
              ) : (
                <><input className="input" disabled={!isAdmin} value={String(settings[k] ?? "")} onChange={(e) => setSettings({ ...settings, [k]: e.target.value })} />
                  {hint && <p className="mt-0.5 text-xs text-gray-400">{hint}</p>}</>
              )}
            </div>
          ))}
        </div>
        {isAdmin && <button className="btn-primary mt-3" onClick={saveSettings}>Save settings</button>}
      </section>

      <section className="card p-4">
        <h2 className="mb-1 font-semibold">Approval chain by amount</h2>
        <p className="mb-3 text-xs text-gray-500">Bills at or above the amount need a sign-off at each level, in order, by a different person. With no rules, one reviewer can approve.</p>
        <table className="min-w-full">
          <thead><tr><th className="th">Level</th><th className="th">Name</th><th className="th">From amount</th><th className="th">Who can sign</th><th className="th">Active</th><th /></tr></thead>
          <tbody>
            {rules.map((r, i) => (
              <tr key={r.id || i}>
                <td className="px-2 py-1"><input className="input w-16" type="number" value={r.level} disabled={!isAdmin} onChange={(e) => setRules(rules.map((x, k) => k === i ? { ...x, level: Number(e.target.value) } : x))} /></td>
                <td className="px-2 py-1"><input className="input" value={r.name} disabled={!isAdmin} onChange={(e) => setRules(rules.map((x, k) => k === i ? { ...x, name: e.target.value } : x))} /></td>
                <td className="px-2 py-1"><input className="input" type="number" value={r.min_amount} disabled={!isAdmin} onChange={(e) => setRules(rules.map((x, k) => k === i ? { ...x, min_amount: Number(e.target.value) } : x))} /></td>
                <td className="px-2 py-1">
                  <select className="input" value={r.approver_role} disabled={!isAdmin} onChange={(e) => setRules(rules.map((x, k) => k === i ? { ...x, approver_role: e.target.value } : x))}>
                    <option value="reviewer">Reviewer+</option><option value="approver">Approver+</option><option value="admin">Admin</option>
                  </select>
                </td>
                <td className="px-2 py-1"><input type="checkbox" checked={r.is_active} disabled={!isAdmin} onChange={(e) => setRules(rules.map((x, k) => k === i ? { ...x, is_active: e.target.checked } : x))} /></td>
                <td className="px-2 py-1 text-right">
                  {isAdmin && <><button className="btn-ghost px-2 py-0.5 text-xs" onClick={() => saveRule(r)}>Save</button>
                    {r.id && <button className="ml-1 text-xs text-gray-400 hover:text-red-600" onClick={async () => { await api(`/approval-rules/${r.id}`, { method: "DELETE" }); load(); }}>Delete</button>}</>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {isAdmin && <button className="btn-ghost mt-2" onClick={() => setRules([...rules, { name: "Manager", level: rules.length + 1, min_amount: 1000, approver_role: "approver", is_active: true }])}>+ Add level</button>}
      </section>

      {isAdmin && (
        <section className="card p-4">
          <h2 className="mb-3 font-semibold">Team</h2>
          <table className="mb-3 min-w-full">
            <thead><tr><th className="th">Email</th><th className="th">Role</th><th className="th">Approval limit</th><th className="th">Active</th></tr></thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id}>
                  <td className="td">{u.email}{u.name && <span className="text-gray-400"> · {u.name}</span>}</td>
                  <td className="td">
                    <select className="input" value={u.role} onChange={async (e) => { await api(`/users/${u.id}`, { method: "PATCH", json: { role: e.target.value } }); load(); }}>
                      {["viewer", "reviewer", "approver", "admin"].map((r) => <option key={r}>{r}</option>)}
                    </select>
                  </td>
                  <td className="td">
                    <input className="input w-32" defaultValue={u.approval_limit ?? ""} placeholder="no limit" onBlur={async (e) => {
                      await api(`/users/${u.id}`, { method: "PATCH", json: { approval_limit: e.target.value ? Number(e.target.value) : null } });
                    }} />
                  </td>
                  <td className="td"><input type="checkbox" checked={u.is_active} disabled={u.id === me?.id} onChange={async (e) => { await api(`/users/${u.id}`, { method: "PATCH", json: { is_active: e.target.checked } }); load(); }} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          <form onSubmit={addUser} className="grid grid-cols-2 items-end gap-2 md:grid-cols-6">
            <input className="input md:col-span-2" placeholder="email" type="email" required value={newUser.email} onChange={(e) => setNewUser({ ...newUser, email: e.target.value })} />
            <input className="input" placeholder="name" value={newUser.name} onChange={(e) => setNewUser({ ...newUser, name: e.target.value })} />
            <input className="input" placeholder="password (8+)" type="password" required value={newUser.password} onChange={(e) => setNewUser({ ...newUser, password: e.target.value })} />
            <select className="input" value={newUser.role} onChange={(e) => setNewUser({ ...newUser, role: e.target.value })}>
              {["viewer", "reviewer", "approver", "admin"].map((r) => <option key={r}>{r}</option>)}
            </select>
            <button className="btn-primary">Add user</button>
          </form>
        </section>
      )}

      <section className="card p-4 text-sm text-gray-600">
        <h2 className="mb-2 font-semibold text-gray-900">Payment reminders &amp; sync</h2>
        <p>A digest of approved, unpaid bills due soon is emailed to REMINDER_RECIPIENTS (and Slack, if set) twice a day.</p>
        <button className="btn-ghost mt-2 mr-2" onClick={async () => { const r = await api<{ synced: number }>("/sync/retry", { method: "POST" }).catch((e) => { setMsg(e.message); return null; }); if (r) setMsg(`Retried failed syncs: ${r.synced} now in accounting.`); }}>Retry failed syncs</button>
        <button className="btn-ghost mt-2" onClick={async () => { const r = await api<{ sent: number }>("/reminders/run", { method: "POST" }).catch((e) => { setMsg(e.message); return null; }); if (r) setMsg(`Reminder sent for ${r.sent} bill(s).`); }}>Send reminders now</button>
      </section>

      <PasswordCard />
    </div>
  );
}

export default function SettingsPage() {
  return <Shell><Suspense><SettingsInner /></Suspense></Shell>;
}
