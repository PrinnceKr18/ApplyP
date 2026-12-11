"use client";

import {
  BarChart3,
  Briefcase,
  ClipboardCheck,
  FileText,
  LayoutDashboard,
  LogOut,
  MessagesSquare,
  Search,
  Settings,
  ShieldCheck,
  User,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";

import { useLogout } from "@/lib/api/hooks";
import { cn } from "@/lib/utils";

// Sections not built yet are shown disabled with the milestone that delivers them,
// so nothing in the UI pretends to work before it does.
const NAV = [
  { href: "/dashboard", label: "Dashboard", Icon: LayoutDashboard, also: [] },
  { href: "/profile", label: "My Profile", Icon: User, also: [] },
  { href: "/jobs", label: "Job Discovery", Icon: Search, also: ["/sources"] },
  { href: "/matches", label: "Matches", Icon: BarChart3, also: [] },
  { href: "/studio", label: "Resumes & Cover Letters", Icon: FileText, also: [] },
  { href: "/answers", label: "Answer Bank", Icon: MessagesSquare, also: [] },
  { href: "/applications", label: "Applications", Icon: Briefcase, also: [] },
  { href: "/review", label: "Review & Submit", Icon: ClipboardCheck, also: [] },
  { label: "Safety & Audit", Icon: ShieldCheck, planned: "M8" },
  { label: "Settings", Icon: Settings, planned: "M8" },
] as const;

export function Sidebar({ email }: { email: string }) {
  const pathname = usePathname();
  const router = useRouter();
  const logout = useLogout();

  return (
    <aside className="flex w-60 shrink-0 flex-col border-r border-slate-200 bg-white">
      <div className="px-5 py-5 text-xl font-semibold tracking-tight text-brand-700">ApplyP</div>
      <nav className="flex-1 space-y-0.5 px-3" aria-label="Main">
        {NAV.map((item) =>
          "href" in item ? (
            <Link
              key={item.label}
              href={item.href}
              aria-current={[item.href, ...item.also].some((h) => pathname.startsWith(h)) ? "page" : undefined}
              className={cn(
                "flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium",
                [item.href, ...item.also].some((h) => pathname.startsWith(h))
                  ? "bg-brand-50 text-brand-700"
                  : "text-slate-700 hover:bg-slate-100",
              )}
            >
              <item.Icon className="h-4 w-4" aria-hidden />
              {item.label}
            </Link>
          ) : (
            <span
              key={item.label}
              aria-disabled
              title={`Planned for milestone ${item.planned}`}
              className="flex cursor-not-allowed items-center gap-3 rounded-md px-3 py-2 text-sm text-slate-400"
            >
              <item.Icon className="h-4 w-4" aria-hidden />
              <span className="flex-1">{item.label}</span>
              <span className="rounded bg-slate-100 px-1.5 text-[10px] font-medium text-slate-500">
                {item.planned}
              </span>
            </span>
          ),
        )}
      </nav>
      <div className="border-t border-slate-200 p-3">
        <p className="truncate px-3 pb-2 text-xs text-slate-500" title={email}>
          {email}
        </p>
        <button
          type="button"
          onClick={() => logout.mutate(undefined, { onSettled: () => router.replace("/login") })}
          className="flex w-full items-center gap-3 rounded-md px-3 py-2 text-sm text-slate-700 hover:bg-slate-100"
        >
          <LogOut className="h-4 w-4" aria-hidden />
          Sign out
        </button>
      </div>
    </aside>
  );
}
