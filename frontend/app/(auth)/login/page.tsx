import { AuthForm } from "@/components/auth-form";

export const metadata = { title: "Sign in · ApplyP" };

export default function LoginPage() {
  return <AuthForm mode="login" />;
}
