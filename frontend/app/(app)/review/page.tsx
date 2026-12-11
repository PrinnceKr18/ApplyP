"use client";

import Link from "next/link";

import { StateBadge } from "@/components/applications";
import { Alert } from "@/components/ui/alert";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { useApplications } from "@/lib/api/hooks";
import type { ApplicationSummary } from "@/lib/api/types";
import { timeAgo } from "@/lib/format";

function List({ items, empty }: { items: ApplicationSummary[]; empty: string }) {
  if (!items.length) return <p className="px-5 py-4 text-sm text-slate-500">{empty}</p>;
  return (
    <ul className="divide-y divide-slate-100">
      {items.map((a) => (
        <li key={a.id}>
          <Link
            href={`/applications/${a.id}`}
            className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 hover:bg-slate-50"
          >
            <span className="min-w-0 flex-1 space-y-1">
              <span className="block truncate font-medium text-slate-900">{a.job_title}</span>
              <span className="block text-xs text-slate-500">
                {a.company} · updated {timeAgo(a.updated_at)}
              </span>
            </span>
            <StateBadge state={a.state} />
          </Link>
        </li>
      ))}
    </ul>
  );
}

export default function ReviewPage() {
  const apps = useApplications();
  const all = apps.data ?? [];
  const waiting = all.filter((a) => ["ready_for_review", "approved", "submitting"].includes(a.state));
  const done = all.filter((a) => a.state === "submitted");

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <header className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">Review &amp; Submit</h1>
        <p className="text-sm text-slate-500">
          Nothing is sent without your approval. Open a filled form, check every field, then approve it for one
          submission or decide not to submit. In this version submitting works only on the mock practice sites.
        </p>
      </header>
      {apps.isPending ? <Spinner /> : null}
      {apps.isError ? <Alert tone="danger">{apps.error.message}</Alert> : null}
      <Card>
        <CardHeader title="Waiting for your review" />
        <CardBody className="p-0">
          <List
            items={waiting}
            empty="Nothing to review. Filled forms appear here when the agent stops before submit."
          />
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Submitted" />
        <CardBody className="p-0">
          <List items={done} empty="Nothing submitted yet." />
        </CardBody>
      </Card>
    </div>
  );
}
