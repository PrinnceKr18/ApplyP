"use client";

import { Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Field, Input, Textarea } from "@/components/ui/input";
import type {
  CandidateProfile,
  Certification,
  Education,
  Experience,
  JobPreferences,
  Project,
  SkillGroups,
} from "@/lib/api/types";

type Props = {
  value: CandidateProfile;
  onChange: (next: CandidateProfile) => void;
  /** Paths (as the API reports them, e.g. "experience[0].description[2]") to highlight. */
  flagged?: string[];
  /** Hide job preferences (the draft review only covers what came from the resume). */
  showPreferences?: boolean;
};

const SKILL_GROUPS: [keyof SkillGroups, string][] = [
  ["programming_languages", "Programming languages"],
  ["ai_ml", "AI / ML"],
  ["genai_agentic_ai", "GenAI / agentic AI"],
  ["web_backend", "Web / backend"],
  ["databases", "Databases"],
  ["tools", "Tools"],
  ["other", "Other"],
];

const EMPLOYMENT: [NonNullable<JobPreferences["employment_types"]>[number], string][] = [
  ["full_time", "Full-time"],
  ["internship", "Internship"],
  ["contract", "Contract"],
  ["part_time", "Part-time"],
];
const MODES: [NonNullable<JobPreferences["work_modes"]>[number], string][] = [
  ["onsite", "On-site"],
  ["hybrid", "Hybrid"],
  ["remote", "Remote"],
];
const LEVELS: JobPreferences["experience_level"][] = [
  "Fresher / Entry-level",
  "0-2 years",
  "2-4 years",
  "All experience levels",
];

function isFlagged(flagged: string[] | undefined, prefix: string): boolean {
  return (flagged ?? []).some(
    (p) => p === prefix || p.startsWith(`${prefix}.`) || p.startsWith(`${prefix}[`),
  );
}

const flagRing = "border-amber-400 ring-2 ring-amber-100";

