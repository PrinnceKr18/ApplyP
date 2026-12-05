import type { components } from "./schema";

type S = components["schemas"];
export type CandidateProfile = S["CandidateProfile"];
export type ProfileOut = S["ProfileOut"];
export type ProfileFact = S["ProfileFactOut"];
export type DocumentOut = S["DocumentOut"];
export type DraftOut = S["DraftOut"];
export type UnverifiedValue = S["UnverifiedValue"];
export type UploadAccepted = S["UploadAccepted"];
export type SessionOut = S["SessionOut"];
export type UserOut = S["UserOut"];
export type Education = S["EducationEntry"];
export type Experience = S["ExperienceEntry"];
export type Project = S["ProjectEntry"];
export type Certification = S["CertificationEntry"];
export type Achievement = S["AchievementEntry"];
export type SkillGroups = S["SkillGroups"];
export type JobPreferences = S["JobPreferences"];

/** The backend's defaults for a new profile (see backend/app/schemas/profile.py). */
export function emptyProfile(): CandidateProfile {
  return {
    profile_version: "1.0",
    personal: {
      full_name: "",
      email: "",
      phone: "",
      current_location: "India",
      portfolio_url: "",
      linkedin_url: "",
      github_url: "",
    },
    summary: "",
    education: [],
    skills: {},
    projects: [],
    experience: [],
    certifications: [],
    achievements: [],
    preferences: {
      target_roles: [],
      locations: ["India"],
      experience_level: "Fresher / Entry-level",
      employment_types: ["full_time"],
      work_modes: ["onsite", "hybrid", "remote"],
      job_sources: [],
      application_policy: "review_required",
    },
  };
}
