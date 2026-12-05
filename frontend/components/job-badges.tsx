import { Badge } from "@/components/ui/badge";
import type { JobSummary } from "@/lib/api/types";
import { EMPLOYMENT_LABEL, experienceLabel, REMOTE_LABEL } from "@/lib/format";

export function JobBadges({ job }: { job: JobSummary }) {
  const exp = experienceLabel(job.experience_min, job.experience_max);
  return (
    <div className="flex flex-wrap gap-1.5">
      {job.status === "closed" ? <Badge tone="danger">Closed</Badge> : null}
      {job.is_private ? <Badge tone="info">Imported by you</Badge> : null}
      {REMOTE_LABEL[job.remote_type] ? <Badge>{REMOTE_LABEL[job.remote_type]}</Badge> : null}
      {EMPLOYMENT_LABEL[job.employment_type] ? (
        <Badge tone={job.employment_type === "internship" ? "success" : "neutral"}>
          {EMPLOYMENT_LABEL[job.employment_type]}
        </Badge>
      ) : null}
      {exp ? <Badge title="Read from the job description">{exp}</Badge> : null}
    </div>
  );
}
