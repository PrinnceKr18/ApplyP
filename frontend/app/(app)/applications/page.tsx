"use client";

import { FlaskConical, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { StateBadge } from "@/components/applications";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { useApplications, useDeleteApplication, useMockJobs, usePractice } from "@/lib/api/hooks";
import { timeAgo } from "@/lib/format";

// Approved and submitted applications stay in your history (the server refuses to delete them).
const KEEP = new Set(["approved", "submitting", "submitted", "under_review", "interview", "offer", "rejected"]);

export default function ApplicationsPage() {
  const apps = useApplications();
  const mocks = useMockJobs();
  const practice = usePractice();
  const del = useDeleteApplication();
  const router = useRouter();

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <header className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">Applications</h1>
        <p className="text-sm text-slate-500">
          The agent opens the application form, fills it from your profile, approved documents and answers, and stops
          before the final submit button. It pauses for anything only you can do, and submits only after you review and
          approve the filled form. In this version it works only on the mock practice sites below, never on a real
          employer&apos;s site.
        </p>
      </header>

      {apps.isPending ? <Spinner /> : null}
      {apps.isError ? <Alert tone="danger">{apps.error.message}</Alert> : null}
      {apps.data?.length ? (
        <Card>
          <CardBody className="p-0">
            <ul className="divide-y divide-slate-100">
              {apps.data.map((a) => (
                <li key={a.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
                  <Link href={`/applications/${a.id}`} className="min-w-0 flex-1 space-y-1">
                    <p className="truncate font-medium text-slate-900 hover:text-brand-700">{a.job_title}</p>
                    <p className="text-xs text-slate-500">
                      {a.company} · updated {timeAgo(a.updated_at)}
                    </p>
                  </Link>
                  <div className="flex items-center gap-2">
                    <StateBadge state={a.state} />
                    {KEEP.has(a.state) ? null : (
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label="Delete"
                        title="Delete"
                        disabled={del.isPending}
                        onClick={() => {
                          if (confirm("Delete this application and its activity? A running agent is stopped."))
                            del.mutate(a.id);
                        }}
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </CardBody>
        </Card>
      ) : null}

      <Card>
        <CardHeader
          title="Practice on a mock site"
          description="Fictional companies and forms, shaped like common applicant tracking systems. Adds a private practice job; tailor and approve a resume for it, then let the agent fill the form."
          action={<FlaskConical className="h-5 w-5 text-slate-400" aria-hidden />}
        />
        <CardBody className="p-0">
          {mocks.isError ? <Alert tone="danger" className="m-5">{mocks.error.message}</Alert> : null}
          <ul className="divide-y divide-slate-100">
            {mocks.data?.map((m) => (
              <li key={m.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
                <div className="min-w-0 flex-1 space-y-0.5">
                  <p className="font-medium text-slate-900">
                    {m.title} <span className="font-normal text-slate-500">· {m.company}</span>
                  </p>
                  <p className="text-xs text-slate-500">{m.teaches}</p>
                </div>
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={practice.isPending}
                  onClick={() => practice.mutate(m.id, { onSuccess: (d) => router.push(`/applications/${d.id}`) })}
                >
                  Practice
                </Button>
              </li>
            ))}
          </ul>
          {practice.error ? <Alert tone="danger" className="m-5">{practice.error.message}</Alert> : null}
        </CardBody>
      </Card>
    </div>
  );
}
