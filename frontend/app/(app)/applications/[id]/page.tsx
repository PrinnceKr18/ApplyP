"use client";

import { ArrowLeft, Bot, Square, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";

import { Activity, InterventionPanel, LiveView, ReviewPanel, StateBadge, Steps } from "@/components/applications";
import { GenerateButtons } from "@/components/studio";
import { SENT, TrackingPanel } from "@/components/tracking";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { useActivity, useApplication, useCancelAgent, useDeleteApplication, useFill } from "@/lib/api/hooks";

export default function ApplicationPage() {
  const { id } = useParams<{ id: string }>();
  const q = useApplication(id);
  const events = useActivity(id);
  const fill = useFill(id);
  const cancel = useCancelAgent(id);
  const del = useDeleteApplication();
  const router = useRouter();

  if (q.isPending) return <Spinner />;
  if (q.isError) return <Alert tone="danger">{q.error.message}</Alert>;
  const a = q.data;
  const working = ["filling", "waiting_human", "approved", "submitting"].includes(a.state);
  const canFill = ["docs_review", "ready_for_review", "failed"].includes(a.state);
  const hasResume = Boolean(a.approved_documents.resume);
  const runError = a.run?.status === "failed" ? a.run.error_detail : null;
  const sent = SENT.has(a.state);
  const manual = a.submitted_via === "manual";

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <Link href="/applications" className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800">
        <ArrowLeft className="h-4 w-4" /> Applications
      </Link>

      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold tracking-tight">{a.job_title}</h1>
          <p className="text-sm text-slate-500">
            {a.company} · <span className="break-all">{a.apply_url}</span>
          </p>
        </div>
        <div className="flex items-center gap-2">
          <StateBadge state={a.state} />
          {working ? (
            <Button variant="secondary" size="sm" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
              <Square className="h-4 w-4" /> Stop the agent
            </Button>
          ) : sent ? (
            manual && a.deletable ? (
              <Button
                variant="ghost"
                size="sm"
                disabled={del.isPending}
                onClick={() => {
                  if (confirm("Remove this application from your tracker, with its notes and reminders?"))
                    del.mutate(a.id, { onSuccess: () => router.push("/tracker") });
                }}
              >
                <Trash2 className="h-4 w-4" /> Remove
              </Button>
            ) : null
          ) : canFill ? (
            <Button size="sm" disabled={!hasResume || fill.isPending} onClick={() => fill.mutate()}>
              <Bot className="h-4 w-4" /> {a.run ? "Fill again" : "Let the agent fill the form"}
            </Button>
          ) : null}
        </div>
      </header>

      {fill.error ? <Alert tone="danger">{fill.error.message}</Alert> : null}
      {cancel.error ? <Alert tone="danger">{cancel.error.message}</Alert> : null}

      {!hasResume && !sent ? (
        <Card>
          <CardHeader
            title="First, approve a resume for this job"
            description="The agent uploads only documents you approved. Tailor a resume (and, if you like, a cover letter), review it, approve it, then come back here."
          />
          <CardBody>{a.job_id ? <GenerateButtons jobId={a.job_id} /> : null}</CardBody>
        </Card>
      ) : null}

      {a.state === "ready_for_review" ? <ReviewPanel app={a} /> : null}
      {a.state === "approved" || a.state === "submitting" ? (
        <Alert>
          You approved this form. The agent is filling it again with exactly the values you approved and submits it only
          if everything matches. You can still stop it until it presses submit.
        </Alert>
      ) : null}
      {sent && manual ? (
        <Alert>
          You applied outside ApplyP
          {a.submitted_at ? ` on ${new Date(a.submitted_at).toLocaleDateString("en-IN")}` : ""} and track it here.
          ApplyP sent nothing.
        </Alert>
      ) : null}
      {sent && !manual ? (
        <Alert tone={a.submit_confirmed === false ? "warning" : "success"}>
          {a.submit_confirmed === false
            ? "Submitted, but the site didn't show a clear confirmation. Check the page after submitting, below."
            : "Submitted with your approval."}
          {a.submitted_at ? ` ${new Date(a.submitted_at).toLocaleString("en-IN")}.` : null}
          {a.confirmation_text ? (
            <span className="mt-1 block text-xs">The site said: “{a.confirmation_text}”</span>
          ) : null}
        </Alert>
      ) : null}
      {a.state === "rejected_by_user" ? (
        <Alert>You decided not to submit this application. Nothing was sent.</Alert>
      ) : null}
      {a.run?.status === "queued" ? (
        <Alert>
          Waiting for the browser. It runs one application at a time, and starts this one as soon as the current one
          finishes, is stopped, or times out after 30 minutes waiting for its owner.
        </Alert>
      ) : null}
      {a.state === "failed" && runError ? <Alert tone="danger">{runError}</Alert> : null}
      {a.state === "docs_review" && a.run?.status === "cancelled" ? <Alert>You stopped the agent.</Alert> : null}

      {a.intervention && a.state === "waiting_human" ? (
        <InterventionPanel app={a} intervention={a.intervention} />
      ) : null}

      {sent ? <TrackingPanel app={a} /> : null}

      {manual ? null : (
        <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
          <div className="min-w-0 space-y-6">
            {a.live_view ? <LiveView appId={a.id} /> : null}
            {a.steps.length ? <Steps appId={a.id} steps={a.steps} /> : null}
            {!a.live_view && !a.steps.length && hasResume ? (
              <Alert>
                When you start the agent you can watch it here, live. It fills only from your profile, your approved
                documents and your answers, and never touches legal, demographic or salary questions on its own.
              </Alert>
            ) : null}
          </div>
          <Card className="h-fit">
            <CardHeader title="Activity" />
            <CardBody>
              <Activity events={events} />
            </CardBody>
          </Card>
        </div>
      )}
      {a.payload_hash ? (
        <p className="text-xs text-slate-400">
          Filled values fingerprint (SHA-256): <code className="break-all">{a.payload_hash}</code>
        </p>
      ) : null}
    </div>
  );
}
