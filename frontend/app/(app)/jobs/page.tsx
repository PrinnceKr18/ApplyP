"use client";

import { ChevronLeft, ChevronRight, Plus, Search, Settings2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { JobBadges } from "@/components/job-badges";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardBody } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { type JobFilters, useJobs } from "@/lib/api/hooks";
import { timeAgo } from "@/lib/format";

const PAGE_SIZE = 20;
const selectCls = "h-10 w-full rounded-md border border-slate-300 bg-white px-3 text-sm";

function useDebounced<T>(value: T, ms = 350): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex items-center gap-2 text-sm text-slate-700">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}

export default function JobsPage() {
  const [q, setQ] = useState("");
  const [location, setLocation] = useState("");
  const [remote, setRemote] = useState<string[]>([]);
  const [employment, setEmployment] = useState<string[]>([]);
  const [posted, setPosted] = useState("");
  const [maxExp, setMaxExp] = useState("");
  const [includeClosed, setIncludeClosed] = useState(false);
  const [page, setPage] = useState(1);

  const filters: JobFilters = {
    q: useDebounced(q.trim()),
    location: useDebounced(location.trim()),
    remote,
    employment,
    posted_within_days: posted ? Number(posted) : undefined,
    max_experience_years: maxExp ? Number(maxExp) : undefined,
    include_closed: includeClosed,
    page,
    page_size: PAGE_SIZE,
  };
  const key = JSON.stringify({ ...filters, page: 0 });
  useEffect(() => setPage(1), [key]);
  const jobs = useJobs(filters);

  const toggle = (list: string[], set: (v: string[]) => void, v: string) => (on: boolean) =>
    set(on ? [...list, v] : list.filter((x) => x !== v));
  const pages = jobs.data ? Math.max(1, Math.ceil(jobs.data.total / PAGE_SIZE)) : 1;

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Job Discovery</h1>
          <p className="text-sm text-slate-500">
            Jobs from public company job boards, checked on a schedule, plus jobs you import.
          </p>
        </div>
        <div className="flex gap-2">
          <Link href="/sources"><Button variant="secondary"><Settings2 className="h-4 w-4" /> Sources</Button></Link>
          <Link href="/jobs/import"><Button><Plus className="h-4 w-4" /> Import a job</Button></Link>
        </div>
      </header>

      <div className="grid gap-6 lg:grid-cols-[16rem_1fr]">
        <Card className="h-fit">
          <CardBody className="space-y-5">
            <div>
              <Label htmlFor="loc">Location</Label>
              <Input id="loc" placeholder="e.g. Bengaluru" value={location} onChange={(e) => setLocation(e.target.value)} />
            </div>
            <fieldset className="space-y-1.5">
              <legend className="mb-1 text-sm font-medium text-slate-700">Work mode</legend>
              <Toggle label="Remote" checked={remote.includes("remote")} onChange={toggle(remote, setRemote, "remote")} />
              <Toggle label="Hybrid" checked={remote.includes("hybrid")} onChange={toggle(remote, setRemote, "hybrid")} />
              <Toggle label="On-site" checked={remote.includes("onsite")} onChange={toggle(remote, setRemote, "onsite")} />
            </fieldset>
            <fieldset className="space-y-1.5">
              <legend className="mb-1 text-sm font-medium text-slate-700">Job type</legend>
              <Toggle label="Full-time" checked={employment.includes("full_time")} onChange={toggle(employment, setEmployment, "full_time")} />
              <Toggle label="Internship" checked={employment.includes("internship")} onChange={toggle(employment, setEmployment, "internship")} />
              <Toggle label="Contract" checked={employment.includes("contract")} onChange={toggle(employment, setEmployment, "contract")} />
            </fieldset>
            <div>
              <Label htmlFor="exp">Experience asked</Label>
              <select id="exp" className={selectCls} value={maxExp} onChange={(e) => setMaxExp(e.target.value)}>
                <option value="">Any</option>
                <option value="0">Freshers (0 yrs)</option>
                <option value="1">Up to 1 yr</option>
                <option value="2">Up to 2 yrs</option>
                <option value="4">Up to 4 yrs</option>
              </select>
              <p className="mt-1 text-xs text-slate-500">Jobs that don&apos;t state a minimum are kept.</p>
            </div>
            <div>
              <Label htmlFor="posted">Posted</Label>
              <select id="posted" className={selectCls} value={posted} onChange={(e) => setPosted(e.target.value)}>
                <option value="">Any time</option>
                <option value="1">Last 24 hours</option>
                <option value="7">Last 7 days</option>
                <option value="30">Last 30 days</option>
              </select>
            </div>
            <Toggle label="Include closed jobs" checked={includeClosed} onChange={setIncludeClosed} />
          </CardBody>
        </Card>

        <div className="space-y-4">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-slate-400" aria-hidden />
            <Input
              className="pl-9"
              placeholder="Search titles, companies, skills… e.g. machine learning intern"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              aria-label="Search jobs"
            />
          </div>

          {jobs.isError ? (
            <Alert tone="danger" title="Could not load jobs">{jobs.error.message}</Alert>
          ) : jobs.isPending ? (
            <Spinner />
          ) : jobs.data.total === 0 ? (
            <Card>
              <CardBody className="space-y-2 py-8 text-center">
                <p className="font-medium">No jobs match.</p>
                <p className="text-sm text-slate-500">
                  Try fewer filters. If this is a new install, sources are still being checked: see{" "}
                  <Link href="/sources" className="text-brand-700 underline">Sources</Link>.
                </p>
              </CardBody>
            </Card>
          ) : (
            <>
              <p className="text-sm text-slate-500">
                {jobs.data.total.toLocaleString("en-IN")} job{jobs.data.total === 1 ? "" : "s"}
                {jobs.isFetching ? " · updating…" : ""}
              </p>
              <ul className="space-y-3">
                {jobs.data.items.map((job) => (
                  <li key={job.id}>
                    <Link href={`/jobs/${job.id}`} className="block rounded-lg border border-slate-200 bg-white p-4 shadow-sm transition-colors hover:border-brand-600">
                      <div className="flex items-start justify-between gap-4">
                        <div className="min-w-0">
                          <p className="font-medium text-slate-900">{job.title}</p>
                          <p className="text-sm text-slate-600">
                            {job.company}
                            {job.location_raw ? ` · ${job.location_raw}` : ""}
                          </p>
                        </div>
                        <span className="shrink-0 text-xs text-slate-500">
                          {timeAgo(job.posted_at ?? job.first_seen_at)}
                        </span>
                      </div>
                      <div className="mt-2"><JobBadges job={job} /></div>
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
            </>
          )}
        </div>
      </div>
    </div>
  );
}
