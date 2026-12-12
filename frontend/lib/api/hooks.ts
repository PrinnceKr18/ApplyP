"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { api, ApiError, download } from "./client";
import type {
  AgentEvent,
  Analytics,
  AuditPage,
  ChainReport,
  Note,
  Reminder,
  TimelineItem,
  TrackedState,
  TrackerRow,
  AnswerIn,
  ApplicationDetail,
  ApplicationSummary,
  FieldAnswer,
  MockJob,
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

// ---------- applications and the browser agent (M6) ----------

const AGENT_BUSY = new Set(["filling", "waiting_human", "approved", "submitting"]);

export function useMockJobs() {
  return useQuery({ queryKey: ["applications", "mocks"], queryFn: () => api<MockJob[]>("/applications/mock-jobs") });
}

export function useApplications() {
  return useQuery({
    queryKey: ["applications", "list"],
    queryFn: () => api<ApplicationSummary[]>("/applications"),
    refetchInterval: (q) => (q.state.data?.some((a) => AGENT_BUSY.has(a.state)) ? 5000 : false),
  });
}

/** One application. The activity stream refreshes it on every state change; the slow poll
 * is only a fallback if the stream drops. */
export function useApplication(id: string) {
  return useQuery({
    queryKey: ["applications", "one", id],
    queryFn: () => api<ApplicationDetail>(`/applications/${id}`),
    refetchInterval: (q) => (q.state.data && AGENT_BUSY.has(q.state.data.state) ? 10_000 : false),
  });
}

function useApplicationMutation<V>(fn: (v: V) => Promise<ApplicationDetail>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (d) => {
      qc.setQueryData(["applications", "one", d.id], d);
      void qc.invalidateQueries({ queryKey: ["applications", "list"] });
    },
  });
}

export function usePractice() {
  return useApplicationMutation((mock_id: string) =>
    api<ApplicationDetail>("/applications/practice", { json: { mock_id } }),
  );
}

export function useCreateApplication() {
  return useApplicationMutation((job_id: string) => api<ApplicationDetail>("/applications", { json: { job_id } }));
}

export function useFill(id: string) {
  return useApplicationMutation(() => api<ApplicationDetail>(`/applications/${id}/fill`, { method: "POST" }));
}

export function useResumeAgent(id: string) {
  return useApplicationMutation(() => api<ApplicationDetail>(`/applications/${id}/resume`, { method: "POST" }));
}

export function useCancelAgent(id: string) {
  return useApplicationMutation(() => api<ApplicationDetail>(`/applications/${id}/cancel`, { method: "POST" }));
}

/** Approve the reviewed form (bound to its fingerprint) for one submission. */
export function useApprove(id: string) {
  return useApplicationMutation((payload_hash: string) =>
    api<ApplicationDetail>(`/applications/${id}/approve`, { json: { payload_hash, confirm: true } }),
  );
}

export function useReject(id: string) {
  return useApplicationMutation(() => api<ApplicationDetail>(`/applications/${id}/reject`, { method: "POST" }));
}

export function useAnswerFields(id: string) {
  return useApplicationMutation((answers: FieldAnswer[]) =>
    api<ApplicationDetail>(`/applications/${id}/answers`, { json: { answers, resume: true } }),
  );
}

export function useDeleteApplication() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api<void>(`/applications/${id}`, { method: "DELETE" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["applications", "list"] }),
  });
}

/** The agent's activity, live: loads what happened so far, then follows the server-sent
 * event stream (reconnecting from the last line seen). */
export function useActivity(id: string) {
  const qc = useQueryClient();
  const [events, setEvents] = useState<AgentEvent[]>([]);
  useEffect(() => {
    let closed = false;
    let source: EventSource | null = null;
    let last = 0;
    setEvents([]);
    const add = (e: AgentEvent) => {
      if (e.seq <= last) return;
      last = e.seq;
      setEvents((prev) => [...prev, e]);
    };
    const connect = () => {
      if (closed) return;
      source = new EventSource(`/api/v1/applications/${id}/events/stream?after=${last}`);
      source.addEventListener("activity", (m) => add(JSON.parse((m as MessageEvent<string>).data) as AgentEvent));
      source.addEventListener("state", () => void qc.invalidateQueries({ queryKey: ["applications", "one", id] }));
      source.onerror = () => {
        source?.close();
        if (!closed) setTimeout(connect, 3000);
      };
    };
    api<AgentEvent[]>(`/applications/${id}/events`)
      .then((initial) => initial.forEach(add))
      .catch(() => undefined)
      .finally(connect);
    return () => {
      closed = true;
      source?.close();
    };
  }, [id, qc]);
  return events;
}

