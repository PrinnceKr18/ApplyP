"use client";

import { Upload } from "lucide-react";
import { useRouter } from "next/navigation";
import { useRef } from "react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useUploadResume } from "@/lib/api/hooks";

const MAX_MB = 5;

export function ResumeUpload() {
  const router = useRouter();
  const input = useRef<HTMLInputElement>(null);
  const upload = useUploadResume();

  function onFile(file: File | undefined) {
    if (!file) return;
    upload.mutate(file, { onSuccess: (r) => router.push(`/profile/drafts/${r.draft_id}`) });
    if (input.current) input.current.value = "";
  }

  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600">
        Upload a PDF or Word (.docx) resume, up to {MAX_MB} MB. ApplyP reads it and shows you a draft
        profile. Nothing is saved until you review and confirm it, and anything the AI wrote that is not in
        your resume is flagged.
      </p>
      <input
        ref={input}
        type="file"
        accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        className="hidden"
        onChange={(e) => onFile(e.target.files?.[0])}
      />
      <Button onClick={() => input.current?.click()} disabled={upload.isPending}>
        <Upload className="h-4 w-4" aria-hidden />
        {upload.isPending ? "Uploading…" : "Upload resume"}
      </Button>
      {upload.error ? <Alert tone="danger">{upload.error.message}</Alert> : null}
    </div>
  );
}
