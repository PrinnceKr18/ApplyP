"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "./client";
import type {
  AnswerIn,
  AnswerOut,
  DocumentKind,
  GeneratedDetail,
  GeneratedSummary,
  QuestionAnswer,
  CandidateProfile,
  ConnectorOut,
  DocumentOut,
  DraftOut,
  JobDetail,
  JobImportRequest,
  JobImportResult,
  JobPage,
  GapsOut,
  MatchOut,
  ProfileFact,
  ProfileOut,
  RecommendationPage,
  RefreshStatus,
  RunOut,
  SessionOut,
  SourceCreate,
  SourceOut,
  SourceUpdate,
  UnverifiedValue,
  UploadAccepted,
  UserOut,
} from "./types";

export const keys = {
  me: ["me"] as const,
  profile: ["profile"] as const,
  facts: ["profile", "facts"] as const,
  documents: ["documents"] as const,
  draft: (id: string) => ["drafts", id] as const,
};

export function useMe() {
  return useQuery({
    queryKey: keys.me,
    queryFn: () => api<UserOut>("/auth/me"),
    retry: false,
    staleTime: 60_000,
  });
}

export function useLogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { email: string; password: string }) =>
      api<SessionOut>("/auth/login", { json: body }),
    onSuccess: (s) => {
      qc.clear();
      qc.setQueryData(keys.me, s.user);
    },
  });
}

export function useRegister() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { email: string; password: string; accept_privacy_notice: true }) =>
      api<SessionOut>("/auth/register", { json: body }),
    onSuccess: (s) => {
      qc.clear();
      qc.setQueryData(keys.me, s.user);
    },
  });
}

export function useLogout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<void>("/auth/logout", { method: "POST" }),
    onSettled: () => qc.clear(),
  });
}

/** The saved profile, or null when the user has not saved one yet (API returns 404). */
export function useProfile() {
  return useQuery({
    queryKey: keys.profile,
    queryFn: async () => {
      try {
        return await api<ProfileOut>("/profile");
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
  });
}

export function useFacts() {
  return useQuery({ queryKey: keys.facts, queryFn: () => api<ProfileFact[]>("/profile/facts") });
}

export function useSaveProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { expected_revision: number; profile: CandidateProfile }) =>
      api<ProfileOut>("/profile", { method: "PUT", json: body }),
    onSuccess: (p) => {
      qc.setQueryData(keys.profile, p);
      void qc.invalidateQueries({ queryKey: keys.facts });
      void qc.invalidateQueries({ queryKey: ["matches"] });
    },
  });
}

export function useDocuments() {
  return useQuery({ queryKey: keys.documents, queryFn: () => api<DocumentOut[]>("/documents") });
}

export function useUploadResume() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return api<UploadAccepted>("/documents/resume", { body: form });
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: keys.documents }),
  });
}

const PENDING = new Set(["queued", "running"]);

/** Polls every 2 s while the parse job is queued or running. */
export function useDraft(id: string) {
  return useQuery({
    queryKey: keys.draft(id),
    queryFn: () => api<DraftOut>(`/profile/drafts/${id}`),
    refetchInterval: (q) => (q.state.data && PENDING.has(q.state.data.status) ? 2000 : false),
  });
}

export function useConfirmDraft(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      expected_revision: number;
      profile: CandidateProfile;
      accept_unverified: UnverifiedValue[];
    }) => api<ProfileOut>(`/profile/drafts/${id}/confirm`, { json: body }),
    onSuccess: (p) => {
      qc.setQueryData(keys.profile, p);
      void qc.invalidateQueries({ queryKey: keys.facts });
      void qc.invalidateQueries({ queryKey: keys.draft(id) });
      void qc.invalidateQueries({ queryKey: ["matches"] });
    },
  });
}

// ---------- jobs (M3) ----------

export type JobFilters = {
  q?: string;
  location?: string;
  remote?: string[];
  employment?: string[];
  posted_within_days?: number;
  max_experience_years?: number;
  include_closed?: boolean;
  page?: number;
  page_size?: number;
};

export function toQuery(params: Record<string, unknown>): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "" || v === false) continue;
    if (Array.isArray(v)) v.forEach((item) => qs.append(k, String(item)));
    else qs.set(k, String(v));
  }
  const s = qs.toString();
  return s ? `?${s}` : "";
}

export function useJobs(filters: JobFilters) {
  return useQuery({
    queryKey: ["jobs", filters],
    queryFn: () => api<JobPage>(`/jobs${toQuery(filters)}`),
    placeholderData: keepPreviousData,
  });
}

export function useJob(id: string) {
  return useQuery({ queryKey: ["jobs", "detail", id], queryFn: () => api<JobDetail>(`/jobs/${id}`) });
}

export function useImportJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: JobImportRequest) => api<JobImportResult>("/jobs/import", { json: body }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["jobs"] }),
  });
}

// ---------- sources (M3) ----------

