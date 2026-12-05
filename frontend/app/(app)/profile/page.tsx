"use client";

import { useEffect, useState } from "react";

import { cleanProfile, ProfileEditor } from "@/components/profile-editor";
import { ResumeUpload } from "@/components/resume-upload";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api/client";
import { useProfile, useSaveProfile } from "@/lib/api/hooks";
import { type CandidateProfile, emptyProfile } from "@/lib/api/types";

export default function ProfilePage() {
  const saved = useProfile();
  const save = useSaveProfile();
  const [draft, setDraft] = useState<CandidateProfile | null>(null);
  const [savedAt, setSavedAt] = useState<number | null>(null);

  // Start editing from the saved profile, or from the defaults for a new user.
  useEffect(() => {
    if (saved.isSuccess && draft === null) setDraft(saved.data?.profile ?? emptyProfile());
  }, [saved.isSuccess, saved.data, draft]);

  if (saved.isPending || (saved.isSuccess && draft === null)) return <Spinner />;
  if (saved.isError) return <Alert tone="danger" title="Could not load your profile">{saved.error.message}</Alert>;

  const revision = saved.data?.revision ?? 0;
  const conflict = save.error instanceof ApiError && save.error.status === 409;

  function onSave() {
    if (!draft) return;
    setSavedAt(null);
    save.mutate(
      { expected_revision: revision, profile: cleanProfile(draft) },
      {
        onSuccess: (p) => {
          setDraft(p.profile); // server-assigned item ids
          setSavedAt(Date.now());
        },
      },
    );
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <header className="flex items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">My Profile</h1>
          <p className="text-sm text-slate-500">
            {saved.data ? `Saved revision ${revision}` : "Not saved yet"}
          </p>
        </div>
      </header>

      <Card>
        <CardHeader title="Import from resume" />
        <CardBody>
          <ResumeUpload />
        </CardBody>
      </Card>

      {draft ? <ProfileEditor value={draft} onChange={setDraft} /> : null}

      <div className="sticky bottom-0 -mx-2 space-y-3 border-t border-slate-200 bg-slate-50/95 px-2 py-4 backdrop-blur">
        {conflict ? (
          <Alert tone="warning" title="Your profile changed in another tab or device">
            {save.error?.message}
            <div className="mt-2">
              <Button
                size="sm"
                variant="secondary"
                onClick={() => {
                  save.reset();
                  setDraft(null);
                  void saved.refetch();
                }}
              >
                Discard my edits and reload
              </Button>
            </div>
          </Alert>
        ) : save.error ? (
          <Alert tone="danger" title="Could not save">{save.error.message}</Alert>
        ) : savedAt ? (
          <Alert tone="success">Profile saved.</Alert>
        ) : null}
        <Button onClick={onSave} disabled={save.isPending}>
          {save.isPending ? "Saving…" : "Save profile"}
        </Button>
      </div>
    </div>
  );
}
