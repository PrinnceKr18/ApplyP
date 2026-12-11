"use client";

import { AlertTriangle, Bot, CheckCircle2, Info, MonitorPlay, XCircle } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Field, Input, Textarea } from "@/components/ui/input";
import { useAnswerFields, useCreateApplication, useResumeAgent } from "@/lib/api/hooks";
import type {
  AgentEvent,
  ApplicationDetail,
  ApplicationState,
  FormStep,
  Intervention,
  InterventionField,
  StepField,
} from "@/lib/api/types";
import { cn } from "@/lib/utils";

type Tone = "neutral" | "info" | "success" | "warning" | "danger";

/** The page's label without its own "required" asterisks (we mark required fields ourselves). */
function plainLabel(label: string, ref: string): string {
  return label.replace(/(\s*\*)+\s*$/, "").trim() || ref;
}

const STATE: Record<ApplicationState, { label: string; tone: Tone }> = {
  docs_review: { label: "Not started", tone: "neutral" },
  filling: { label: "Agent filling", tone: "info" },
  waiting_human: { label: "Needs you", tone: "warning" },
  ready_for_review: { label: "Ready for your review", tone: "success" },
  failed: { label: "Stopped", tone: "danger" },
  withdrawn: { label: "Withdrawn", tone: "neutral" },
};

