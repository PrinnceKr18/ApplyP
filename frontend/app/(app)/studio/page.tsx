"use client";

import { Trash2 } from "lucide-react";
import Link from "next/link";

import { KIND_LABEL, ModeBadge, StatusBadge } from "@/components/studio";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardBody } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { useDeleteDocument, useGeneratedDocuments } from "@/lib/api/hooks";
import { timeAgo } from "@/lib/format";

export default function StudioPage() {
  const docs = useGeneratedDocuments();
  const del = useDeleteDocument();

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <header className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">Resumes &amp; Cover Letters</h1>
        <p className="text-sm text-slate-500">
          Documents tailored to one job each, built only from your profile. Every line shows where it comes from, and
          nothing can be downloaded until you approve it. Start one from a job&apos;s page.
        </p>
      </header>

      {docs.isPending ? <Spinner /> : null}
      {docs.isError ? <Alert tone="danger">{docs.error.message}</Alert> : null}
      {docs.data?.length === 0 ? (
        <Alert>
          Nothing yet. Open a job from <Link href="/matches" className="underline">Matches</Link> or{" "}
          <Link href="/jobs" className="underline">Job Discovery</Link> and choose &ldquo;Tailor my resume&rdquo; or
          &ldquo;Write a cover letter&rdquo;.
        </Alert>
      ) : null}

      {docs.data?.length ? (
        <Card>
          <CardBody className="p-0">
            <ul className="divide-y divide-slate-100">
              {docs.data.map((d) => (
                <li key={d.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
                  <Link href={`/studio/${d.id}`} className="min-w-0 flex-1 space-y-1">
                    <p className="truncate font-medium text-slate-900 hover:text-brand-700">
                      {KIND_LABEL[d.kind]} · {d.job_title}
                    </p>
                    <p className="text-xs text-slate-500">
                      {d.company} · {timeAgo(d.created_at)}
                    </p>
                  </Link>
                  <div className="flex items-center gap-2">
                    <ModeBadge mode={d.mode} />
                    <StatusBadge status={d.status} />
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label="Delete"
                      title="Delete"
                      disabled={del.isPending}
                      onClick={() => {
                        if (confirm("Delete this document?")) del.mutate(d.id);
                      }}
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          </CardBody>
        </Card>
      ) : null}
    </div>
  );
}
