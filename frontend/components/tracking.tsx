"use client";

import { Bell, CheckCircle2, MessageSquare, Milestone, ShieldCheck, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Field, Input, Textarea } from "@/components/ui/input";
import {
  useAddNote,
  useAddReminder,
  useDeleteNote,
  useDeleteReminder,
  useMarkApplied,
  useNotes,
  useReminderDone,
  useReminders,
  useSetStatus,
  useTimeline,
} from "@/lib/api/hooks";
import type { Analytics, ApplicationDetail, Reminder, TrackedState } from "@/lib/api/types";
import { cn } from "@/lib/utils";

/** Sent applications: what the user records about the employer's side. */
export const SENT = new Set(["submitted", "under_review", "interview", "offer", "rejected"]);

// Mirrors the server's state machine (app/services/applications.py), which decides.
const NEXT: Record<string, TrackedState[]> = {
  submitted: ["under_review", "interview", "offer", "rejected"],
  under_review: ["interview", "offer", "rejected"],
  interview: ["offer", "rejected"],
};

const STATUS_LABEL: Record<TrackedState, string> = {
  under_review: "Under review",
  interview: "Interview",
  offer: "Offer",
  rejected: "Rejected",
};

function day(iso: string): string {
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

function inDays(n: number): string {
  const d = new Date();
  d.setDate(d.getDate() + n);
  d.setHours(9, 0, 0, 0);
  return d.toISOString();
}

// ---------- status ----------

export function StatusControls({ app }: { app: ApplicationDetail }) {
  const set = useSetStatus(app.id);
  const [note, setNote] = useState("");
  const next = NEXT[app.state] ?? [];
  return (
    <div className="space-y-3">
      {next.length ? (
        <>
          <p className="text-sm text-slate-600">
            Heard from the employer? Record it here. ApplyP doesn&apos;t read your email, so statuses change only when
            you set them.
          </p>
          <Input
            aria-label="Note for this status change (optional)"
            placeholder="Note (optional), e.g. “HR round on Monday”"
            value={note}
            maxLength={500}
            onChange={(e) => setNote(e.target.value)}
          />
          <div className="flex flex-wrap gap-2">
            {next.map((s) => (
              <Button
                key={s}
                size="sm"
                variant={s === "rejected" ? "secondary" : "primary"}
                disabled={set.isPending}
                onClick={() => {
                  if (s === "rejected" || s === "offer") {
                    if (!confirm(`Mark this application “${STATUS_LABEL[s]}”? This is final.`)) return;
                  }
                  set.mutate({ state: s, note }, { onSuccess: () => setNote("") });
                }}
              >
                {STATUS_LABEL[s]}
              </Button>
            ))}
          </div>
        </>
      ) : (
        <p className="text-sm text-slate-600">
          This application is closed ({app.state === "offer" ? "offer" : "rejected"}).
        </p>
      )}
      {set.error ? <Alert tone="danger">{set.error.message}</Alert> : null}
    </div>
  );
}

// ---------- notes ----------

export function Notes({ appId }: { appId: string }) {
  const notes = useNotes(appId);
  const add = useAddNote(appId);
  const del = useDeleteNote(appId);
  const [body, setBody] = useState("");
  return (
    <div className="space-y-3">
      <form
        className="space-y-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (body.trim()) add.mutate(body, { onSuccess: () => setBody("") });
        }}
      >
        <Field label="Add a note" htmlFor="note-body" hint="Private to you and stored encrypted.">
          <Textarea id="note-body" rows={3} maxLength={5000} value={body} onChange={(e) => setBody(e.target.value)} />
        </Field>
        <Button type="submit" size="sm" disabled={!body.trim() || add.isPending}>
          Save note
        </Button>
      </form>
      {add.error ? <Alert tone="danger">{add.error.message}</Alert> : null}
      <ul className="space-y-2">
        {notes.data?.map((n) => (
          <li key={n.id} className="flex gap-2 rounded-md border border-slate-200 p-3 text-sm">
            <div className="min-w-0 flex-1">
              <p className="whitespace-pre-line break-words text-slate-800">{n.body}</p>
              <p className="mt-1 text-xs text-slate-400">{day(n.created_at)}</p>
            </div>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Delete note"
              title="Delete note"
              disabled={del.isPending}
              onClick={() => confirm("Delete this note?") && del.mutate(n.id)}
            >
              <Trash2 className="h-4 w-4" />
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}

// ---------- reminders ----------

export function ReminderItem({ r, appId, showJob }: { r: Reminder; appId: string | null; showJob?: boolean }) {
  const done = useReminderDone(appId);
  const del = useDeleteReminder(appId);
  return (
    <li className="flex items-start gap-3 py-2 text-sm">
      <input
        type="checkbox"
        className="mt-0.5 h-4 w-4"
        aria-label={`Done: ${r.title}`}
        checked={Boolean(r.done_at)}
        disabled={done.isPending}
        onChange={(e) => done.mutate({ id: r.id, done: e.target.checked })}
      />
      <div className="min-w-0 flex-1">
        <p className={cn("text-slate-800", r.done_at && "text-slate-400 line-through")}>{r.title}</p>
        <p className="text-xs text-slate-500">
          {showJob ? (
            <>
              <Link href={`/applications/${r.application_id}`} className="hover:underline">
                {r.job_title} · {r.company}
              </Link>
              {" · "}
            </>
          ) : null}
          {day(r.due_at)}
        </p>
      </div>
      {r.due ? <Badge tone="warning">Due</Badge> : null}
      {appId ? (
        <Button
          variant="ghost"
          size="icon"
          aria-label="Delete reminder"
          title="Delete reminder"
          disabled={del.isPending}
          onClick={() => del.mutate(r.id)}
        >
          <Trash2 className="h-4 w-4" />
        </Button>
      ) : null}
    </li>
  );
}

export function Reminders({ appId }: { appId: string }) {
  const list = useReminders({ appId });
  const add = useAddReminder(appId);
  const [title, setTitle] = useState("Follow up");
  const [date, setDate] = useState("");
  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600">
        Reminders show here, in the tracker and on the dashboard when they&apos;re due. ApplyP doesn&apos;t send email
        or notifications.
      </p>
      <div className="flex flex-wrap gap-2">
        {[3, 7, 14].map((n) => (
          <Button
            key={n}
            size="sm"
            variant="secondary"
            disabled={add.isPending}
            onClick={() => add.mutate({ title: title.trim() || "Follow up", due_at: inDays(n) })}
          >
            <Bell className="h-4 w-4" /> In {n} days
          </Button>
        ))}
      </div>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (date) add.mutate({ title: title.trim() || "Follow up", due_at: new Date(`${date}T09:00`).toISOString() });
        }}
      >
        <Field label="Reminder" htmlFor="reminder-title" className="min-w-48 flex-1">
          <Input id="reminder-title" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
        </Field>
        <Field label="On" htmlFor="reminder-date">
          <Input id="reminder-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
        <Button type="submit" size="sm" variant="secondary" disabled={!date || add.isPending}>
          Add
        </Button>
      </form>
      {add.error ? <Alert tone="danger">{add.error.message}</Alert> : null}
      {list.data?.length ? (
        <ul className="divide-y divide-slate-100">
          {list.data.map((r) => (
            <ReminderItem key={r.id} r={r} appId={appId} />
          ))}
        </ul>
      ) : null}
    </div>
  );
}

