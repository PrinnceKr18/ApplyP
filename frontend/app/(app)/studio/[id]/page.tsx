"use client";

import { CheckCircle2, Download, RefreshCw, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";

import { KIND_LABEL, LetterView, ModeBadge, ReportView, ResumeView, StatusBadge } from "@/components/studio";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { useApproveDocument, useDeleteDocument, useGenerateDocument, useGeneratedDocument } from "@/lib/api/hooks";
import type { LetterContent, ResumeContent } from "@/lib/api/types";
import { fmtDate } from "@/lib/format";

export default function StudioDocumentPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const doc = useGeneratedDocument(id);
  const approve = useApproveDocument(id);
  const del = useDeleteDocument();
  const regenerate = useGenerateDocument(doc.data?.job_id ?? "");

  if (doc.isPending) return <Spinner />;
  if (doc.isError) return <Alert tone="danger" title="Could not load this document">{doc.error.message}</Alert>;
  const d = doc.data;
  const busy = d.status === "queued" || d.status === "generating";
  const ready = d.status === "draft" || d.status === "approved";

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <Link href="/studio" className="text-sm text-brand-700 hover:underline">← Resumes &amp; Cover Letters</Link>
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-2">
          <h1 className="text-2xl font-semibold tracking-tight">
            {KIND_LABEL[d.kind]} for {d.job_title}
          </h1>
          <p className="text-slate-600">
            {d.job_id ? (
              <Link href={`/jobs/${d.job_id}`} className="hover:underline">{d.company}</Link>
            ) : (
              d.company
            )}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge status={d.status} />
            <ModeBadge mode={d.mode} />
            {d.approved_at ? <span className="text-xs text-slate-500">Approved {fmtDate(d.approved_at)}</span> : null}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {d.status === "draft" ? (
            <Button onClick={() => approve.mutate()} disabled={approve.isPending || d.missing_facts.length > 0}>
              <CheckCircle2 className="h-4 w-4" /> Approve
            </Button>
          ) : null}
          {d.status === "approved" ? (
            <>
              <a href={`/api/v1/generated-documents/${d.id}/file?format=pdf`} download>
                <Button><Download className="h-4 w-4" /> PDF</Button>
              </a>
              <a href={`/api/v1/generated-documents/${d.id}/file?format=docx`} download>
                <Button variant="secondary"><Download className="h-4 w-4" /> Word</Button>
              </a>
            </>
          ) : null}
          {d.job_id && !busy ? (
            <Button
              variant="secondary"
              disabled={regenerate.isPending}
              onClick={() => regenerate.mutate(d.kind, { onSuccess: (n) => router.push(`/studio/${n.id}`) })}
            >
              <RefreshCw className="h-4 w-4" /> Write a new version
            </Button>
          ) : null}
          <Button
            variant="ghost"
            disabled={del.isPending}
            onClick={() => {
              if (confirm("Delete this document?")) del.mutate(d.id, { onSuccess: () => router.replace("/studio") });
            }}
          >
            <Trash2 className="h-4 w-4" /> Delete
          </Button>
        </div>
      </header>

      {approve.isError ? <Alert tone="danger">{approve.error.message}</Alert> : null}
      {regenerate.isError ? <Alert tone="danger">{regenerate.error.message}</Alert> : null}
      {busy ? (
        <Alert>
          <span className="inline-flex items-center gap-2">
            <Spinner label="" />
            {d.status === "queued" ? "Waiting for the worker…" : "Writing and fact-checking…"} This usually takes under
            a minute.
          </span>
        </Alert>
      ) : null}
      {d.status === "failed" ? <Alert tone="danger" title="This document could not be written">{d.error}</Alert> : null}
      {d.missing_facts.length ? (
        <Alert tone="warning" title="Your profile changed">
          Some lines cite facts that are no longer in your profile (marked in red). Write a new version before approving.
        </Alert>
      ) : d.profile_changed && ready ? (
        <Alert tone="info">Your profile changed after this was written. It may be worth writing a new version.</Alert>
      ) : null}
      {d.status === "draft" ? (
        <Alert tone="warning" title="Review before approving">
          Read every line. Click a line to see the part of your profile it comes from. Approving confirms it is accurate;
          only approved documents can be downloaded.
        </Alert>
      ) : null}

      {ready && d.content ? (
        d.kind === "resume" ? (
          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader title="Your profile" description="All your lines, as you wrote them." />
              <CardBody>
                {d.original ? <ResumeView content={d.original as ResumeContent} citations={d.citations} /> : <p className="text-sm text-slate-500">Profile unavailable.</p>}
              </CardBody>
            </Card>
            <Card className="border-brand-200">
              <CardHeader title="Tailored for this job" description="Chosen and ordered for this role. Click a line for its source." />
              <CardBody>
                <ResumeView content={d.content as ResumeContent} citations={d.citations} />
              </CardBody>
            </Card>
          </div>
        ) : (
          <Card>
            <CardHeader title="Cover letter" description="Click a sentence for its source. Your name and contact details are added when you download." />
            <CardBody>
              <LetterView content={d.content as LetterContent} citations={d.citations} />
            </CardBody>
          </Card>
        )
      ) : null}

      {!busy && Object.keys(d.report).length ? (
        <Card>
          <CardHeader title="Fact check" description="What was removed because your profile doesn't support it." />
          <CardBody>
            <ReportView report={d.report} />
          </CardBody>
        </Card>
      ) : null}
    </div>
  );
}
