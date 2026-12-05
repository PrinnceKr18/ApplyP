"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Field, Input, Textarea } from "@/components/ui/input";
import { useImportJob } from "@/lib/api/hooks";
import { cn } from "@/lib/utils";

export default function ImportJobPage() {
  const router = useRouter();
  const imp = useImportJob();
  const [mode, setMode] = useState<"url" | "paste">("url");
  const [url, setUrl] = useState("");
  const [title, setTitle] = useState("");
  const [company, setCompany] = useState("");
  const [location, setLocation] = useState("");
  const [applyUrl, setApplyUrl] = useState("");
  const [description, setDescription] = useState("");

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const body =
      mode === "url"
        ? { url, location: "" }
        : { title, company, location, description, apply_url: applyUrl || null };
    imp.mutate(body, { onSuccess: (r) => router.push(`/jobs/${r.job.id}`) });
  }

  const tab = (m: "url" | "paste", label: string) => (
    <button
      type="button"
      onClick={() => { setMode(m); imp.reset(); }}
      className={cn(
        "rounded-md px-3 py-1.5 text-sm font-medium",
        mode === m ? "bg-brand-50 text-brand-700" : "text-slate-600 hover:bg-slate-100",
      )}
    >
      {label}
    </button>
  );

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <Link href="/jobs" className="text-sm text-brand-700 hover:underline">← Job Discovery</Link>
      <h1 className="text-2xl font-semibold tracking-tight">Import a job</h1>

      <Card>
        <CardHeader
          title="Add a job you found elsewhere"
          action={<div className="flex gap-1">{tab("url", "Job link")}{tab("paste", "Paste details")}</div>}
        />
        <CardBody>
          <form onSubmit={submit} className="space-y-4">
            {mode === "url" ? (
              <>
                <p className="text-sm text-slate-600">
                  Paste a link to a job on <b>Greenhouse</b>, <b>Lever</b> or <b>Ashby</b>. ApplyP reads it from that
                  board&apos;s public API.
                </p>
                <Field label="Job link">
                  <Input required type="url" placeholder="https://jobs.lever.co/company/…" value={url} onChange={(e) => setUrl(e.target.value)} />
                </Field>
                <Alert tone="info">
                  LinkedIn, Naukri, Indeed and similar sites don&apos;t allow automated access, so ApplyP never opens
                  their links. For those, choose <b>Paste details</b> and copy the description yourself.
                </Alert>
              </>
            ) : (
              <>
                <p className="text-sm text-slate-600">Jobs you paste are visible only to you.</p>
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Job title"><Input required maxLength={300} value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
                  <Field label="Company"><Input required maxLength={300} value={company} onChange={(e) => setCompany(e.target.value)} /></Field>
                  <Field label="Location"><Input maxLength={500} placeholder="e.g. Bengaluru / Remote" value={location} onChange={(e) => setLocation(e.target.value)} /></Field>
                  <Field label="Link to the posting (optional)"><Input type="url" value={applyUrl} onChange={(e) => setApplyUrl(e.target.value)} /></Field>
                </div>
                <Field label="Job description" hint="Paste the full description: responsibilities, requirements, eligibility.">
                  <Textarea required minLength={50} maxLength={50000} rows={12} value={description} onChange={(e) => setDescription(e.target.value)} />
                </Field>
              </>
            )}
            {imp.error ? <Alert tone="danger">{imp.error.message}</Alert> : null}
            <Button type="submit" disabled={imp.isPending}>{imp.isPending ? "Importing…" : "Import job"}</Button>
          </form>
        </CardBody>
      </Card>
    </div>
  );
}