export function useSources() {
  return useQuery({
    queryKey: ["sources"],
    queryFn: () => api<SourceOut[]>("/sources"),
    // Refresh while any run is in flight so statuses update by themselves.
    refetchInterval: 5000,
  });
}

export function useConnectors() {
  return useQuery({ queryKey: ["connectors"], queryFn: () => api<ConnectorOut[]>("/connectors") });
}

export function useRuns() {
  return useQuery({
    queryKey: ["runs"],
    queryFn: () => api<RunOut[]>("/discovery/runs?limit=30"),
    refetchInterval: 5000,
  });
}

export function useCreateSource() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: SourceCreate) => api<SourceOut>("/sources", { json: body }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["sources"] }),
  });
}

export function useUpdateSource() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: SourceUpdate & { id: string }) =>
      api<SourceOut>(`/sources/${id}`, { method: "PATCH", json: body }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["sources"] }),
  });
}

export function useRunSource() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api<RunOut>(`/sources/${id}/runs`, { method: "POST" }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["runs"] });
      void qc.invalidateQueries({ queryKey: ["sources"] });
    },
  });
}

// ---------- matching (M4) ----------

/** The user's fit for one job. Computing it can take a few seconds, so it runs only when asked. */
export function useMatch(jobId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["matches", "job", jobId],
    queryFn: () => api<MatchOut>(`/jobs/${jobId}/match`),
    enabled,
    retry: false,
  });
}

/** Asks the AI to explain the score. The score itself does not change. */
export function useExplainMatch(jobId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<MatchOut>(`/jobs/${jobId}/match?explain=true`),
    onSuccess: (m) => qc.setQueryData(["matches", "job", jobId], m),
  });
}

/** Stored recommendations. Polls every 3 s while a refresh is queued or running. */
export function useRecommendations(params: { page: number; include_poor: boolean }) {
  return useQuery({
    queryKey: ["matches", "recommendations", params],
    queryFn: () => api<RecommendationPage>(`/recommendations${toQuery(params)}`),
    placeholderData: keepPreviousData,
    refetchInterval: (q) => (q.state.data && PENDING.has(q.state.data.refresh.status) ? 3000 : false),
  });
}

export function useRefreshRecommendations() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<RefreshStatus>("/recommendations/refresh", { method: "POST" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["matches"] }),
  });
}

/** Skills the user's best matches ask for; null when there is no profile yet (409). */
export function useGaps() {
  return useQuery({
    queryKey: ["matches", "gaps"],
    queryFn: async () => {
      try {
        return await api<GapsOut>("/profile/gaps");
      } catch (e) {
        if (e instanceof ApiError && e.status === 409) return null;
        throw e;
      }
    },
  });
}

// ---------- documents and questions (M5) ----------

const BUSY = new Set(["queued", "generating"]);

export function useGeneratedDocuments(jobId?: string) {
  return useQuery({
    queryKey: ["generated", "list", jobId ?? "all"],
    queryFn: () => api<GeneratedSummary[]>(`/generated-documents${jobId ? `?job_id=${jobId}` : ""}`),
    refetchInterval: (q) => (q.state.data?.some((d) => BUSY.has(d.status)) ? 3000 : false),
  });
}

/** One document; polls every 2 s while it is being written. */
export function useGeneratedDocument(id: string) {
  return useQuery({
    queryKey: ["generated", "doc", id],
    queryFn: () => api<GeneratedDetail>(`/generated-documents/${id}`),
    refetchInterval: (q) => (q.state.data && BUSY.has(q.state.data.status) ? 2000 : false),
  });
}

export function useGenerateDocument(jobId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (kind: DocumentKind) =>
      api<GeneratedSummary>(`/jobs/${jobId}/documents`, { json: { kind } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["generated", "list"] }),
  });
}

export function useApproveDocument(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<GeneratedDetail>(`/generated-documents/${id}/approve`, { method: "POST" }),
    onSuccess: (d) => {
      qc.setQueryData(["generated", "doc", id], d);
      void qc.invalidateQueries({ queryKey: ["generated", "list"] });
    },
  });
}

export function useDeleteDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api<void>(`/generated-documents/${id}`, { method: "DELETE" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["generated", "list"] }),
  });
}

export function useAnswerQuestion() {
  return useMutation({
    mutationFn: (body: { question: string; job_id?: string | null }) =>
      api<QuestionAnswer>("/questions/answer", { json: body }),
  });
}

export function useAnswers() {
  return useQuery({ queryKey: ["answers"], queryFn: () => api<AnswerOut[]>("/answers") });
}

export function useSaveAnswer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: AnswerIn & { id?: string }) =>
      id
        ? api<AnswerOut>(`/answers/${id}`, { method: "PUT", json: body })
        : api<AnswerOut>("/answers", { json: body }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["answers"] }),
  });
}

export function useDeleteAnswer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api<void>(`/answers/${id}`, { method: "DELETE" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["answers"] }),
  });
}
