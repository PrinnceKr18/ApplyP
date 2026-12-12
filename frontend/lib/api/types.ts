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

export type JobSummary = S["JobSummary"];
export type JobDetail = S["JobDetail"];
export type JobPage = S["JobPage"];
export type JobImportRequest = S["JobImportRequest"];
export type JobImportResult = S["JobImportResult"];
export type SourceOut = S["SourceOut"];
export type SourceCreate = S["SourceCreate"];
export type SourceUpdate = S["SourceUpdate"];
export type RunOut = S["RunOut"];
export type ConnectorOut = S["ConnectorOut"];
export type RemoteType = JobSummary["remote_type"];
export type EmploymentType = JobSummary["employment_type"];

export type MatchOut = S["MatchOut"];
export type MatchComponent = S["ComponentOut"];
export type MatchExplanation = S["ExplanationOut"];
export type Recommendation = MatchOut["recommendation"];
export type RecommendationItem = S["RecommendationItem"];
export type RecommendationPage = S["RecommendationPage"];
export type RefreshStatus = S["RefreshStatus"];
export type GapsOut = S["GapsOut"];

export type GeneratedSummary = S["GeneratedSummary"];
export type GeneratedDetail = S["GeneratedDetail"];
export type DocumentKind = GeneratedSummary["kind"];
export type CitedFact = S["CitedFact"];
export type QuestionAnswer = S["QuestionAnswer"];
export type QuestionCategory = QuestionAnswer["category"];
export type AnswerOut = S["AnswerOut"];
export type AnswerIn = S["AnswerIn"];

/** Content of a generated resume (backend/app/services/generated.py: assemble_resume). */
export type CitedLine = { text: string; fact_ids: string[]; job_quote?: string | null; kind?: string };
export type ResumeContent = {
  summary: CitedLine[];
  skills: string[];
  experience: {
    entry_id: string;
    role: string;
    organization: string;
    employment_type?: string;
    start_date: string;
    end_date: string;
    lines: CitedLine[];
  }[];
  projects: {
    entry_id: string;
    name: string;
    technologies: string[];
    repository_url?: string;
    demo_url?: string;
    lines: CitedLine[];
  }[];
  education: { degree: string; branch: string; institution: string; graduation_year: number | null; cgpa: number | null }[];
  certifications: { name: string; issuer: string; year: number | null }[];
  achievements: { text: string; year: number | null; fact_ids: string[] }[];
};
export type LetterContent = { greeting: string; paragraphs: CitedLine[][]; closing: string };
export type Violation = { round: number; section: string; text: string; problems: string[] };

// ---------- applications and the browser agent (M6) ----------
export type MockJob = S["MockJobOut"];
export type ApplicationState = S["ApplicationSummary"]["state"];
export type ApplicationSummary = S["ApplicationSummary"];
export type ApplicationDetail = S["ApplicationDetail"];
export type AgentRun = S["AgentRunOut"];
export type Intervention = S["InterventionOut"];
export type InterventionField = S["InterventionField"];
export type FormStep = S["StepOut"];
export type StepField = S["StepField"];
export type Approval = S["ApprovalOut"];
export type AgentEvent = S["EventOut"];
export type FieldAnswer = S["FieldAnswer"];

// ---------- tracking, privacy and audit (M8) ----------
export type TrackedState = S["StatusIn"]["state"];
export type TrackerRow = S["TrackerRow"];
export type Analytics = S["AnalyticsOut"];
export type Note = S["NoteOut"];
export type Reminder = S["ReminderOut"];
export type TimelineItem = S["TimelineItemOut"];
export type AuditPage = S["AuditOut"];
export type AuditEntry = S["AuditEntryOut"];
export type ChainReport = S["ChainOut"];
