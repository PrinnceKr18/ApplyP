"use client";

import { ChevronLeft, ChevronRight, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { MatchBadge } from "@/components/match";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { useProfile, useRecommendations, useRefreshRecommendations } from "@/lib/api/hooks";
import type { RefreshStatus } from "@/lib/api/types";
import { timeAgo } from "@/lib/format";

const PAGE_SIZE = 20;

function RefreshLine({ status }: { status: RefreshStatus }) {
  if (status.status === "queued") return <span>Waiting for the worker…</span>;
  if (status.status === "running")
    return <span>{status.total ? `Scoring jobs: ${status.done} of ${status.total}` : "Preparing your profile and jobs…"}</span>;
  if (status.status === "failed") return <span className="text-red-700">Refresh failed. {status.message}</span>;
  if (status.status === "done" && status.finished_at) return <span>Last refreshed {timeAgo(status.finished_at)}</span>;
  return null;
}

export default function MatchesPage() {
  const [page, setPage] = useState(1);
  const [includePoor, setIncludePoor] = useState(false);
  const profile = useProfile();
  const recos = useRecommendations({ page, include_poor: includePoor });
  const refresh = useRefreshRecommendations();

  const running = recos.data ? ["queued", "running"].includes(recos.data.refresh.status) : false;
  const pages = recos.data ? Math.max(1, Math.ceil(recos.data.total / PAGE_SIZE)) : 1;

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Matches</h1>
          <p className="text-sm text-slate-500">
            Open jobs nearest to your profile, scored with fixed rules: skills, experience, education, location and
            how closely your projects resemble the work.
          </p>
        </div>
        <Button onClick={() => refresh.mutate()} disabled={running || refresh.isPending || profile.data === null}>
          <RefreshCw className={`h-4 w-4 ${running ? "animate-spin" : ""}`} /> {running ? "Refreshing…" : "Refresh matches"}
        </Button>
      </header>

      {refresh.isError ? <Alert tone="danger">{refresh.error.message}</Alert> : null}

      {profile.data === null ? (
        <Alert tone="info" title="Create your profile first">
          Matching compares jobs with your profile. <Link href="/profile" className="font-medium underline">Set it up</Link>.
        </Alert>
      ) : recos.isPending ? (
        <Spinner />
      ) : recos.isError ? (
        <Alert tone="danger" title="Could not load your matches">{recos.error.message}</Alert>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-slate-500">
            <RefreshLine status={recos.data.refresh} />
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={includePoor}
                onChange={(e) => {
                  setIncludePoor(e.target.checked);
                  setPage(1);
                }}
              />
              Show unlikely matches too
            </label>
          </div>

          {recos.data.refresh.status === "done" && recos.data.refresh.message ? (
            <Alert tone="info">{recos.data.refresh.message}</Alert>
          ) : null}
          {recos.data.needs_refresh && !running ? (
            <Alert tone="warning">Your profile changed since these were scored. Refresh to update them.</Alert>
          ) : null}

          {recos.data.items.length === 0 ? (
            <Card>
              <CardBody className="space-y-2 py-8 text-center text-sm text-slate-600">
                {running ? (
                  <p>Scoring jobs against your profile. This page updates by itself.</p>
                ) : (
                  <p>
                    No matches yet. Press <strong>Refresh matches</strong> to score the open jobs that fit your
                    location and job-type preferences.
                  </p>
                )}
              </CardBody>
            </Card>
          ) : (
            <>
              <p className="text-sm text-slate-500">
                {recos.data.total} match{recos.data.total === 1 ? "" : "es"}
                {recos.isFetching && !running ? " · updating…" : ""}
              </p>
              <ul className="space-y-3">
                {recos.data.items.map((r) => (
                  <li key={r.job.id}>
                    <Link
                      href={`/jobs/${r.job.id}`}
                      className="block rounded-lg border border-slate-200 bg-white p-4 shadow-sm transition-colors hover:border-brand-600"
                    >
                      <div className="flex items-start justify-between gap-4">
                        <div className="min-w-0">
                          <p className="font-medium text-slate-900">{r.job.title}</p>
                          <p className="text-sm text-slate-600">
                            {r.job.company}
                            {r.job.location_raw ? ` · ${r.job.location_raw}` : ""}
                          </p>
                        </div>
                        <MatchBadge overall={r.overall} recommendation={r.recommendation} />
                      </div>
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {r.matched_skills.map((s) => <Badge key={s} tone="success">{s}</Badge>)}
                        {r.missing_required.map((s) => <Badge key={s} tone="danger">needs {s}</Badge>)}
                      </div>
                      {r.eligibility_issues.length ? (
                        <p className="mt-2 text-xs text-amber-800">{r.eligibility_issues.join(" ")}</p>
                      ) : null}
                    </Link>
                  </li>
                ))}
              </ul>
              {pages > 1 ? (
                <div className="flex items-center justify-between">
                  <Button variant="secondary" size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                    <ChevronLeft className="h-4 w-4" /> Previous
                  </Button>
                  <span className="text-sm text-slate-500">Page {page} of {pages}</span>
                  <Button variant="secondary" size="sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>
                    Next <ChevronRight className="h-4 w-4" />
                  </Button>
                </div>
              ) : null}
              <p className="text-xs text-slate-500">
                Scores are a guide computed from your profile and each job description. They don&apos;t guarantee you
                meet an employer&apos;s criteria. Open a job to see the full breakdown.
              </p>
            </>
          )}
        </>
      )}
    </div>
  );
}
