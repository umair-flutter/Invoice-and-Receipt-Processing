"use client";

import { useState } from "react";
import { api, currentUser, type Comment } from "@/lib/api";

export default function Comments({ invoiceId, initial }: { invoiceId: string; initial: Comment[] }) {
  const [items, setItems] = useState<Comment[]>(initial);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const me = currentUser();

  async function add() {
    if (!text.trim()) return;
    setBusy(true);
    setError("");
    try {
      const c = await api<Comment>(`/invoices/${invoiceId}/comments`, { method: "POST", json: { body: text } });
      setItems((xs) => [...xs, c]);
      setText("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: string) {
    await api(`/invoices/${invoiceId}/comments/${id}`, { method: "DELETE" });
    setItems((xs) => xs.filter((c) => c.id !== id));
  }

  return (
    <div className="card p-4 text-sm">
      <div className="mb-2 font-medium">Comments {items.length > 0 && <span className="text-gray-400">({items.length})</span>}</div>
      {items.length === 0 && <p className="mb-2 text-xs text-gray-500">No comments yet. Ask a colleague about this invoice here.</p>}
      <ul className="mb-3 space-y-2">
        {items.map((c) => (
          <li key={c.id} className="rounded-md bg-gray-50 p-2">
            <div className="flex items-center gap-2 text-xs text-gray-500">
              <b className="text-gray-700">{c.user_email}</b>
              <span>{new Date(c.created_at).toLocaleString()}</span>
              {(me?.email === c.user_email || me?.role === "admin") && (
                <button className="ml-auto text-gray-400 hover:text-red-600" onClick={() => remove(c.id)} aria-label="Delete comment">Delete</button>
              )}
            </div>
            <p className="mt-1 whitespace-pre-wrap text-gray-800">{c.body}</p>
          </li>
        ))}
      </ul>
      <textarea className="input min-h-[60px]" placeholder="Write a comment… mention someone with @@name@company.com"
        value={text} onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); e.stopPropagation(); add(); } }} />
      <div className="mt-2 flex items-center gap-2">
        <button className="btn-primary" disabled={busy || !text.trim()} onClick={add}>Add comment</button>
        {error && <span className="text-xs text-red-700">{error}</span>}
      </div>
    </div>
  );
}