// ---------- timeline ----------

const KIND = {
  status: Milestone,
  note: MessageSquare,
  approval: ShieldCheck,
  reminder: Bell,
} as const;

export function Timeline({ appId }: { appId: string }) {
  const items = useTimeline(appId);
  if (!items.data?.length) return <p className="text-sm text-slate-500">Nothing yet.</p>;
  return (
    <ol className="space-y-3">
      {items.data.map((i, n) => {
        const Icon = KIND[i.kind] ?? Milestone;
        return (
          <li key={`${i.at}-${n}`} className="flex gap-3 text-sm">
            <Icon className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="font-medium text-slate-800">{i.title}</p>
              {i.detail ? <p className="whitespace-pre-line break-words text-slate-600">{i.detail}</p> : null}
              <p className="text-xs text-slate-400">
                {day(i.at)}
                {i.kind === "status" ? ` · by ${i.actor === "agent" ? "the agent" : "you"}` : ""}
              </p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/** Tracking an application once it's sent: status, reminders, notes, timeline. */
export function TrackingPanel({ app }: { app: ApplicationDetail }) {
  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
      <div className="min-w-0 space-y-6">
        <Card>
          <CardHeader
            title="Status"
            description={
              app.submitted_via === "manual"
                ? "You applied outside ApplyP and track it here."
                : "Submitted by ApplyP with your approval."
            }
          />
          <CardBody>
            <StatusControls app={app} />
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Follow-up reminders" />
          <CardBody>
            <Reminders appId={app.id} />
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Notes" />
          <CardBody>
            <Notes appId={app.id} />
          </CardBody>
        </Card>
      </div>
      <Card className="h-fit">
        <CardHeader title="Timeline" />
        <CardBody>
          <Timeline appId={app.id} />
        </CardBody>
      </Card>
    </div>
  );
}

// ---------- "I applied myself" ----------

export function MarkApplied({ jobId }: { jobId: string }) {
  const mark = useMarkApplied();
  const [open, setOpen] = useState(false);
  const [date, setDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [doneId, setDoneId] = useState<string | null>(null);
  if (doneId) {
    return (
      <Alert tone="success">
        Added to your tracker.{" "}
        <Link href={`/applications/${doneId}`} className="font-medium underline">
          Open it
        </Link>
      </Alert>
    );
  }
  if (!open) {
    return (
      <Button variant="secondary" size="sm" onClick={() => setOpen(true)}>
        <CheckCircle2 className="h-4 w-4" /> I applied myself
      </Button>
    );
  }
  return (
    <form
      className="flex flex-wrap items-end gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        mark.mutate(
          { job_id: jobId, applied_at: new Date(`${date}T12:00`).toISOString() },
          { onSuccess: (d) => setDoneId(d.id) },
        );
      }}
    >
      <Field label="Applied on" htmlFor="applied-on" hint="Only records it in your tracker; nothing is sent.">
        <Input
          id="applied-on"
          type="date"
          value={date}
          max={new Date().toISOString().slice(0, 10)}
          onChange={(e) => setDate(e.target.value)}
        />
      </Field>
      <Button type="submit" size="sm" disabled={!date || mark.isPending}>
        Add to tracker
      </Button>
      <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
        Cancel
      </Button>
      {mark.error ? (
        <Alert tone="danger" className="w-full">
          {mark.error.message}
        </Alert>
      ) : null}
    </form>
  );
}

// ---------- analytics ----------

function pct(v: number | null | undefined): string {
  return v === null || v === undefined ? "–" : `${Math.round(v * 100)}%`;
}

export function StatTile({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      <p className="text-sm text-slate-500">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">{value}</p>
      {hint ? <p className="mt-0.5 text-xs text-slate-400">{hint}</p> : null}
    </div>
  );
}

export function KpiTiles({ a }: { a: Analytics }) {
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
      <StatTile label="Applications sent" value={a.submitted} hint={`${a.total} in total`} />
      <StatTile label="Heard back" value={pct(a.response_rate)} hint={`${a.responded} of ${a.submitted}`} />
      <StatTile label="Interviews" value={a.interviews} hint={pct(a.interview_rate) + " of sent"} />
      <StatTile label="Offers" value={a.offers} />
      <StatTile
        label="Days to hear back"
        value={a.median_days_to_response ?? "–"}
        hint={a.median_days_to_response !== null ? "median" : "no replies yet"}
      />
    </div>
  );
}

/** One series as horizontal bars: thin, rounded at the value end, value at the tip. */
export function Funnel({ steps }: { steps: Analytics["funnel"] }) {
  const max = Math.max(1, ...steps.map((s) => s.count));
  return (
    <figure>
      <ul className="space-y-2">
        {steps.map((s) => (
          <li key={s.label} className="grid grid-cols-[7rem_1fr] items-center gap-3 text-sm">
            <span className="text-slate-600">{s.label}</span>
            <div className="flex items-center gap-2" title={`${s.label}: ${s.count}`}>
              <div
                className="h-4 rounded-r bg-brand-600"
                style={{ width: `${(s.count / max) * 85}%`, minWidth: s.count ? 4 : 0 }}
              />
              <span className="tabular-nums text-slate-700">{s.count}</span>
            </div>
          </li>
        ))}
      </ul>
      <figcaption className="sr-only">{steps.map((s) => `${s.label}: ${s.count}`).join(", ")}</figcaption>
    </figure>
  );
}

/** Applications sent per week: one series of columns with a hover value and a table view. */
export function WeeklyColumns({ weeks }: { weeks: Analytics["weekly"] }) {
  const max = Math.max(1, ...weeks.map((w) => w.submitted));
  const label = (iso: string) =>
    new Date(`${iso}T00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
  return (
    <figure className="space-y-2">
      <div className="relative">
        <div className="absolute inset-x-0 top-0 border-t border-slate-100" aria-hidden />
        <span className="absolute -top-2 right-0 bg-white pl-1 text-xs tabular-nums text-slate-400" aria-hidden>
          {max}
        </span>
        <div className="flex h-36 items-end gap-2 border-b border-slate-200 pt-3">
          {weeks.map((w) => (
            <div
              key={w.week_start}
              className="group relative flex h-full flex-1 items-end justify-center"
              title={`Week of ${label(w.week_start)}: ${w.submitted} sent`}
            >
              <div
                className="w-full max-w-6 rounded-t bg-brand-600 group-hover:bg-brand-700"
                style={{ height: `${(w.submitted / max) * 100}%`, minHeight: w.submitted ? 4 : 0 }}
              />
              <span className="pointer-events-none absolute -top-5 hidden rounded bg-slate-800 px-1.5 py-0.5 text-xs text-white group-hover:block">
                {w.submitted}
              </span>
            </div>
          ))}
        </div>
      </div>
      <div className="flex gap-2 text-xs text-slate-400">
        {weeks.map((w, i) => (
          <span key={w.week_start} className="flex-1 text-center">
            {i % 2 === 0 || i === weeks.length - 1 ? label(w.week_start) : ""}
          </span>
        ))}
      </div>
      <details className="text-sm">
        <summary className="cursor-pointer text-slate-500">Show as a table</summary>
        <table className="mt-2 w-full text-left">
          <thead className="text-slate-500">
            <tr>
              <th className="font-medium">Week of</th>
              <th className="text-right font-medium">Sent</th>
            </tr>
          </thead>
          <tbody>
            {weeks.map((w) => (
              <tr key={w.week_start}>
                <td>{label(w.week_start)}</td>
                <td className="text-right tabular-nums">{w.submitted}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}
