"use client";

import { Lock, Pencil, Save, Sparkles, Trash2 } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Field, Textarea } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { useAnswerQuestion, useAnswers, useDeleteAnswer, useSaveAnswer } from "@/lib/api/hooks";
import type { AnswerOut, QuestionCategory } from "@/lib/api/types";
import { timeAgo } from "@/lib/format";

const CATEGORY: Record<QuestionCategory, string> = {
  salary: "Salary",
  notice_availability: "Notice & availability",
  work_authorization: "Work authorization",
  demographic: "Personal / demographic",
  legal_consent: "Legal & consent",
  motivation: "Motivation",
  project_experience: "Projects & experience",
  suitability: "Why you",
  other: "Other",
};

function SensitiveBadge() {
  return (
    <Badge tone="warning" title="ApplyP never drafts these. Only your own saved answer is used.">
      <Lock className="mr-1 h-3 w-3" aria-hidden /> Only you answer
    </Badge>
  );
}

function Ask({ jobId }: { jobId: string | null }) {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const ask = useAnswerQuestion();
  const save = useSaveAnswer();
  const r = ask.data;

  return (
    <Card>
      <CardHeader
        title="Answer a form question"
        description={
          jobId
            ? "Paste a question from this job's application form."
            : "Paste a question from an application form. Answers about projects and motivation are drafted from your profile; salary, notice period, visa, personal and legal questions are left to you."
        }
      />
      <CardBody className="space-y-4">
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            save.reset();
            ask.mutate(
              { question, job_id: jobId },
              { onSuccess: (a) => setAnswer(a.answer ?? "") },
            );
          }}
        >
          <Field label="Question">
            <Textarea value={question} onChange={(e) => setQuestion(e.target.value)} rows={2} required minLength={3} maxLength={1000} />
          </Field>
          <Button type="submit" disabled={ask.isPending || question.trim().length < 3}>
            <Sparkles className="h-4 w-4" /> {ask.isPending ? "Thinking…" : "Suggest an answer"}
          </Button>
        </form>
        {ask.isError ? <Alert tone="danger">{ask.error.message}</Alert> : null}
        {r ? (
          <div className="space-y-3 rounded-md border border-slate-200 p-3">
            <div className="flex flex-wrap items-center gap-2">
              <Badge>{CATEGORY[r.category]}</Badge>
              {r.sensitive ? <SensitiveBadge /> : null}
              {r.source === "answer_bank" ? <Badge tone="success">From your answer bank</Badge> : null}
              {r.source === "ai" ? <Badge tone="info">Drafted, fact-checked</Badge> : null}
            </div>
            <Alert tone={r.status === "needs_you" ? "warning" : "info"}>{r.note}</Alert>
            {r.sentences.length ? (
              <ul className="space-y-1 text-xs text-slate-600">
                {r.sentences.map((s, i) => (
                  <li key={i}>
                    <span className="text-slate-800">{s.text}</span>{" "}
                    <span className="text-slate-500">
                      ← {[...s.facts.map((f) => f.text), ...(s.job_quote ? [`job: “${s.job_quote}”`] : [])].join(" · ")}
                    </span>
                  </li>
                ))}
              </ul>
            ) : null}
            <Field label="Your answer" hint="Edit it, then save it to reuse next time. Saved answers are encrypted.">
              <Textarea value={answer} onChange={(e) => setAnswer(e.target.value)} rows={4} maxLength={4000} />
            </Field>
            <Button
              variant="secondary"
              disabled={save.isPending || !answer.trim()}
              onClick={() => save.mutate({ question, answer, category: r.category })}
            >
              <Save className="h-4 w-4" /> Save to answer bank
            </Button>
            {save.isSuccess ? <Alert tone="success">Saved.</Alert> : null}
            {save.isError ? <Alert tone="danger">{save.error.message}</Alert> : null}
          </div>
        ) : null}
      </CardBody>
    </Card>
  );
}

function BankEntry({ entry }: { entry: AnswerOut }) {
  const [editing, setEditing] = useState(false);
  const [answer, setAnswer] = useState(entry.answer);
  const save = useSaveAnswer();
  const del = useDeleteAnswer();
  return (
    <li className="space-y-2 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1 space-y-1">
          <p className="font-medium text-slate-900">{entry.question}</p>
          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
            <Badge>{CATEGORY[entry.category]}</Badge>
            {entry.is_sensitive ? <SensitiveBadge /> : null}
            <span>updated {timeAgo(entry.updated_at)}</span>
          </div>
        </div>
        <div className="flex gap-1">
          <Button variant="ghost" size="icon" aria-label="Edit" title="Edit" onClick={() => setEditing((e) => !e)}>
            <Pencil className="h-4 w-4" />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            aria-label="Delete"
            title="Delete"
            disabled={del.isPending}
            onClick={() => {
              if (confirm("Delete this saved answer?")) del.mutate(entry.id);
            }}
          >
            <Trash2 className="h-4 w-4" />
          </Button>
        </div>
      </div>
      {editing ? (
        <div className="space-y-2">
          <Textarea value={answer} onChange={(e) => setAnswer(e.target.value)} rows={3} maxLength={4000} />
          <Button
            size="sm"
            disabled={save.isPending || !answer.trim()}
            onClick={() =>
              save.mutate(
                { id: entry.id, question: entry.question, answer, category: entry.category },
                { onSuccess: () => setEditing(false) },
              )
            }
          >
            Save
          </Button>
          {save.isError ? <Alert tone="danger">{save.error.message}</Alert> : null}
        </div>
      ) : (
        <p className="whitespace-pre-line text-sm text-slate-700">{entry.answer}</p>
      )}
    </li>
  );
}

function AnswersInner() {
  const jobId = useSearchParams().get("job");
  const answers = useAnswers();
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <header className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">Answer Bank</h1>
        <p className="text-sm text-slate-500">
          Your answers to application-form questions, encrypted and reused when the same question comes up again. You
          still approve every answer for each application.
        </p>
      </header>
      <Ask jobId={jobId} />
      <Card>
        <CardHeader title="Saved answers" />
        <CardBody>
          {answers.isPending ? <Spinner /> : null}
          {answers.isError ? <Alert tone="danger">{answers.error.message}</Alert> : null}
          {answers.data?.length === 0 ? (
            <p className="text-sm text-slate-500">
              None yet. Good ones to save first: your notice period, expected CTC, and whether you need visa
              sponsorship.
            </p>
          ) : null}
          <ul className="divide-y divide-slate-100">
            {answers.data?.map((a) => <BankEntry key={a.id} entry={a} />)}
          </ul>
        </CardBody>
      </Card>
    </div>
  );
}

export default function AnswersPage() {
  return (
    <Suspense fallback={<Spinner />}>
      <AnswersInner />
    </Suspense>
  );
}
