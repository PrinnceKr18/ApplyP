import type { EmploymentType, RemoteType } from "@/lib/api/types";

const rtf = new Intl.RelativeTimeFormat("en-IN", { numeric: "auto" });

export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "";
  const days = Math.round((new Date(iso).getTime() - Date.now()) / 86_400_000);
  if (Math.abs(days) < 1) return "today";
  if (Math.abs(days) < 30) return rtf.format(days, "day");
  if (Math.abs(days) < 365) return rtf.format(Math.round(days / 30), "month");
  return rtf.format(Math.round(days / 365), "year");
}

export const fmtDate = (iso: string) =>
  new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });

export const REMOTE_LABEL: Record<RemoteType, string> = {
  onsite: "On-site",
  hybrid: "Hybrid",
  remote: "Remote",
  unknown: "",
};

export const EMPLOYMENT_LABEL: Record<EmploymentType, string> = {
  full_time: "Full-time",
  internship: "Internship",
  contract: "Contract",
  part_time: "Part-time",
  temporary: "Temporary",
  unknown: "",
};

export function experienceLabel(min: number | null, max: number | null): string {
  if (min === null && max === null) return "";
  if (max === null) return `${min}+ yrs`;
  return `${min}–${max} yrs`;
}
