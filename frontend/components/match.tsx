"use client";

import { Sparkles } from "lucide-react";
import Link from "next/link";

import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api/client";
import { useExplainMatch, useMatch } from "@/lib/api/hooks";
import type { MatchComponent, MatchOut, Recommendation } from "@/lib/api/types";
import { timeAgo } from "@/lib/format";

const LABEL: Record<Recommendation, string> = {
  strong: "Strong match",
  possible: "Possible match",
  poor: "Unlikely match",
};
const TONE = { strong: "success", possible: "warning", poor: "neutral" } as const;

export function MatchBadge({ overall, recommendation }: { overall: number; recommendation: Recommendation }) {
  return (
    <Badge tone={TONE[recommendation]} title="Fit score out of 100">
      {LABEL[recommendation]} · {overall}
    </Badge>
  );
}

function ComponentRow({ c }: { c: MatchComponent }) {
  const assessed = c.score !== null;
  return (
    <li className="space-y-1 py-2">
      <div className="flex items-center justify-between gap-3 text-sm">
        <span className="font-medium text-slate-800">{c.label}</span>
        <span className="tabular-nums text-slate-600">
          {assessed ? `${Math.round(c.score!)}/100` : "not assessed"}
          <span className="ml-2 text-xs text-slate-400">weight {c.weight}</span>
        </span>
      </div>
      {assessed ? (
        <div className="h-1.5 overflow-hidden rounded-full bg-slate-100" aria-hidden>
          <div className="h-full rounded-full bg-brand-600" style={{ width: `${Math.max(2, c.score!)}%` }} />
        </div>
      ) : null}
      <p className="text-xs text-slate-500">{c.detail}</p>
    </li>
  );
}

function SkillList({ title, skills, tone }: { title: string; skills: string[]; tone: "success" | "danger" | "neutral" }) {
  if (skills.length === 0) return null;
  return (
    <div className="space-y-1">
      <p className="text-xs font-medium uppercase tracking-wide text-slate-500">{title}</p>
      <div className="flex flex-wrap gap-1.5">
        {skills.map((s) => (
          <Badge key={s} tone={tone}>{s}</Badge>
        ))}
      </div>
    </div>
  );
}

