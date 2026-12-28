"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { clearSession, currentUser, getToken, type User } from "@/lib/api";

const NAV = [
  { href: "/", label: "Invoices" },
  { href: "/upload", label: "Upload" },
  { href: "/vendors", label: "Vendors" },
  { href: "/purchase-orders", label: "Purchase orders" },
  { href: "/reports", label: "Reports" },
  { href: "/activity", label: "Activity" },
  { href: "/settings", label: "Settings" },
];

export default function Shell({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const path = usePathname();
  const [user, setUser] = useState<User | null>(null);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    setUser(currentUser());
  }, [router]);

  if (!user) return null;

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-20 border-b border-gray-200 bg-white">
        <div className="mx-auto flex h-14 max-w-[1600px] items-center gap-6 px-4">
          <Link href="/" className="flex items-center gap-2 font-semibold">
            <span className="grid h-7 w-7 place-items-center rounded-md bg-brand-600 text-sm text-white">IF</span>
            InvoiceFlow
          </Link>
          <nav className="flex gap-1">
            {NAV.map((n) => {
              const active = n.href === "/" ? path === "/" || path.startsWith("/invoices") : path.startsWith(n.href);
              return (
                <Link key={n.href} href={n.href}
                  className={`rounded-md px-3 py-1.5 text-sm ${active ? "bg-brand-50 font-medium text-brand-700" : "text-gray-600 hover:bg-gray-100"}`}>
                  {n.label}
                </Link>
              );
            })}
          </nav>
          <div className="ml-auto flex items-center gap-3 text-sm text-gray-600">
            <span>{user.email} <span className="badge bg-gray-100 text-gray-600">{user.role}</span></span>
            <button className="btn-ghost" onClick={() => { clearSession(); router.replace("/login"); }}>Sign out</button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-[1600px] p-4">{children}</main>
    </div>
  );
}
