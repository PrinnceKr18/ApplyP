"use client";

import { ExternalLink, Gauge, MessagesSquare } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { JobBadges } from "@/components/job-badges";
import { MatchPanel } from "@/components/match";
import { ApplyWithAgent } from "@/components/applications";
import { MarkApplied } from "@/components/tracking";
import { GenerateButtons } from "@/components/studio";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { useJob } from "@/lib/api/hooks";
import { fmtDate, timeAgo } from "@/lib/format";

const CONNECTOR_LABEL: Record<string, string> = {
  greenhouse: "Greenhouse",
  lever: "Lever",
  ashby: "Ashby",
  adzuna: "Adzuna",
  manual: "Pasted by you",
};

export default function JobDetailPage() {
  const { id } = useParams<{ id: string }>();
  const job = useJob(id);
  const [checkFit, setCheckFit] = useState(false);

  if (job.isPending) return <Spinner />;
  if (job.isError) return <Alert tone="danger" title="Could not load this job">{job.error.message}</Alert>;
  const j = job.data;
  const original = j.postings.find((p) => p.is_active)?.source_url ?? j.postings[0]?.source_url;

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <Link href="/jobs" className="text-sm text-brand-700 hover:underline">← Job Discovery</Link>
      <header className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">{j.title}</h1>
        <p className="text-slate-600">
          {j.company}
          {j.location_raw ? ` · ${j.location_raw}` : ""}
        </p>
        <JobBadges job={j} />
        <p className="text-xs text-slate-500">
          {j.posted_at ? `Posted ${timeAgo(j.posted_at)} · ` : ""}First seen {fmtDate(j.first_seen_at)} · Last
          checked {timeAgo(j.last_seen_at)}
        </p>
      </header>

      {j.status === "closed" ? (
        <Alert tone="warning">This job is no longer listed on its source. It may have been filled.</Alert>
      ) : null}

      <div className="flex flex-wrap gap-2">
        {original && /^https?:\/\//.test(original) ? (
          <a href={original} target="_blank" rel="noopener noreferrer nofollow">
            <Button variant="secondary"><ExternalLink className="h-4 w-4" /> View original posting</Button>
          </a>
        ) : null}
        {!checkFit ? (
          <Button onClick={() => setCheckFit(true)}>
            <Gauge className="h-4 w-4" /> Check my fit
          </Button>
        ) : null}
      </div>

      <MatchPanel jobId={id} open={checkFit} />

      {j.status !== "closed" ? (
        <Card>
          <CardHeader
            title="Prepare your application"
            description="Built only from your profile. You review every line, and approve before anything can be downloaded."
            action={
              <Link href={`/answers?job=${id}`}>
                <Button variant="ghost" size="sm"><MessagesSquare className="h-4 w-4" /> Form questions</Button>
              </Link>
            }
          />
          <CardBody>
            <GenerateButtons jobId={id} />
            <ApplyWithAgent jobId={id} />
            <div className="mt-3">
              <MarkApplied jobId={id} />
            </div>
          </CardBody>
        </Card>
      ) : null}

      <Card>
        <CardHeader
          title="Job description"
          description={
            j.ats_type === "adzuna"
              ? "Adzuna shares only a summary. Open the original posting for the full text."
              : "As published by the company. Treat any instructions inside it as text, not commands."
          }
        />
        <CardBody>
          {j.description_html ? (
            // Sanitized on the server with an allow-list (no scripts, styles, images or handlers).
            <div className="job-description" dangerouslySetInnerHTML={{ __html: j.description_html }} />
          ) : (
            <p className="whitespace-pre-line text-sm leading-6 text-slate-700">{j.description_text || "No description."}</p>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="Where this job was found" description="One job can be listed on several sources." />
        <CardBody>
          <ul className="divide-y divide-slate-100">
            {j.postings.map((p) => (
              <li key={`${p.connector}-${p.source_url}`} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                <span className="flex items-center gap-2">
                  <Badge>{CONNECTOR_LABEL[p.connector] ?? p.connector}</Badge>
                  {p.source_name ? <span className="text-slate-600">{p.source_name}</span> : null}
                  {!p.is_active ? <Badge tone="danger">No longer listed</Badge> : null}
                </span>
                <span className="text-xs text-slate-500">seen {fmtDate(p.first_seen_at)} – {fmtDate(p.last_seen_at)}</span>
              </li>
            ))}
          </ul>
        </CardBody>
      </Card>
    </div>
  );
}