function Breakdown({ m, jobId }: { m: MatchOut; jobId: string }) {
  const explain = useExplainMatch(jobId);
  const ex = m.explanation;
  const r = m.requirements;
  const isAi = ex.source.startsWith("ai:");
  const triedAi = explain.isSuccess && !isAi;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-4xl font-semibold tabular-nums">{m.overall}</span>
        <MatchBadge overall={m.overall} recommendation={m.recommendation} />
        <span className="text-xs text-slate-500">computed {timeAgo(m.computed_at)}</span>
      </div>

      {m.eligibility_issues.length > 0 ? (
        <Alert tone="warning" title="Check eligibility">
          <ul className="list-disc pl-4">
            {m.eligibility_issues.map((e) => <li key={e}>{e}</li>)}
          </ul>
        </Alert>
      ) : null}

      <section className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold">{isAi ? "AI explanation" : "Why this score"}</h3>
          {!isAi ? (
            <Button variant="secondary" onClick={() => explain.mutate()} disabled={explain.isPending}>
              <Sparkles className="h-4 w-4" /> {explain.isPending ? "Explaining…" : "Explain with AI"}
            </Button>
          ) : null}
        </div>
        <p className="text-sm text-slate-700">{ex.summary}</p>
        {explain.isError ? <p className="text-sm text-red-700">{explain.error.message}</p> : null}
        {triedAi ? (
          <p className="text-xs text-slate-500">
            The AI explanation isn't available right now (no AI provider, the hourly limit, or its answer
            failed our checks), so this is the rules-based one.
          </p>
        ) : null}
        {ex.strengths.length > 0 ? (
          <ul className="space-y-2">
            {ex.strengths.map((s) => (
              <li key={s.point} className="rounded-md border border-slate-200 p-2 text-sm">
                <p className="font-medium text-slate-800">{s.point}</p>
                <ul className="mt-1 space-y-0.5">
                  {s.facts.map((f) => (
                    <li key={f.id} className="text-xs text-slate-500">From your profile: “{f.text}”</li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        ) : null}
        {ex.gaps.length > 0 ? (
          <ul className="list-disc pl-5 text-sm text-slate-600">
            {ex.gaps.map((g) => <li key={g}>{g}</li>)}
          </ul>
        ) : null}
        {isAi ? (
          <p className="text-xs text-slate-500">Written by AI from the breakdown below and your own profile facts. It cannot change the score.</p>
        ) : null}
      </section>

      <section className="grid gap-4 md:grid-cols-2">
        <SkillList title="Skills you have" skills={m.matched_skills} tone="success" />
        <SkillList title="Required skills not on your profile" skills={m.missing_required} tone="danger" />
        <SkillList title="Nice-to-have skills not on your profile" skills={m.missing_preferred} tone="neutral" />
      </section>

      <section>
        <h3 className="text-sm font-semibold">Score breakdown</h3>
        <ul className="divide-y divide-slate-100">
          {m.components.map((c) => <ComponentRow key={c.key} c={c} />)}
        </ul>
      </section>

      <details className="text-sm">
        <summary className="cursor-pointer font-medium text-slate-700">
          What the job asks for ({r.extractor === "llm" ? "read by AI, checked against the description" : "found by keyword rules"})
        </summary>
        <dl className="mt-2 grid gap-x-4 gap-y-1 text-slate-600 sm:grid-cols-[10rem_1fr]">
          <dt className="text-slate-500">Required skills</dt>
          <dd>{r.required_skills.join(", ") || "none stated"}</dd>
          <dt className="text-slate-500">Preferred skills</dt>
          <dd>{r.preferred_skills.join(", ") || "none stated"}</dd>
          <dt className="text-slate-500">Experience</dt>
          <dd>
            {r.min_years === null ? "not stated" : r.max_years !== null ? `${r.min_years}–${r.max_years} years` : `${r.min_years}+ years`}
          </dd>
          <dt className="text-slate-500">Degree</dt>
          <dd>{r.degree_levels.join(", ") || "not stated"}{r.fields_of_study.length ? ` (${r.fields_of_study.join(", ")})` : ""}</dd>
          {r.graduation_year_min !== null ? (
            <>
              <dt className="text-slate-500">Graduation year</dt>
              <dd>{r.graduation_year_min === r.graduation_year_max ? r.graduation_year_min : `${r.graduation_year_min}–${r.graduation_year_max}`}</dd>
            </>
          ) : null}
          {r.eligibility_notes.length ? (
            <>
              <dt className="text-slate-500">Other conditions</dt>
              <dd>{r.eligibility_notes.join("; ")}</dd>
            </>
          ) : null}
        </dl>
        {r.dropped.length ? (
          <p className="mt-2 text-xs text-slate-500">Removed because the description doesn't say it: {r.dropped.join("; ")}</p>
        ) : null}
      </details>

      <p className="text-xs text-slate-500">{m.disclaimer}</p>
    </div>
  );
}

/** "Check my fit" for one job: computed only when the user asks. */
export function MatchPanel({ jobId, open }: { jobId: string; open: boolean }) {
  const match = useMatch(jobId, open);
  if (!open) return null;
  return (
    <Card>
      <CardHeader title="Your fit for this job" description="Computed from your profile with fixed, published rules." />
      <CardBody>
        {match.isPending ? (
          <div className="flex items-center gap-2 text-sm text-slate-500">
            <Spinner /> Reading the job&apos;s requirements…
          </div>
        ) : match.isError ? (
          match.error instanceof ApiError && match.error.status === 409 ? (
            <Alert tone="info" title="Create your profile first">
              Matching compares jobs with your profile. <Link href="/profile" className="font-medium underline">Set it up</Link>.
            </Alert>
          ) : (
            <Alert tone="danger" title="Could not compute your fit">{match.error.message}</Alert>
          )
        ) : (
          <Breakdown m={match.data} jobId={jobId} />
        )}
      </CardBody>
    </Card>
  );
}
