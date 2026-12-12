"use client";

import { Download, LogOut, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { useDeleteAccount, useExportData, useMe, useSignOutEverywhere } from "@/lib/api/hooks";

export default function SettingsPage() {
  const me = useMe();
  const router = useRouter();
  const exportData = useExportData();
  const del = useDeleteAccount();
  const everywhere = useSignOutEverywhere();
  const [exportPw, setExportPw] = useState("");
  const [deletePw, setDeletePw] = useState("");
  const [typed, setTyped] = useState("");

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <header className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
        <p className="text-sm text-slate-500">Your account and your data.</p>
      </header>

      <Card>
        <CardHeader title="Account" />
        <CardBody className="space-y-3 text-sm">
          <p>
            Signed in as <span className="font-medium">{me.data?.email}</span>
          </p>
          <Button
            variant="secondary"
            size="sm"
            disabled={everywhere.isPending}
            onClick={() => everywhere.mutate(undefined, { onSuccess: () => router.replace("/login") })}
          >
            <LogOut className="h-4 w-4" /> Sign out everywhere
          </Button>
          <p className="text-xs text-slate-500">
            Ends every session of this account, on every device, this one included.
          </p>
          {everywhere.error ? <Alert tone="danger">{everywhere.error.message}</Alert> : null}
        </CardBody>
      </Card>

      <Card>
        <CardHeader
          title="Download all your data"
          description="A ZIP of JSON files: your profile, uploaded resumes, tailored documents, answers, applications (with what was filled and your notes), reminders and your audit log. Screenshots aren't included."
        />
        <CardBody>
          <form
            className="flex flex-wrap items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              exportData.mutate(exportPw, { onSuccess: () => setExportPw("") });
            }}
          >
            <Field label="Your password" htmlFor="export-password" className="min-w-56 flex-1">
              <Input
                id="export-password"
                type="password"
                autoComplete="current-password"
                value={exportPw}
                onChange={(e) => setExportPw(e.target.value)}
              />
            </Field>
            <Button type="submit" disabled={!exportPw || exportData.isPending}>
              <Download className="h-4 w-4" /> {exportData.isPending ? "Preparing…" : "Download"}
            </Button>
          </form>
          <p className="mt-2 text-xs text-slate-500">
            The file holds your personal data unencrypted. Keep it somewhere safe.
          </p>
          {exportData.error ? <Alert tone="danger">{exportData.error.message}</Alert> : null}
        </CardBody>
      </Card>

      <Card className="border-red-200">
        <CardHeader
          title="Delete your account"
          description="Deletes your account and everything in it: profile, uploaded files, documents, answers, applications, notes and reminders. This can't be undone."
        />
        <CardBody>
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              del.mutate(deletePw, { onSuccess: () => router.replace("/login") });
            }}
          >
            <Field label="Your password" htmlFor="delete-password">
              <Input
                id="delete-password"
                type="password"
                autoComplete="current-password"
                value={deletePw}
                onChange={(e) => setDeletePw(e.target.value)}
              />
            </Field>
            <Field label='Type "DELETE" to confirm' htmlFor="delete-confirm">
              <Input id="delete-confirm" value={typed} onChange={(e) => setTyped(e.target.value)} />
            </Field>
            <Button
              type="submit"
              className="bg-red-600 hover:bg-red-700"
              disabled={!deletePw || typed !== "DELETE" || del.isPending}
            >
              <Trash2 className="h-4 w-4" /> {del.isPending ? "Deleting…" : "Delete my account"}
            </Button>
          </form>
          <p className="mt-2 text-xs text-slate-500">
            The audit log is append-only, so its entries for your account stay; they hold your account&apos;s id and
            what was done, not your profile, answers or files.
          </p>
          {del.error ? <Alert tone="danger">{del.error.message}</Alert> : null}
        </CardBody>
      </Card>
    </div>
  );
}
