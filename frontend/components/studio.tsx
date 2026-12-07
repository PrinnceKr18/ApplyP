"use client";

import { FileText, Mail, Quote } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useGenerateDocument, useGeneratedDocuments } from "@/lib/api/hooks";
import type {
  CitedFact,
  CitedLine,
  DocumentKind,
  GeneratedSummary,
  LetterContent,
  ResumeContent,
  Violation,
} from "@/lib/api/types";
import { cn } from "@/lib/utils";

export const KIND_LABEL: Record<DocumentKind, string> = {
  resume: "Tailored resume",
  cover_letter: "Cover letter",
};

const STATUS: Record<GeneratedSummary["status"], { label: string; tone: "neutral" | "info" | "success" | "warning" | "danger" }> = {
  queued: { label: "Queued", tone: "neutral" },
  generating: { label: "Writing…", tone: "info" },
  draft: { label: "Needs your review", tone: "warning" },
  approved: { label: "Approved", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
};

export function StatusBadge({ status }: { status: GeneratedSummary["status"] }) {
  const s = STATUS[status];
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

export function ModeBadge({ mode }: { mode: string | null }) {
  if (!mode) return null;
  return mode === "ai" ? (
    <Badge tone="info" title="Lines chosen and reworded by the AI, each checked against your profile">AI-tailored, fact-checked</Badge>
  ) : (
    <Badge title="Your own lines, word for word, ordered by relevance to the job">Your lines, reordered</Badge>
  );
}

// ---------- a line and its sources ----------

/** A generated line. Click it to see the profile facts (or job text) it is based on. */
function Cited({ line, citations }: { line: CitedLine; citations: Record<string, CitedFact> }) {
  const [open, setOpen] = useState(false);
  const facts = line.fact_ids.map((id) => citations[id]).filter((f): f is CitedFact => Boolean(f));
  const missing = line.fact_ids.length - facts.length;
  const fromJob = line.kind === "job" || (line.job_quote && facts.length === 0);
  return (
    <span className="block">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className={cn(
          "rounded text-left decoration-dotted underline-offset-4 hover:bg-brand-50 hover:underline",
          open && "bg-brand-50",
          missing > 0 && "bg-red-50",
        )}
        title="Show where this comes from"
      >
        {line.text}
      </button>
      {open ? (
        <span className="mt-1 block space-y-1 rounded-md border border-slate-200 bg-slate-50 p-2 text-xs text-slate-600">
          {facts.map((f) => (
            <span key={f.id} className="block">
              <span className="font-medium text-slate-700">From your profile:</span> {f.text}
            </span>
          ))}
          {line.job_quote ? (
            <span className="block">
              <Quote className="mr-1 inline h-3 w-3" aria-hidden />
              <span className="font-medium text-slate-700">From the job posting:</span> “{line.job_quote}”
            </span>
          ) : null}
          {line.kind === "job" ? <span className="block">Standard opening, from the job title and company.</span> : null}
          {missing > 0 ? (
            <span className="block text-red-700">
              {missing} cited fact{missing > 1 ? "s are" : " is"} no longer in your profile.
            </span>
          ) : null}
          {facts.length === 0 && !fromJob && missing === 0 ? <span className="block">No source.</span> : null}
        </span>
      ) : null}
    </span>
  );
}

function Lines({ lines, citations }: { lines: CitedLine[]; citations: Record<string, CitedFact> }) {
  return (
    <ul className="ml-4 list-disc space-y-1 text-sm text-slate-700">
      {lines.map((l, i) => (
        <li key={i}>
          <Cited line={l} citations={citations} />
        </li>
      ))}
    </ul>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="border-b border-slate-200 pb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">{title}</h3>
      {children}
    </section>
  );
}

const dates = (a: string, b: string) => [a, b].filter(Boolean).join(" – ");

export function ResumeView({ content, citations }: { content: ResumeContent; citations: Record<string, CitedFact> }) {
  return (
    <div className="space-y-5">
      {content.summary.length ? (
        <Section title="Summary">
          <div className="space-y-1 text-sm text-slate-700">
            {content.summary.map((l, i) => (
              <Cited key={i} line={l} citations={citations} />
            ))}
          </div>
        </Section>
      ) : null}
      {content.skills.length ? (
        <Section title="Skills">
          <div className="flex flex-wrap gap-1.5">
            {content.skills.map((s) => (
              <Badge key={s}>{s}</Badge>
            ))}
          </div>
        </Section>
      ) : null}
      {content.experience.length ? (
        <Section title="Experience">
          {content.experience.map((e) => (
            <div key={e.entry_id} className="space-y-1">
              <p className="text-sm font-medium text-slate-900">
                {e.role}
                {e.organization ? `, ${e.organization}` : ""}
                <span className="ml-2 text-xs font-normal text-slate-500">{dates(e.start_date, e.end_date)}</span>
              </p>
              <Lines lines={e.lines} citations={citations} />
            </div>
          ))}
        </Section>
      ) : null}
      {content.projects.length ? (
        <Section title="Projects">
          {content.projects.map((p) => (
            <div key={p.entry_id} className="space-y-1">
              <p className="text-sm font-medium text-slate-900">
                {p.name}
                {p.technologies.length ? (
                  <span className="ml-2 text-xs font-normal text-slate-500">{p.technologies.join(", ")}</span>
                ) : null}
              </p>
              <Lines lines={p.lines} citations={citations} />
            </div>
          ))}
        </Section>
      ) : null}
      {content.education.length ? (
        <Section title="Education">
          {content.education.map((e, i) => (
            <p key={i} className="text-sm text-slate-700">
              <span className="font-medium text-slate-900">{[e.degree, e.branch].filter(Boolean).join(", ")}</span>
              {e.institution ? ` · ${e.institution}` : ""}
              {e.graduation_year ? ` · ${e.graduation_year}` : ""}
              {e.cgpa ? ` · CGPA ${e.cgpa}` : ""}
            </p>
          ))}
        </Section>
      ) : null}
      {content.certifications.length ? (
        <Section title="Certifications">
          <ul className="ml-4 list-disc text-sm text-slate-700">
            {content.certifications.map((c, i) => (
              <li key={i}>{[c.name, c.issuer, c.year].filter(Boolean).join(" · ")}</li>
            ))}
          </ul>
        </Section>
      ) : null}
      {content.achievements.length ? (
        <Section title="Achievements">
          <Lines
            lines={content.achievements.map((a) => ({ text: a.year ? `${a.text} (${a.year})` : a.text, fact_ids: a.fact_ids }))}
            citations={citations}
          />
        </Section>
      ) : null}
    </div>
  );
}

export function LetterView({ content, citations }: { content: LetterContent; citations: Record<string, CitedFact> }) {
  return (
    <div className="space-y-4 text-sm leading-6 text-slate-700">
      <p>{content.greeting}</p>
      {content.paragraphs.map((p, i) => (
        <div key={i} className="space-y-0.5">
          {p.map((s, j) => (
            <Cited key={j} line={s} citations={citations} />
          ))}
        </div>
      ))}
      <p>{content.closing}</p>
      <p className="text-slate-500">[Your name, added when you download]</p>
    </div>
  );
}

/** What the fact check removed, and why. */
export function ReportView({ report }: { report: Record<string, unknown> }) {
  const violations = (report.violations as Violation[] | undefined) ?? [];
  const rounds = Number(report.rounds ?? 0);
  if (violations.length === 0) {
    return (
      <p className="text-sm text-slate-600">
        {report.mode === "ai"
          ? "Every line the AI wrote passed the fact check on the first try."
          : "Nothing was rewritten: these are your own lines."}
      </p>
    );
  }
  const finalRound = Math.max(...violations.map((v) => v.round));
  return (
    <div className="space-y-3 text-sm">
      <p className="text-slate-600">
        {rounds > 1
          ? "The AI's first draft had lines its sources don't support. It was asked to fix them once; lines that still failed were removed."
          : "These were removed before you saw the draft."}
      </p>
      <ul className="space-y-2">
        {violations.map((v, i) => (
          <li key={i} className="rounded-md border border-slate-200 p-2">
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <Badge tone={v.round === finalRound && v.round > 0 ? "danger" : "neutral"}>
                {v.round === 0 ? "note" : v.round === finalRound ? "removed" : `draft ${v.round}, fixed or retried`}
              </Badge>
              <span>{v.section}</span>
            </div>
            {v.text ? <p className="mt-1 text-slate-800 line-through decoration-red-400">{v.text}</p> : null}
            <ul className="mt-1 list-disc pl-5 text-xs text-red-700">
              {v.problems.map((p, j) => (
                <li key={j}>{p}</li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </div>
  );
}

// ---------- on the job page ----------

export function GenerateButtons({ jobId }: { jobId: string }) {
  const router = useRouter();
  const gen = useGenerateDocument(jobId);
  const existing = useGeneratedDocuments(jobId);
  const start = (kind: DocumentKind) => gen.mutate(kind, { onSuccess: (d) => router.push(`/studio/${d.id}`) });
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" onClick={() => start("resume")} disabled={gen.isPending}>
          <FileText className="h-4 w-4" /> Tailor my resume
        </Button>
        <Button variant="secondary" onClick={() => start("cover_letter")} disabled={gen.isPending}>
          <Mail className="h-4 w-4" /> Write a cover letter
        </Button>
      </div>
      {gen.isError ? <Alert tone="danger">{gen.error.message}</Alert> : null}
      {existing.data?.length ? (
        <p className="text-xs text-slate-500">
          For this job:{" "}
          {existing.data.map((d, i) => (
            <span key={d.id}>
              {i > 0 ? ", " : ""}
              <Link href={`/studio/${d.id}`} className="text-brand-700 hover:underline">
                {KIND_LABEL[d.kind].toLowerCase()} ({STATUS[d.status].label.toLowerCase()})
              </Link>
            </span>
          ))}
        </p>
      ) : null}
    </div>
  );
}