function toNum(s: string): number | null {
  if (s.trim() === "") return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

/** Comma-separated list input that keeps the user's typing (e.g. a trailing comma) intact. */
function ListInput({
  value,
  onChange,
  className,
  placeholder,
}: {
  value: string[];
  onChange: (v: string[]) => void;
  className?: string;
  placeholder?: string;
}) {
  const [text, setText] = useState(value.join(", "));
  const parse = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);
  useEffect(() => {
    // Re-sync only when the value changed from outside this input.
    if (parse(text).join("\u0000") !== value.join("\u0000")) setText(value.join(", "));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);
  return (
    <Input
      className={className}
      placeholder={placeholder}
      value={text}
      onChange={(e) => {
        setText(e.target.value);
        onChange(parse(e.target.value));
      }}
    />
  );
}

function ItemCard({ onRemove, children }: { onRemove: () => void; children: React.ReactNode }) {
  return (
    <div className="relative rounded-md border border-slate-200 p-4">
      <Button variant="ghost" size="icon" className="absolute right-2 top-2" onClick={onRemove} aria-label="Remove">
        <Trash2 className="h-4 w-4" />
      </Button>
      <div className="grid gap-3 pr-8 sm:grid-cols-2">{children}</div>
    </div>
  );
}

function AddButton({ onClick, label }: { onClick: () => void; label: string }) {
  return (
    <Button variant="secondary" size="sm" onClick={onClick}>
      <Plus className="h-4 w-4" /> {label}
    </Button>
  );
}

function replaceAt<T>(list: T[], i: number, item: T): T[] {
  return list.map((x, j) => (j === i ? item : x));
}

export function ProfileEditor({ value: p, onChange, flagged, showPreferences = true }: Props) {
  const set = <K extends keyof CandidateProfile>(k: K, v: CandidateProfile[K]) => onChange({ ...p, [k]: v });
  const f = (path: string) => (isFlagged(flagged, path) ? flagRing : undefined);

  const personal = p.personal!;
  const education = p.education ?? [];
  const experience = p.experience ?? [];
  const projects = p.projects ?? [];
  const certifications = p.certifications ?? [];
  const achievements = p.achievements ?? [];
  const skills = p.skills ?? {};
  const prefs = p.preferences!;

  const setPersonal = (k: keyof typeof personal, v: string) => set("personal", { ...personal, [k]: v });
  const setEdu = (i: number, e: Partial<Education>) => set("education", replaceAt(education, i, { ...education[i]!, ...e }));
  const setExp = (i: number, e: Partial<Experience>) => set("experience", replaceAt(experience, i, { ...experience[i]!, ...e }));
  const setProj = (i: number, e: Partial<Project>) => set("projects", replaceAt(projects, i, { ...projects[i]!, ...e }));
  const setCert = (i: number, e: Partial<Certification>) =>
    set("certifications", replaceAt(certifications, i, { ...certifications[i]!, ...e }));
  const setPrefs = (e: Partial<JobPreferences>) => set("preferences", { ...prefs, ...e });
  const toggle = <T,>(list: T[] | undefined, item: T, on: boolean) =>
    on ? [...(list ?? []).filter((x) => x !== item), item] : (list ?? []).filter((x) => x !== item);

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader title="Personal details" description="Encrypted at rest. Only used to fill applications you approve." />
        <CardBody className="grid gap-4 sm:grid-cols-2">
          {(
            [
              ["full_name", "Full name", "name"],
              ["email", "Email", "email"],
              ["phone", "Phone", "tel"],
              ["current_location", "Current location", "address-level2"],
              ["linkedin_url", "LinkedIn URL", "url"],
              ["github_url", "GitHub URL", "url"],
              ["portfolio_url", "Portfolio URL", "url"],
            ] as const
          ).map(([k, label, ac]) => (
            <Field key={k} label={label}>
              <Input autoComplete={ac} className={f(`personal.${k}`)} value={personal[k]} onChange={(e) => setPersonal(k, e.target.value)} />
            </Field>
          ))}
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="Summary" />
        <CardBody>
          <Textarea rows={3} maxLength={2000} className={f("summary")} value={p.summary} onChange={(e) => set("summary", e.target.value)} />
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="Education" />
        <CardBody className="space-y-3">
          {education.map((e, i) => (
            <ItemCard key={e.id ?? `new-${i}`} onRemove={() => set("education", education.filter((_, j) => j !== i))}>
              <Field label="Degree"><Input required className={f(`education[${i}].degree`)} value={e.degree} onChange={(ev) => setEdu(i, { degree: ev.target.value })} /></Field>
              <Field label="Branch"><Input className={f(`education[${i}].branch`)} value={e.branch} onChange={(ev) => setEdu(i, { branch: ev.target.value })} /></Field>
              <Field label="Institution" className="sm:col-span-2"><Input className={f(`education[${i}].institution`)} value={e.institution} onChange={(ev) => setEdu(i, { institution: ev.target.value })} /></Field>
              <Field label="Start year"><Input type="number" className={f(`education[${i}].start_year`)} value={e.start_year ?? ""} onChange={(ev) => setEdu(i, { start_year: toNum(ev.target.value) })} /></Field>
              <Field label="Graduation year"><Input type="number" className={f(`education[${i}].graduation_year`)} value={e.graduation_year ?? ""} onChange={(ev) => setEdu(i, { graduation_year: toNum(ev.target.value) })} /></Field>
              <Field label="CGPA (out of 10)"><Input type="number" step="0.01" min={0} max={10} className={f(`education[${i}].cgpa`)} value={e.cgpa ?? ""} onChange={(ev) => setEdu(i, { cgpa: toNum(ev.target.value) })} /></Field>
              <Field label="Status" hint="e.g. Pursuing, Completed"><Input value={e.status} onChange={(ev) => setEdu(i, { status: ev.target.value })} /></Field>
            </ItemCard>
          ))}
          <AddButton
            label="Add education"
            onClick={() => set("education", [...education, { degree: "", branch: "", institution: "", status: "", start_year: null, graduation_year: null, cgpa: null }])}
          />
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="Experience" description="One achievement or responsibility per line." />
        <CardBody className="space-y-3">
          {experience.map((e, i) => (
            <ItemCard key={e.id ?? `new-${i}`} onRemove={() => set("experience", experience.filter((_, j) => j !== i))}>
              <Field label="Role"><Input required className={f(`experience[${i}].role`)} value={e.role} onChange={(ev) => setExp(i, { role: ev.target.value })} /></Field>
              <Field label="Organization"><Input className={f(`experience[${i}].organization`)} value={e.organization} onChange={(ev) => setExp(i, { organization: ev.target.value })} /></Field>
              <Field label="Employment type"><Input className={f(`experience[${i}].employment_type`)} value={e.employment_type} onChange={(ev) => setExp(i, { employment_type: ev.target.value })} /></Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label="Start"><Input className={f(`experience[${i}].start_date`)} value={e.start_date} onChange={(ev) => setExp(i, { start_date: ev.target.value })} /></Field>
                <Field label="End"><Input className={f(`experience[${i}].end_date`)} value={e.end_date} onChange={(ev) => setExp(i, { end_date: ev.target.value })} /></Field>
              </div>
              <Field label="Description" className="sm:col-span-2">
                <Textarea rows={4} className={f(`experience[${i}].description`)} value={e.description} onChange={(ev) => setExp(i, { description: ev.target.value })} />
              </Field>
            </ItemCard>
          ))}
          <AddButton
            label="Add experience"
            onClick={() => set("experience", [...experience, { role: "", organization: "", employment_type: "", start_date: "", end_date: "", description: "" }])}
          />
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="Projects" />
        <CardBody className="space-y-3">
          {projects.map((e, i) => (
            <ItemCard key={e.id ?? `new-${i}`} onRemove={() => set("projects", projects.filter((_, j) => j !== i))}>
              <Field label="Name"><Input required className={f(`projects[${i}].name`)} value={e.name} onChange={(ev) => setProj(i, { name: ev.target.value })} /></Field>
              <Field label="Technologies" hint="Comma-separated"><ListInput className={f(`projects[${i}].technologies`)} value={e.technologies ?? []} onChange={(v) => setProj(i, { technologies: v })} /></Field>
              <Field label="Description" className="sm:col-span-2"><Textarea rows={3} className={f(`projects[${i}].description`)} value={e.description} onChange={(ev) => setProj(i, { description: ev.target.value })} /></Field>
              <Field label="Repository URL"><Input className={f(`projects[${i}].repository_url`)} value={e.repository_url} onChange={(ev) => setProj(i, { repository_url: ev.target.value })} /></Field>
              <Field label="Demo URL"><Input className={f(`projects[${i}].demo_url`)} value={e.demo_url} onChange={(ev) => setProj(i, { demo_url: ev.target.value })} /></Field>
              <Field label="Outcomes" hint="One per line" className="sm:col-span-2">
                <Textarea
                  rows={2}
                  className={f(`projects[${i}].outcomes`)}
                  value={(e.outcomes ?? []).join("\n")}
                  onChange={(ev) => setProj(i, { outcomes: ev.target.value.split("\n") })}
                  onBlur={() => setProj(i, { outcomes: (e.outcomes ?? []).map((o) => o.trim()).filter(Boolean) })}
                />
              </Field>
            </ItemCard>
          ))}
          <AddButton
            label="Add project"
            onClick={() => set("projects", [...projects, { name: "", description: "", technologies: [], repository_url: "", demo_url: "", outcomes: [] }])}
          />
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="Skills" description="Comma-separated. Only list skills you can show evidence for." />
        <CardBody className="grid gap-4 sm:grid-cols-2">
          {SKILL_GROUPS.map(([k, label]) => (
            <Field key={k} label={label}>
              <ListInput className={f(`skills.${k}`)} value={skills[k] ?? []} onChange={(v) => set("skills", { ...skills, [k]: v })} />
            </Field>
          ))}
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="Certifications" />
        <CardBody className="space-y-3">
          {certifications.map((e, i) => (
            <ItemCard key={e.id ?? `new-${i}`} onRemove={() => set("certifications", certifications.filter((_, j) => j !== i))}>
              <Field label="Name"><Input required className={f(`certifications[${i}].name`)} value={e.name} onChange={(ev) => setCert(i, { name: ev.target.value })} /></Field>
              <Field label="Issuer"><Input className={f(`certifications[${i}].issuer`)} value={e.issuer} onChange={(ev) => setCert(i, { issuer: ev.target.value })} /></Field>
              <Field label="Year"><Input type="number" className={f(`certifications[${i}].year`)} value={e.year ?? ""} onChange={(ev) => setCert(i, { year: toNum(ev.target.value) })} /></Field>
              <Field label="Credential URL"><Input className={f(`certifications[${i}].credential_url`)} value={e.credential_url} onChange={(ev) => setCert(i, { credential_url: ev.target.value })} /></Field>
            </ItemCard>
          ))}
          <AddButton label="Add certification" onClick={() => set("certifications", [...certifications, { name: "", issuer: "", year: null, credential_url: "" }])} />
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="Achievements" />
        <CardBody className="space-y-3">
          {achievements.map((e, i) => (
            <ItemCard key={e.id ?? `new-${i}`} onRemove={() => set("achievements", achievements.filter((_, j) => j !== i))}>
              <Field label="Description" className="sm:col-span-2">
                <Input required className={f(`achievements[${i}].description`)} value={e.description} onChange={(ev) => set("achievements", replaceAt(achievements, i, { ...e, description: ev.target.value }))} />
              </Field>
              <Field label="Year"><Input type="number" className={f(`achievements[${i}].year`)} value={e.year ?? ""} onChange={(ev) => set("achievements", replaceAt(achievements, i, { ...e, year: toNum(ev.target.value) }))} /></Field>
            </ItemCard>
          ))}
          <AddButton label="Add achievement" onClick={() => set("achievements", [...achievements, { description: "", year: null }])} />
        </CardBody>
      </Card>

      {showPreferences ? (
        <Card>
          <CardHeader
            title="Job preferences"
            description="Every application needs your explicit approval before it is submitted. This cannot be turned off."
          />
          <CardBody className="grid gap-4 sm:grid-cols-2">
            <Field label="Target roles" hint="Comma-separated, e.g. AI Engineer, ML Intern">
              <ListInput value={prefs.target_roles ?? []} onChange={(v) => setPrefs({ target_roles: v })} />
            </Field>
            <Field label="Preferred locations" hint="Comma-separated">
              <ListInput value={prefs.locations ?? []} onChange={(v) => setPrefs({ locations: v })} />
            </Field>
            <Field label="Experience level">
              <select
                className="h-10 w-full rounded-md border border-slate-300 bg-white px-3 text-sm"
                value={prefs.experience_level}
                onChange={(e) => setPrefs({ experience_level: e.target.value as JobPreferences["experience_level"] })}
              >
                {LEVELS.map((l) => <option key={l}>{l}</option>)}
              </select>
            </Field>
            <div />
            <fieldset>
              <legend className="mb-1 text-sm font-medium text-slate-700">Employment types</legend>
              <div className="flex flex-wrap gap-4">
                {EMPLOYMENT.map(([v, label]) => (
                  <label key={v} className="flex items-center gap-2 text-sm">
                    <input type="checkbox" checked={prefs.employment_types?.includes(v) ?? false} onChange={(e) => setPrefs({ employment_types: toggle(prefs.employment_types, v, e.target.checked) })} />
                    {label}
                  </label>
                ))}
              </div>
            </fieldset>
            <fieldset>
              <legend className="mb-1 text-sm font-medium text-slate-700">Work modes</legend>
              <div className="flex flex-wrap gap-4">
                {MODES.map(([v, label]) => (
                  <label key={v} className="flex items-center gap-2 text-sm">
                    <input type="checkbox" checked={prefs.work_modes?.includes(v) ?? false} onChange={(e) => setPrefs({ work_modes: toggle(prefs.work_modes, v, e.target.checked) })} />
                    {label}
                  </label>
                ))}
              </div>
            </fieldset>
          </CardBody>
        </Card>
      ) : null}
    </div>
  );
}

/** Drop blank lines from multi-line list fields before sending. */
export function cleanProfile(p: CandidateProfile): CandidateProfile {
  return {
    ...p,
    projects: (p.projects ?? []).map((x) => ({ ...x, outcomes: (x.outcomes ?? []).map((o) => o.trim()).filter(Boolean) })),
  };
}

