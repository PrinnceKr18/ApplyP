"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardBody } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { useLogin, useRegister } from "@/lib/api/hooks";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const login = useLogin();
  const register = useRegister();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [consent, setConsent] = useState(false);
  const isRegister = mode === "register";
  const m = isRegister ? register : login;

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const done = { onSuccess: () => router.replace("/dashboard") };
    if (isRegister) register.mutate({ email, password, accept_privacy_notice: true }, done);
    else login.mutate({ email, password }, done);
  }

  return (
    <Card>
      <CardBody className="space-y-4 py-6">
        <h1 className="text-lg font-semibold">{isRegister ? "Create your account" : "Sign in"}</h1>
        <form onSubmit={submit} className="space-y-4">
          <Field label="Email">
            <Input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </Field>
          <Field label="Password" hint={isRegister ? "At least 10 characters." : undefined}>
            <Input
              type="password"
              autoComplete={isRegister ? "new-password" : "current-password"}
              required
              minLength={isRegister ? 10 : 1}
              maxLength={128}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </Field>
          {isRegister ? (
            <label className="flex items-start gap-2 text-sm text-slate-700">
              <input
                type="checkbox"
                className="mt-1"
                required
                checked={consent}
                onChange={(e) => setConsent(e.target.checked)}
              />
              <span>
                I agree that ApplyP stores and processes my resume and profile to help me apply for jobs.
                Personal details are encrypted, nothing is submitted without my approval, and I can
                delete my data.
              </span>
            </label>
          ) : null}
          {m.error ? <Alert tone="danger">{m.error.message}</Alert> : null}
          <Button type="submit" className="w-full" disabled={m.isPending || (isRegister && !consent)}>
            {m.isPending ? "Please wait…" : isRegister ? "Create account" : "Sign in"}
          </Button>
        </form>
        <p className="text-center text-sm text-slate-600">
          {isRegister ? "Already have an account? " : "New to ApplyP? "}
          <Link className="font-medium text-brand-700 hover:underline" href={isRegister ? "/login" : "/register"}>
            {isRegister ? "Sign in" : "Create an account"}
          </Link>
        </p>
      </CardBody>
    </Card>
  );
}
