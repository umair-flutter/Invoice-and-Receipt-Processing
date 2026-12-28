"use client";

import Link from "next/link";
import { useState } from "react";
import Shell from "@/components/Shell";
import { API_URL, getToken } from "@/lib/api";

type Result = { file: string; id?: string; status?: string; duplicate?: boolean; invoice_id?: string; error?: unknown; message?: string };

export default function UploadPage() {
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<Result[]>([]);

  async function send(files: FileList | File[]) {
    const list = Array.from(files);
    if (!list.length) return;
    setBusy(true);
    const form = new FormData();
    list.forEach((f) => form.append("files", f));
    try {
      const res = await fetch(`${API_URL}/invoices/upload`, {
        method: "POST", body: form, headers: { Authorization: `Bearer ${getToken()}` },
      });
      const data = await res.json();
      if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Upload failed");
      setResults((r) => [...data.results, ...r]);
    } catch (e) {
      setResults((r) => [...list.map((f) => ({ file: f.name, error: (e as Error).message })), ...r]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Shell>
      <div className="mx-auto max-w-3xl space-y-4">
        <h1 className="text-xl font-semibold">Upload invoices and receipts</h1>
        <label
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); send(e.dataTransfer.files); }}
          className={`flex h-56 cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed text-center transition ${drag ? "border-brand-500 bg-brand-50" : "border-gray-300 bg-white hover:bg-gray-50"}`}>
          <input type="file" multiple accept="application/pdf,image/*" className="hidden"
            onChange={(e) => e.target.files && send(e.target.files)} />
          <div className="text-base font-medium">{busy ? "Uploading…" : "Drop PDFs or photos here, or click to choose"}</div>
          <div className="mt-1 text-sm text-gray-500">PDF, JPG, PNG, WEBP, HEIC, TIFF · up to 20 MB each · many files at once</div>
          <div className="mt-3 text-xs text-gray-400">Tip: phone photos work. Keep the whole page in the frame and avoid glare.</div>
        </label>

        {results.length > 0 && (
          <div className="card divide-y divide-gray-100">
            {results.map((r, i) => (
              <div key={i} className="flex items-center justify-between px-4 py-2 text-sm">
                <span className="truncate">{r.file}</span>
                {r.id ? <Link className="text-brand-600 underline" href={`/invoices/${r.id}`}>Processing… open</Link>
                  : r.duplicate ? <span className="text-amber-700">Already uploaded · <Link className="underline" href={`/invoices/${r.invoice_id}`}>open existing</Link></span>
                  : <span className="text-red-600">{typeof r.error === "string" ? r.error : JSON.stringify(r.error)}</span>}
              </div>
            ))}
          </div>
        )}
        <p className="text-sm text-gray-500">
          Invoices also arrive automatically from your invoices inbox (n8n Gmail trigger or the built-in IMAP watcher).
        </p>
      </div>
    </Shell>
  );
}