// ---------- tracking, privacy and audit (M8) ----------

export type TrackerFilter = { states?: string[]; q?: string; sent?: boolean };

function trackerQuery(f: TrackerFilter): string {
  const p = new URLSearchParams();
  for (const s of f.states ?? []) p.append("state", s);
  if (f.q?.trim()) p.set("q", f.q.trim());
  if (f.sent) p.set("sent", "true");
  const qs = p.toString();
  return qs ? `?${qs}` : "";
}

export function useTracker(f: TrackerFilter) {
  return useQuery({
    queryKey: ["tracker", "rows", f],
    queryFn: () => api<TrackerRow[]>(`/tracker${trackerQuery(f)}`),
    placeholderData: keepPreviousData,
  });
}

export function useAnalytics() {
  return useQuery({ queryKey: ["tracker", "analytics"], queryFn: () => api<Analytics>("/tracker/analytics") });
}

export function useExportCsv() {
  return useMutation({ mutationFn: (f: TrackerFilter) => download(`/tracker/export.csv${trackerQuery(f)}`) });
}

/** After a tracking change: the application, its timeline, the tracker and the dashboard. */
function useTrackingMutation<V, R>(appId: string | null, fn: (v: V) => Promise<R>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["tracker"] });
      void qc.invalidateQueries({ queryKey: ["reminders"] });
      void qc.invalidateQueries({ queryKey: ["applications"] });
      if (appId) void qc.invalidateQueries({ queryKey: ["timeline", appId] });
    },
  });
}

export function useSetStatus(appId: string) {
  return useTrackingMutation(appId, (v: { state: TrackedState; note?: string }) =>
    api<ApplicationDetail>(`/applications/${appId}/status`, { json: v }),
  );
}

export function useMarkApplied() {
  return useTrackingMutation(null, (v: { job_id: string; applied_at?: string }) =>
    api<ApplicationDetail>("/applications/mark-applied", { json: v }),
  );
}

export function useTimeline(appId: string) {
  return useQuery({
    queryKey: ["timeline", appId],
    queryFn: () => api<TimelineItem[]>(`/applications/${appId}/timeline`),
  });
}

export function useNotes(appId: string) {
  return useQuery({ queryKey: ["timeline", appId, "notes"], queryFn: () => api<Note[]>(`/applications/${appId}/notes`) });
}

export function useAddNote(appId: string) {
  return useTrackingMutation(appId, (body: string) => api<Note>(`/applications/${appId}/notes`, { json: { body } }));
}

export function useDeleteNote(appId: string) {
  return useTrackingMutation(appId, (id: string) => api<void>(`/notes/${id}`, { method: "DELETE" }));
}

export function useReminders(opts: { appId?: string; withinDays?: number } = {}) {
  return useQuery({
    queryKey: ["reminders", opts],
    queryFn: () =>
      api<Reminder[]>(
        opts.appId
          ? `/applications/${opts.appId}/reminders`
          : `/reminders${opts.withinDays !== undefined ? `?within_days=${opts.withinDays}` : ""}`,
      ),
  });
}

export function useAddReminder(appId: string) {
  return useTrackingMutation(appId, (v: { title: string; due_at: string }) =>
    api<Reminder>(`/applications/${appId}/reminders`, { json: v }),
  );
}

export function useReminderDone(appId: string | null) {
  return useTrackingMutation(appId, ({ id, done }: { id: string; done: boolean }) =>
    api<void>(`/reminders/${id}`, { method: "PATCH", json: { done } }),
  );
}

export function useDeleteReminder(appId: string | null) {
  return useTrackingMutation(appId, (id: string) => api<void>(`/reminders/${id}`, { method: "DELETE" }));
}

export function useAudit(before: number | null) {
  return useQuery({
    queryKey: ["audit", before],
    queryFn: () => api<AuditPage>(`/audit?limit=50${before ? `&before=${before}` : ""}`),
    placeholderData: keepPreviousData,
  });
}

export function useVerifyAudit() {
  return useMutation({ mutationFn: () => api<ChainReport>("/audit/verify", { method: "POST" }) });
}

export function useExportData() {
  return useMutation({ mutationFn: (password: string) => download("/me/export", { json: { password } }) });
}

/** Ends the session(s); the caller then sends the browser to the sign-in page. */
export function useDeleteAccount() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (password: string) => api<void>("/me/delete", { json: { password, confirm: "DELETE" } }),
    onSuccess: () => qc.clear(),
  });
}

export function useSignOutEverywhere() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<void>("/me/sign-out-everywhere", { method: "POST" }),
    onSuccess: () => qc.clear(),
  });
}
