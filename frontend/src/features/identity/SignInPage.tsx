import { useMutation } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";

import { signIn } from "./api";
import { ProblemNotice } from "./ProblemNotice";
import { useResetWorkspaceCache, useSession } from "./session";

export function SignInPage() {
  const session = useSession();
  const resetCache = useResetWorkspaceCache();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const returnTo = (location.state as { from?: string } | null)?.from ?? "/";

  const mutation = useMutation({
    mutationFn: () => signIn(email, password),
    onSuccess: (me) => {
      setPassword("");
      resetCache(me);
      navigate(returnTo, { replace: true });
    },
  });

  if (session.data) {
    return <Navigate to={returnTo} replace />;
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    mutation.mutate();
  }

  return (
    <main className="workspace auth-page">
      <section className="status-panel" aria-labelledby="sign-in-heading">
        <p className="eyebrow">ResearchMAP</p>
        <h1 id="sign-in-heading">Sign in</h1>
        <p className="lede">
          Use the account provided by your institution&apos;s ResearchMAP
          administrator.
        </p>
        <form className="form" onSubmit={submit}>
          <label>
            Email
            <input
              type="email"
              name="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </label>
          <label>
            Password
            <input
              type="password"
              name="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </label>
          <ProblemNotice
            error={mutation.error}
            fallback="Sign-in failed. Try again."
          />
          <button type="submit" disabled={mutation.isPending}>
            {mutation.isPending ? "Signing in…" : "Sign in"}
          </button>
        </form>
      </section>
    </main>
  );
}
