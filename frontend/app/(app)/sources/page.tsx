"use client";

import { Play } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { useConnectors, useCreateSource, useMe, useRunSource, useRuns, useSources, useUpdateSource } from "@/lib/api/hooks";
import type { RunOut, SourceCreate, SourceOut } from "@/lib/api/types";
import { timeAgo } from "@/lib/format";

const STATUS_TONE = { succeeded: "success", failed: "danger", running: "info", queued: "neutral" } as const;

function describe(s: SourceOut): string {
  const c = s.config as Record<string, string>;
  return c.board ?? c.site ?? [c.what, c.where].filter(Boolean).join(" in ");
}

function runSummary(r: RunOut): string {
  if (r.status === "queued") return "Waiting for a worker…";
  if (r.status === "running") return "Checking…";
  if (r.status === "failed") return r.error ?? "Failed";
  const parts = [`${r.fetched} listed`, `${r.created} new`];
  if (r.merged) parts.push(`${r.merged} already known`);
  if (r.updated) parts.push(`${r.updated} changed`);
  if (r.closed) parts.push(`${r.closed} closed`);
  return parts.join(" · ") + (r.error ? ` (${r.error})` : "");
}

function AddSource() {
  const connectors = useConnectors();
  const create = useCreateSource();
  const [connector, setConnector] = useState("greenhouse");
  const [name, setName] = useState("");
  const [board, setBoard] = useState("");
  const field = connector === "lever" ? "site" : connector === "adzuna" ? "what" : "board";
  const hint: Record<string, string> = {
    greenhouse: "From boards.greenhouse.io/<board>",
    lever: "From jobs.lever.co/<site>",
    ashby: "From jobs.ashbyhq.com/<board>",
    adzuna: "Search keywords, e.g. data scientist",
  };

  return (
    <Card>
      <CardHeader title="Add a source" description="Only boards with a public job API can be added." />
      <CardBody>
        <form
          className="grid gap-4 sm:grid-cols-4"
          onSubmit={(e) => {
            e.preventDefault();
            const config: Record<string, string> = { [field]: board.trim() };
            if (connector !== "adzuna") config.company = name.trim();
            create.mutate(
              { connector: connector as SourceCreate["connector"], name: name.trim(), config, enabled: true, rate_limit_per_min: 30 },
              { onSuccess: () => { setName(""); setBoard(""); } },
            );
          }}
        >
          <Field label="Type">
            <select className="h-10 w-full rounded-md border border-slate-300 bg-white px-3 text-sm" value={connector} onChange={(e) => setConnector(e.target.value)}>
              {(connectors.data ?? []).map((c) => (
                <option key={c.name} value={c.name} disabled={!c.available}>
                  {c.label}{c.available ? "" : " (not configured)"}
                </option>
              ))}
            </select>
          </Field>
          <Field label={connector === "adzuna" ? "Name" : "Company name"}>
            <Input required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label={field === "what" ? "Keywords" : field === "site" ? "Site" : "Board"} hint={hint[connector]}>
            <Input required value={board} onChange={(e) => setBoard(e.target.value)} />
          </Field>
          <div className="flex items-start pt-6">
            <Button type="submit" disabled={create.isPending}>{create.isPending ? "Adding…" : "Add source"}</Button>
          </div>
          {create.error ? <Alert tone="danger" className="sm:col-span-4">{create.error.message}</Alert> : null}
        </form>
      </CardBody>
    </Card>
  );
}

export default function SourcesPage() {
  const me = useMe();
  const sources = useSources();
  const runs = useRuns();
  const run = useRunSource();
  const update = useUpdateSource();
  const isAdmin = me.data?.role === "admin";

  if (sources.isPending) return <Spinner />;
  if (sources.isError) return <Alert tone="danger" title="Could not load sources">{sources.error.message}</Alert>;

  const latest = new Map<string, RunOut>();
  for (const r of runs.data ?? []) if (!latest.has(r.source_id)) latest.set(r.source_id, r);

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <Link href="/jobs" className="text-sm text-brand-700 hover:underline">← Job Discovery</Link>
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Job sources</h1>
        <p className="text-sm text-slate-500">
          ApplyP checks each enabled source on a schedule using the board&apos;s public API, respecting robots.txt and
          rate limits. It never logs in to job sites or scrapes sites that forbid it.
        </p>
      </header>

      {!isAdmin ? (
        <Alert tone="info">Only an admin can add, switch off or re-check sources.</Alert>
      ) : null}

      {run.error ? <Alert tone="danger">{run.error.message}</Alert> : null}
      {update.error ? <Alert tone="danger">{update.error.message}</Alert> : null}

      <Card>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-3">Source</th>
                <th className="px-4 py-3">Open jobs</th>
                <th className="px-4 py-3">Last check</th>
                <th className="px-4 py-3">Result</th>
                {isAdmin ? <th className="px-4 py-3 text-right">Actions</th> : null}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {sources.data.map((s) => {
                const r = latest.get(s.id);
                const busy = r?.status === "queued" || r?.status === "running";
                return (
                  <tr key={s.id} className={s.enabled ? "" : "text-slate-400"}>
                    <td className="px-4 py-3">
                      <p className="font-medium">{s.name}</p>
                      <p className="text-xs text-slate-500">{s.connector} · {describe(s)}</p>
                    </td>
                    <td className="px-4 py-3">{s.open_jobs}</td>
                    <td className="px-4 py-3 text-slate-600">
                      {s.enabled ? (s.last_run_at ? timeAgo(s.last_run_at) : "Not yet") : <Badge>Off</Badge>}
                    </td>
                    <td className="max-w-md px-4 py-3">
                      {r ? (
                        <span className="flex items-start gap-2">
                          <Badge tone={STATUS_TONE[r.status]}>{r.status}</Badge>
                          <span className="text-xs text-slate-600">{runSummary(r)}</span>
                        </span>
                      ) : s.last_error ? (
                        <span className="text-xs text-red-700">{s.last_error}</span>
                      ) : null}
                    </td>
                    {isAdmin ? (
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-2">
                          <Button size="sm" variant="secondary" disabled={!s.enabled || busy || run.isPending} onClick={() => run.mutate(s.id)}>
                            <Play className="h-3.5 w-3.5" /> Check now
                          </Button>
                          <Button size="sm" variant="ghost" disabled={update.isPending} onClick={() => update.mutate({ id: s.id, enabled: !s.enabled })}>
                            {s.enabled ? "Switch off" : "Switch on"}
                          </Button>
                        </div>
                      </td>
                    ) : null}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      {isAdmin ? <AddSource /> : null}
    </div>
  );
}
