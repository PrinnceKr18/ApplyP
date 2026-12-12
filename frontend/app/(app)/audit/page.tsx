"use client";

import { ShieldCheck } from "lucide-react";
import { useState } from "react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { useAudit, useVerifyAudit } from "@/lib/api/hooks";

// What ApplyP guarantees, each enforced in code (see the README's "Safety guarantees").
const GUARANTEES = [
  "Nothing is submitted without your explicit approval of that exact filled form; the approval works once and expires after 5 minutes.",
  "If anything in the form changes after you approve it, nothing is sent.",
  "The agent fills forms only on the mock practice sites in this version, never on a real employer's site.",
  "CAPTCHAs, sign-ins and one-time codes pause the agent for you; they are never bypassed.",
  "Legal, visa, demographic, category and salary questions, and consent boxes, are answered only by you.",
  "Resumes and answers use only facts from your profile; anything the AI writes is fact-checked against them.",
  "Your profile, answers, notes, reminders, uploaded files and screenshots are stored encrypted.",
];

const ACTION: Record<string, string> = {
  "auth.register": "Account created",
  "auth.login": "Signed in",
  "auth.login_failed": "Failed sign-in",
  "auth.logout": "Signed out",
  "auth.sign_out_everywhere": "Signed out everywhere",
  "resume.uploaded": "Resume uploaded",
  "resume.parsed": "Resume read",
  "resume.parse_failed": "Resume couldn't be read",
  "resume.confirmed": "Resume details confirmed",
  "profile.saved": "Profile saved",
  "document.requested": "Tailored document requested",
  "document.approved": "Tailored document approved",
  "source.created": "Job source added",
  "source.updated": "Job source changed",
  "application.created": "Application started",
  "application.fill_requested": "Agent asked to fill a form",
  "application.approved": "You approved a form for submission",
  "application.submit_permit": "Submit permitted (approval matched)",
  "application.submit_refused": "Submission refused",
  "application.submitted": "Application submitted",
  "application.rejected_by_user": "You decided not to submit",
  "application.deleted": "Application deleted",
  "application.status": "Status updated",
  "application.marked_applied": "Tracked an application you made yourself",
  "tracker.exported": "Tracker exported (CSV)",
  "account.exported": "All your data exported",
};

function label(action: string): string {
  return ACTION[action] ?? action.replaceAll(".", " · ").replaceAll("_", " ");
}

export default function AuditPage() {
  const [pages, setPages] = useState<(number | null)[]>([null]);
  const before = pages[pages.length - 1] ?? null;
  const audit = useAudit(before);
  const verify = useVerifyAudit();

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <header className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">Safety &amp; Audit</h1>
        <p className="text-sm text-slate-500">
          What ApplyP will and won&apos;t do, and a record of everything done in your account.
        </p>
      </header>

      <Card>
        <CardHeader title="Guarantees" description="Enforced in ApplyP's code, not left to the AI." />
        <CardBody>
          <ul className="space-y-2">
            {GUARANTEES.map((g) => (
              <li key={g} className="flex gap-2 text-sm text-slate-700">
                <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" aria-hidden />
                {g}
              </li>
            ))}
          </ul>
        </CardBody>
      </Card>

      <Card>
        <CardHeader
          title="Audit log"
          description="Append-only. Each entry is chained to the one before by a SHA-256 hash, so an edited or deleted entry is detectable."
          action={
            <Button size="sm" variant="secondary" disabled={verify.isPending} onClick={() => verify.mutate()}>
              {verify.isPending ? "Checking…" : "Check integrity"}
            </Button>
          }
        />
        <CardBody className="space-y-4">
          {verify.data ? (
            verify.data.ok ? (
              <Alert tone="success">Intact: all {verify.data.checked.toLocaleString("en-IN")} entries check out.</Alert>
            ) : (
              <Alert tone="danger">
                The chain is broken at entry {verify.data.first_bad_seq}: an entry was changed or removed.
              </Alert>
            )
          ) : null}
          {verify.error ? <Alert tone="danger">{verify.error.message}</Alert> : null}
          {audit.isError ? <Alert tone="danger">{audit.error.message}</Alert> : null}
          {audit.isPending ? (
            <Spinner />
          ) : (
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="py-2 pr-3 font-medium">When</th>
                  <th className="py-2 pr-3 font-medium">What</th>
                  <th className="py-2 font-medium">By</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {audit.data?.entries.map((e) => (
                  <tr key={e.seq} className="align-top">
                    <td className="whitespace-nowrap py-2 pr-3 text-slate-500">
                      {new Date(e.at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}
                    </td>
                    <td className="py-2 pr-3">
                      <p className="text-slate-800">{label(e.action)}</p>
                      {typeof e.details.reason === "string" ? (
                        <p className="text-xs text-slate-500">{e.details.reason}</p>
                      ) : null}
                    </td>
                    <td className="py-2 text-slate-600">
                      {e.actor === "agent" ? "Agent" : e.actor === "user" ? "You" : e.actor}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="flex gap-2">
            {pages.length > 1 ? (
              <Button size="sm" variant="ghost" onClick={() => setPages((p) => p.slice(0, -1))}>
                Newer
              </Button>
            ) : null}
            {audit.data?.next_before ? (
              <Button size="sm" variant="ghost" onClick={() => setPages((p) => [...p, audit.data!.next_before!])}>
                Older
              </Button>
            ) : null}
          </div>
        </CardBody>
      </Card>
    </div>
  );
}
