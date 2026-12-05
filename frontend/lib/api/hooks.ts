"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "./client";
import type {
  CandidateProfile,
  DocumentOut,
  DraftOut,
  ProfileFact,
  ProfileOut,
  SessionOut,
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
    },
  });
}
