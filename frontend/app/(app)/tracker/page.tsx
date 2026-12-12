"use client";

import { Download, Search } from "lucide-react";
import Link from "next/link";
import { useDeferredValue, useState } from "react";

import { StateBadge } from "@/components/applications";
import { Funnel, KpiTiles, ReminderItem, WeeklyColumns } from "@/components/tracking";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { type TrackerFilter, useAnalytics, useExportCsv, useReminders, useTracker } from "@/lib/api/hooks";

const FILTERS: { label: string; f: TrackerFilter }[] = [
  { label: "Sent", f: { sent: true } },
  { label: "Waiting to hear", f: { states: ["submitted", "under_review"] } },
  { label: "Interviews", f: { states: ["interview"] } },
  { label: "Offers", f: { states: ["offer"] } },
  { label: "Closed", f: { states: ["rejected", "rejected_by_user"] } },
  { label: "All", f: {} },
];

const day = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "–";

export default function TrackerPage() {
  const [tab, setTab] = useState(0);
  const [q, setQ] = useState("");
  const query = useDeferredValue(q);
  const filter = { ...FILTERS[tab]?.f, q: query };
  const rows = useTracker(filter);
  const stats = useAnalytics();
  const due = useReminders({ withinDays: 7 });
  const csv = useExportCsv();

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold tracking-tight">Application Tracker</h1>
          <p className="text-sm text-slate-500">
            Everything you&apos;ve applied to, through ApplyP or on your own. You record what employers do; ApplyP
            doesn&apos;t read your email. To track a job you applied to yourself, open it in Job Discovery and choose “I
            applied myself”.
          </p>
        </div>
        <Button variant="secondary" disabled={csv.isPending} onClick={() => csv.mutate(filter)}>
          <Download className="h-4 w-4" /> {csv.isPending ? "Exporting…" : "Export CSV"}
        </Button>
      </header>
      {csv.error ? <Alert tone="danger">{csv.error.message}</Alert> : null}

      {stats.data ? <KpiTiles a={stats.data} /> : stats.isPending ? <Spinner /> : null}
      {stats.isError ? <Alert tone="danger">{stats.error.message}</Alert> : null}

      {due.data?.length ? (
        <Card className="border-amber-300">
          <CardHeader title="Reminders" description="Due now or in the next 7 days." />
          <CardBody>
            <ul className="divide-y divide-slate-100">
              {due.data.map((r) => (
                <ReminderItem key={r.id} r={r} appId={null} showJob />
              ))}
            </ul>
          </CardBody>
        </Card>
      ) : null}

      <Card>
        <CardBody className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap gap-1" role="tablist" aria-label="Filter applications">
              {FILTERS.map((f, i) => (
                <Button
                  key={f.label}
                  size="sm"
                  role="tab"
                  aria-selected={i === tab}
                  variant={i === tab ? "primary" : "ghost"}
                  onClick={() => setTab(i)}
                >
                  {f.label}
                </Button>
              ))}
            </div>
            <label className="relative block w-64">
              <span className="sr-only">Search by company or job title</span>
              <Search className="absolute left-3 top-3 h-4 w-4 text-slate-400" aria-hidden />
              <Input
                className="pl-9"
                placeholder="Company or job title"
                value={q}
                onChange={(e) => setQ(e.target.value)}
              />
            </label>
          </div>
          {rows.isError ? <Alert tone="danger">{rows.error.message}</Alert> : null}
          {rows.isPending ? (
            <Spinner />
          ) : rows.data?.length ? (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="py-2 pr-3 font-medium">Job</th>
                    <th className="py-2 pr-3 font-medium">Source</th>
                    <th className="py-2 pr-3 font-medium">Applied</th>
                    <th className="py-2 pr-3 font-medium">Status</th>
                    <th className="py-2 pr-3 font-medium">Next reminder</th>
                    <th className="py-2 font-medium">Updated</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {rows.data.map((r) => (
                    <tr key={r.id} className="align-top hover:bg-slate-50">
                      <td className="py-2 pr-3">
                        <Link
                          href={`/applications/${r.id}`}
                          className="font-medium text-slate-900 hover:text-brand-700"
                        >
                          {r.job_title}
                        </Link>
                        <p className="text-xs text-slate-500">
                          {r.company}
                          {r.location ? ` · ${r.location}` : ""}
                          {r.notes ? ` · ${r.notes} note${r.notes === 1 ? "" : "s"}` : ""}
                        </p>
                      </td>
                      <td className="py-2 pr-3 text-slate-600">{r.source}</td>
                      <td className="py-2 pr-3 text-slate-600">
                        {day(r.submitted_at)}
                        {r.submitted_via ? (
                          <p className="text-xs text-slate-400">
                            {r.submitted_via === "agent" ? "by ApplyP" : "by you"}
                          </p>
                        ) : null}
                      </td>
                      <td className="py-2 pr-3">
                        <StateBadge state={r.state} />
                      </td>
                      <td className="py-2 pr-3 text-slate-600">{day(r.next_reminder)}</td>
                      <td className="py-2 text-slate-600">{day(r.updated_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="text-sm text-slate-500">No applications here yet.</p>
          )}
        </CardBody>
      </Card>

      {stats.data && stats.data.total ? (
        <div className="grid gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader title="From started to offer" description="How many applications reached each step." />
            <CardBody>
              <Funnel steps={stats.data.funnel} />
            </CardBody>
          </Card>
          <Card>
            <CardHeader title="Applications sent per week" description="The last 8 weeks." />
            <CardBody>
              <WeeklyColumns weeks={stats.data.weekly} />
            </CardBody>
          </Card>
          {stats.data.by_source.length ? (
            <Card className="lg:col-span-2">
              <CardHeader title="By source" description="Where the jobs you applied to came from." />
              <CardBody>
                <table className="w-full text-left text-sm">
                  <thead className="text-xs uppercase tracking-wide text-slate-500">
                    <tr>
                      <th className="py-1 font-medium">Source</th>
                      <th className="py-1 text-right font-medium">Sent</th>
                      <th className="py-1 text-right font-medium">Heard back</th>
                      <th className="py-1 text-right font-medium">Interviews</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 tabular-nums">
                    {stats.data.by_source.map((s) => (
                      <tr key={s.source}>
                        <td className="py-1.5">{s.source}</td>
                        <td className="py-1.5 text-right">{s.submitted}</td>
                        <td className="py-1.5 text-right">{s.responded}</td>
                        <td className="py-1.5 text-right">{s.interviews}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </CardBody>
            </Card>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
