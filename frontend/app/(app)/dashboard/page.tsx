"use client";

import { CheckCircle2, Circle } from "lucide-react";
import Link from "next/link";

import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { KpiTiles, ReminderItem } from "@/components/tracking";
import { useAnalytics, useDocuments, useFacts, useGaps, useMe, useProfile, useReminders } from "@/lib/api/hooks";
import type { CandidateProfile } from "@/lib/api/types";

function completeness(p: CandidateProfile) {
  const skills = Object.values(p.skills ?? {}).flat().length;
  return [
    { label: "Name and contact email", done: Boolean(p.personal?.full_name && p.personal.email) },
    { label: "Education", done: (p.education ?? []).length > 0 },
    { label: "At least 3 skills", done: skills >= 3 },
    { label: "A project or experience entry", done: (p.projects ?? []).length + (p.experience ?? []).length > 0 },
    { label: "Target roles", done: (p.preferences?.target_roles ?? []).length > 0 },
  ];
}

const fmtDate = (iso: string) => new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
const fmtSize = (b: number) => (b < 1024 * 1024 ? `${Math.round(b / 1024)} KB` : `${(b / 1024 / 1024).toFixed(1)} MB`);

export default function DashboardPage() {
  const me = useMe();
  const profile = useProfile();
  const facts = useFacts();
  const docs = useDocuments();
  const gaps = useGaps();
  const stats = useAnalytics();
  const due = useReminders({ withinDays: 0 });

  if (profile.isPending) return <Spinner />;
  if (profile.isError) return <Alert tone="danger" title="Could not load your data">{profile.error.message}</Alert>;

  const p = profile.data?.profile;
  const checks = p ? completeness(p) : [];
  const done = checks.filter((c) => c.done).length;

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">
          {p?.personal?.full_name ? `Hi, ${p.personal.full_name.split(" ")[0]}` : "Welcome to ApplyP"}
        </h1>
        <p className="text-sm text-slate-500">Signed in as {me.data?.email}</p>
      </header>

      {!p ? (
        <Card>
          <CardHeader title="Start with your profile" description="Everything ApplyP does is grounded in what your profile says about you." />
          <CardBody>
            <Link href="/profile"><Button>Set up my profile</Button></Link>
          </CardBody>
        </Card>
      ) : (
        <div className="grid gap-6 md:grid-cols-3">
          <Card className="md:col-span-2">
            <CardHeader
              title="Profile"
              description={`Revision ${profile.data!.revision}`}
              action={<Badge tone={done === checks.length ? "success" : "warning"}>{done}/{checks.length} complete</Badge>}
            />
            <CardBody>
              <ul className="space-y-2">
                {checks.map((c) => (
                  <li key={c.label} className="flex items-center gap-2 text-sm">
                    {c.done ? <CheckCircle2 className="h-4 w-4 text-emerald-600" aria-hidden /> : <Circle className="h-4 w-4 text-slate-300" aria-hidden />}
                    <span className={c.done ? "text-slate-700" : "text-slate-500"}>{c.label}</span>
                  </li>
                ))}
              </ul>
              <Link href="/profile" className="mt-4 inline-block text-sm font-medium text-brand-700 hover:underline">Edit profile →</Link>
            </CardBody>
          </Card>
          <Card>
            <CardHeader title="Verified facts" description="Statements resumes and answers may draw on." />
            <CardBody>
              {facts.isPending ? <Spinner /> : facts.isError ? (
                <p className="text-sm text-red-700">{facts.error.message}</p>
              ) : (
                <p className="text-3xl font-semibold">{facts.data.length}</p>
              )}
            </CardBody>
          </Card>
        </div>
      )}

      {p ? (
        <Card>
          <CardHeader
            title="Skills your best matches ask for"
            description={
              gaps.data?.based_on
                ? `From your ${gaps.data.based_on} best-scoring open jobs. Add a skill to your profile only if you really have it.`
                : "Shown after you refresh your matches."
            }
            action={<Link href="/matches" className="text-sm font-medium text-brand-700 hover:underline">Matches →</Link>}
          />
          <CardBody>
            {gaps.isPending ? <Spinner /> : gaps.isError ? (
              <p className="text-sm text-red-700">{gaps.error.message}</p>
            ) : !gaps.data || gaps.data.based_on === 0 ? (
              <p className="text-sm text-slate-500">No scored jobs yet.</p>
            ) : (
              <div className="grid gap-4 md:grid-cols-2">
                <div>
                  <p className="mb-2 text-xs font-medium uppercase tracking-wide text-slate-500">Missing from your profile</p>
                  {gaps.data.missing.length === 0 ? (
                    <p className="text-sm text-slate-500">None: your profile covers the required skills.</p>
                  ) : (
                    <ul className="space-y-1">
                      {gaps.data.missing.map((g) => (
                        <li key={g.skill} className="text-sm" title={g.examples.length ? `e.g. ${g.examples.join(", ")}` : undefined}>
                          <span className="font-medium">{g.skill}</span>
                          <span className="text-slate-500"> · {g.jobs} job{g.jobs === 1 ? "" : "s"}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div>
                  <p className="mb-2 text-xs font-medium uppercase tracking-wide text-slate-500">In demand, and you have them</p>
                  <div className="flex flex-wrap gap-1.5">
                    {gaps.data.in_demand_you_have.map((g) => (
                      <Badge key={g.skill} tone="success">{g.skill} · {g.jobs}</Badge>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </CardBody>
        </Card>
      ) : null}

      <Card>
        <CardHeader title="Uploaded resumes" description="Stored encrypted. Listed newest first." />
        <CardBody>
          {docs.isPending ? <Spinner /> : docs.isError ? (
            <p className="text-sm text-red-700">{docs.error.message}</p>
          ) : docs.data.length === 0 ? (
            <p className="text-sm text-slate-500">No resumes uploaded yet.</p>
          ) : (
            <ul className="divide-y divide-slate-100">
              {docs.data.map((doc) => (
                <li key={doc.id} className="flex items-center justify-between py-2 text-sm">
                  <span className="truncate font-medium">{doc.filename}</span>
                  <span className="shrink-0 text-slate-500">{fmtSize(doc.size_bytes)} · {fmtDate(doc.created_at)}</span>
                </li>
              ))}
            </ul>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader
          title="Your applications"
          action={<Link href="/tracker" className="text-sm font-medium text-brand-700 hover:underline">Tracker →</Link>}
        />
        <CardBody className="space-y-4">
          {stats.data ? <KpiTiles a={stats.data} /> : stats.isError ? (
            <p className="text-sm text-red-700">{stats.error.message}</p>
          ) : <Spinner />}
          {due.data?.length ? (
            <div>
              <p className="mb-1 text-xs font-medium uppercase tracking-wide text-slate-500">Reminders due</p>
              <ul className="divide-y divide-slate-100">
                {due.data.map((r) => <ReminderItem key={r.id} r={r} appId={null} showJob />)}
              </ul>
            </div>
          ) : null}
          <p className="text-xs text-slate-500">
            The agent fills and submits (with your approval) only on the mock practice sites in this version. Track
            applications you make yourself with “I applied myself” on a job.
          </p>
        </CardBody>
      </Card>
    </div>
  );
}
