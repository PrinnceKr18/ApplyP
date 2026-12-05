"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { cleanProfile, ProfileEditor } from "@/components/profile-editor";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api/client";
import { useConfirmDraft, useDraft, useProfile } from "@/lib/api/hooks";
import type { CandidateProfile, UnverifiedValue } from "@/lib/api/types";

const key = (u: UnverifiedValue) => `${u.path}\u0000${u.value}`;

function unverifiedFrom(err: unknown): UnverifiedValue[] | null {
  if (!(err instanceof ApiError) || err.status !== 422) return null;
  const d = err.detail as { unverified?: UnverifiedValue[] } | null;
  return Array.isArray(d?.unverified) ? d.unverified : null;
}

export default function DraftReviewPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const draft = useDraft(id);
  const saved = useProfile();
  const confirm = useConfirmDraft(id);

  const [profile, setProfile] = useState<CandidateProfile | null>(null);
  const [issues, setIssues] = useState<UnverifiedValue[]>([]);
  const [accepted, setAccepted] = useState<Set<string>>(new Set());

  useEffect(() => {
    if (draft.data?.status === "ready" && draft.data.profile && profile === null) {
      setProfile(draft.data.profile);
      setIssues(draft.data.unverified ?? []);
    }
  }, [draft.data, profile]);

  if (draft.isPending) return <Spinner />;
  if (draft.isError) return <Alert tone="danger" title="Could not load this draft">{draft.error.message}</Alert>;

  const d = draft.data;
  const header = (
    <header className="space-y-1">
      <Link href="/profile" className="text-sm text-brand-700 hover:underline">← My Profile</Link>
      <h1 className="text-2xl font-semibold tracking-tight">Review resume import</h1>
      {d.provider ? <p className="text-xs text-slate-500">Read by {d.provider} · {d.model}</p> : null}
    </header>
  );

  if (d.status === "queued" || d.status === "running") {
    return (
      <div className="mx-auto max-w-4xl space-y-6">
        {header}
        <Card><CardBody><Spinner label={d.status === "queued" ? "Waiting to read your resume…" : "Reading your resume…"} /></CardBody></Card>
      </div>
    );
  }
  if (d.status === "failed") {
    return (
      <div className="mx-auto max-w-4xl space-y-6">
        {header}
        <Alert tone="danger" title="We couldn't read this resume">{d.error ?? "Unknown error"}</Alert>
        <Link href="/profile"><Button variant="secondary">Back to profile</Button></Link>
      </div>
    );
  }
  if (d.status === "confirmed" && !confirm.isSuccess) {
    return (
      <div className="mx-auto max-w-4xl space-y-6">
        {header}
        <Alert tone="info">This draft has already been saved to your profile.</Alert>
        <Link href="/profile"><Button variant="secondary">Go to profile</Button></Link>
      </div>
    );
  }
  if (!profile || saved.isPending) return <Spinner />;

  const notYetAccepted = issues.filter((u) => !accepted.has(key(u)));
  const err = confirm.error;
  const conflict = err instanceof ApiError && err.status === 409;

  function onConfirm() {
    if (!profile) return;
    confirm.mutate(
      {
        expected_revision: saved.data?.revision ?? 0,
        profile: cleanProfile(profile),
        accept_unverified: issues.filter((u) => accepted.has(key(u))),
      },
      {
        onSuccess: () => router.push("/profile"),
        onError: (e) => {
          // The server re-checks the edited profile; show exactly what it still flags.
          const fresh = unverifiedFrom(e);
          if (fresh) setIssues(fresh);
        },
      },
    );
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      {header}

      {saved.data ? (
        <Alert tone="warning" title="Confirming replaces your saved profile">
          Your job preferences are kept. Everything else is replaced by what you confirm here.
        </Alert>
      ) : null}

      {(d.notes ?? []).map((n) => <Alert key={n} tone="info">{n}</Alert>)}

      <Card>
        <CardHeader
          title="Values not found in your resume"
          description="The AI may have rephrased or invented these. Fix or delete them below, or tick a box to confirm the value is true."
          action={issues.length ? <Badge tone="warning">{notYetAccepted.length} to resolve</Badge> : <Badge tone="success">All verified</Badge>}
        />
        <CardBody>
          {issues.length === 0 ? (
            <p className="text-sm text-slate-600">Every value in this draft was found in your resume.</p>
          ) : (
            <ul className="space-y-3">
              {issues.map((u) => (
                <li key={key(u)} className="rounded-md border border-amber-200 bg-amber-50/50 p-3">
                  <label className="flex items-start gap-3 text-sm">
                    <input
                      type="checkbox"
                      className="mt-1"
                      checked={accepted.has(key(u))}
                      onChange={(e) => {
                        const next = new Set(accepted);
                        if (e.target.checked) next.add(key(u));
                        else next.delete(key(u));
                        setAccepted(next);
                      }}
                    />
                    <span className="min-w-0">
                      <span className="block font-medium text-slate-900">“{u.value}”</span>
                      <span className="block text-xs text-slate-500">{u.path} · {u.reason}</span>
                      <span className="mt-1 block text-xs text-slate-700">This is true and I can back it up.</span>
                    </span>
                  </label>
                </li>
              ))}
            </ul>
          )}
        </CardBody>
      </Card>

      <ProfileEditor value={profile} onChange={setProfile} flagged={notYetAccepted.map((u) => u.path)} showPreferences={false} />

      <div className="sticky bottom-0 -mx-2 space-y-3 border-t border-slate-200 bg-slate-50/95 px-2 py-4 backdrop-blur">
        {conflict ? (
          <Alert tone="warning" title="Can't save this draft">
            {err.message}
            <div className="mt-2">
              <Button size="sm" variant="secondary" onClick={() => { confirm.reset(); void saved.refetch(); void draft.refetch(); }}>
                Reload and try again
              </Button>
            </div>
          </Alert>
        ) : err ? (
          <Alert tone="danger" title="Not saved">{err.message}</Alert>
        ) : null}
        <div className="flex items-center gap-3">
          <Button onClick={onConfirm} disabled={confirm.isPending}>
            {confirm.isPending ? "Saving…" : "Confirm and save to profile"}
          </Button>
          {notYetAccepted.length ? (
            <span className="text-sm text-amber-800">{notYetAccepted.length} flagged value(s) still need fixing or confirming.</span>
          ) : null}
        </div>
      </div>
    </div>
  );
}