export function StateBadge({ state }: { state: ApplicationState }) {
  const s = STATE[state];
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

// ---------- activity ----------

const LEVEL = {
  info: { Icon: Info, cls: "text-slate-400" },
  success: { Icon: CheckCircle2, cls: "text-emerald-600" },
  warning: { Icon: AlertTriangle, cls: "text-amber-600" },
  error: { Icon: XCircle, cls: "text-red-600" },
} as const;

export function Activity({ events }: { events: AgentEvent[] }) {
  const end = useRef<HTMLLIElement>(null);
  // A block body: newer browsers return a Promise from scrollIntoView, which React would
  // otherwise take as this effect's cleanup function.
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [events.length]);
  if (!events.length) return <p className="text-sm text-slate-500">Nothing yet.</p>;
  return (
    <ol className="max-h-80 space-y-1.5 overflow-y-auto text-sm" aria-live="polite">
      {events.map((e) => {
        const { Icon, cls } = LEVEL[e.level as keyof typeof LEVEL] ?? LEVEL.info;
        return (
          <li key={e.seq} className="flex gap-2">
            <Icon className={cn("mt-0.5 h-4 w-4 shrink-0", cls)} aria-hidden />
            <span className="flex-1 text-slate-700">{e.message}</span>
            <time className="shrink-0 text-xs text-slate-400" dateTime={e.created_at}>
              {new Date(e.created_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
            </time>
          </li>
        );
      })}
      <li ref={end} aria-hidden />
    </ol>
  );
}

// ---------- what the agent is waiting for ----------

const REASON: Record<string, string> = {
  captcha: "The site shows a CAPTCHA. ApplyP never solves CAPTCHAs: solve it yourself in the live view, then resume.",
  login: "The site asks you to sign in. Sign in yourself in the live view (ApplyP never types passwords), then resume.",
  mfa: "The site asks for a one-time code. Enter it yourself in the live view, then resume.",
  missing_answer: "These required questions need your answer. Your answers are used for this application only.",
  validation: "The form didn't accept some values. Fix them in the live view or answer below, then resume.",
  no_form: "No application form was found on this page. Open it in the live view, then resume.",
  no_submit: "The agent couldn't find the next or submit button. Move on in the live view, then resume.",
};

function AnswerInput({
  field,
  value,
  onChange,
}: {
  field: InterventionField;
  value: string;
  onChange: (v: string) => void;
}) {
  const id = `answer-${field.ref}`;
  if (field.options?.length) {
    return (
      <select
        id={id}
        className="h-10 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        <option value="">Choose…</option>
        {field.options.map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </select>
    );
  }
  if (field.type === "textarea") return <Textarea id={id} rows={4} value={value} onChange={(e) => onChange(e.target.value)} />;
  return <Input id={id} value={value} onChange={(e) => onChange(e.target.value)} />;
}

export function InterventionPanel({ app, intervention }: { app: ApplicationDetail; intervention: Intervention }) {
  const answer = useAnswerFields(app.id);
  const resume = useResumeAgent(app.id);
  const [values, setValues] = useState<Record<string, string>>({});
  const askable = intervention.fields.filter((f) => f.type !== "file" && f.type !== "checkbox");
  const filled = askable.filter((f) => values[f.ref]?.trim());
  const error = answer.error ?? resume.error;

  return (
    <Card className="border-amber-300">
      <CardHeader title="The agent is waiting for you" description={REASON[intervention.reason] ?? intervention.detail} />
      <CardBody className="space-y-4">
        {intervention.detail && REASON[intervention.reason] ? (
          <p className="text-sm text-slate-600">{intervention.detail}</p>
        ) : null}
        {askable.length ? (
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              answer.mutate(
                filled.map((f) => ({ field_ref: f.ref, question: f.label, field_key: f.key, answer: (values[f.ref] ?? "").trim() })),
              );
            }}
          >
            {askable.map((f) => (
              <Field key={f.ref} label={`${plainLabel(f.label, f.ref)}${f.required ? " *" : ""}`} hint={f.note || undefined}>
                <AnswerInput field={f} value={values[f.ref] ?? ""} onChange={(v) => setValues((p) => ({ ...p, [f.ref]: v }))} />
              </Field>
            ))}
            <Button type="submit" disabled={!filled.length || answer.isPending}>
              {answer.isPending ? "Saving…" : "Save answers and resume"}
            </Button>
          </form>
        ) : null}
        {intervention.fields.some((f) => f.type === "file" || f.type === "checkbox") ? (
          <p className="text-sm text-slate-600">
            Uploads and tick boxes (declarations, consent) are yours to do in the live view.
          </p>
        ) : null}
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" disabled={resume.isPending} onClick={() => resume.mutate()}>
            {askable.length ? "I did it in the live view, resume" : "Resume"}
          </Button>
        </div>
        {error ? <Alert tone="danger">{error.message}</Alert> : null}
      </CardBody>
    </Card>
  );
}

// ---------- live view ----------

export function LiveView({ appId }: { appId: string }) {
  const base = `/api/v1/applications/${appId}/live`;
  const src = `${base}/vnc_lite.html?path=${encodeURIComponent(`${base.slice(1)}/websockify`)}&scale=true`;
  return (
    <Card>
      <CardHeader
        title="Live browser"
        description="What the agent sees, as it happens. You can click and type here to solve a CAPTCHA or sign in. ApplyP never does that for you."
        action={<MonitorPlay className="h-5 w-5 text-slate-400" aria-hidden />}
      />
      <CardBody className="p-0">
        <iframe title="Live browser view" src={src} className="aspect-[16/11] w-full rounded-b-lg bg-slate-900" />
      </CardBody>
    </Card>
  );
}

// ---------- what was filled, field by field ----------

const SOURCE: Record<string, string> = {
  profile: "Your profile",
  document: "Approved document",
  ai: "AI draft, fact-checked",
  answer_bank: "Answer bank",
  user: "Your answer",
  none: "",
};

const FIELD_STATUS: Record<string, { label: string; tone: Tone }> = {
  filled: { label: "Filled", tone: "success" },
  needs_user: { label: "Needs you", tone: "warning" },
  left_for_user: { label: "Left for you", tone: "neutral" },
  skipped: { label: "Left empty", tone: "neutral" },
};

function FieldRow({ f }: { f: StepField }) {
  const st = FIELD_STATUS[f.status] ?? { label: f.status, tone: "neutral" as Tone };
  return (
    <tr className="align-top">
      <td className="py-2 pr-3">
        <p className="font-medium text-slate-800">
          {plainLabel(f.label, f.ref)}
          {f.required ? <span className="text-red-600"> *</span> : null}
        </p>
        <p className="text-xs text-slate-400">{f.key.replaceAll("_", " ")}</p>
      </td>
      <td className="py-2 pr-3">
        {f.display ? <p className="whitespace-pre-line break-words text-slate-700">{f.display}</p> : null}
        {f.note ? <p className="text-xs text-slate-500">{f.note}</p> : null}
        {f.verified === false ? <p className="text-xs text-red-600">The page didn&apos;t keep this value.</p> : null}
      </td>
      <td className="whitespace-nowrap py-2 text-right">
        <Badge tone={st.tone}>{st.label}</Badge>
        {SOURCE[f.source] ? <p className="mt-1 text-xs text-slate-500">{SOURCE[f.source]}</p> : null}
      </td>
    </tr>
  );
}

export function Steps({ appId, steps }: { appId: string; steps: FormStep[] }) {
  const [shot, setShot] = useState<number | null>(null);
  return (
    <div className="space-y-4">
      {steps.map((s) => (
        <Card key={s.step_index}>
          <CardHeader
            title={`Page ${s.step_index + 1}`}
            description={`${s.fields.filter((f) => f.status === "filled").length} of ${s.fields.length} fields filled · ${s.adapter} form`}
            action={
              s.has_screenshot ? (
                <Button variant="ghost" size="sm" onClick={() => setShot(shot === s.step_index ? null : s.step_index)}>
                  {shot === s.step_index ? "Hide screenshot" : "Screenshot"}
                </Button>
              ) : null
            }
          />
          <CardBody className="space-y-3">
            {shot === s.step_index ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={`/api/v1/applications/${appId}/steps/${s.step_index}/screenshot`}
                alt={`Screenshot of page ${s.step_index + 1} after filling`}
                className="w-full rounded border border-slate-200"
              />
            ) : null}
            <table className="w-full text-sm">
              <thead className="sr-only">
                <tr>
                  <th>Field</th>
                  <th>Value</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {s.fields.map((f) => (
                  <FieldRow key={f.ref} f={f} />
                ))}
              </tbody>
            </table>
          </CardBody>
        </Card>
      ))}
    </div>
  );
}

// ---------- starting from a job ----------

/** On a job's page: hand the form to the agent. Refused (with the reason) for real employers'
 * sites: in this version the agent works only on the mock practice sites. */
export function ApplyWithAgent({ jobId }: { jobId: string }) {
  const create = useCreateApplication();
  const router = useRouter();
  return (
    <div className="mt-4 space-y-2 border-t border-slate-100 pt-4">
      <Button
        variant="secondary"
        disabled={create.isPending}
        onClick={() => create.mutate(jobId, { onSuccess: (d) => router.push(`/applications/${d.id}`) })}
      >
        <Bot className="h-4 w-4" /> Let the agent fill the application
      </Button>
      {create.error ? <Alert>{create.error.message}</Alert> : null}
    </div>
  );
}
