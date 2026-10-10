import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";

import { Button } from "../../ui/Button";
import { Disclosure } from "../../ui/Disclosure";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field, PasswordInput } from "../../ui/Field";
import {
  applyServerErrors,
  type FormField,
  formLevelError,
  summaryItems,
} from "../../ui/forms";
import { Icon } from "../../ui/Icon";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { ProblemNotice, Skeleton } from "../../ui/States";
import { getSignInOptions, type Me, signIn } from "./api";
import { AuthLayout } from "./AuthLayout";
import { EmailCodeSignIn } from "./EmailCodeSignIn";
import { signInSchema } from "./schemas";
import { useResetWorkspaceCache, useSession } from "./session";

type SignInValues = { email: string; password: string };

const FIELDS: readonly FormField<SignInValues>[] = [
  { name: "email", id: "sign-in-email", label: "Email" },
  { name: "password", id: "sign-in-password", label: "Password" },
];

/** Actions written to the append-only audit log (see docs/api/identity-and-authorization.md). */
const RECORDED = [
  "Sign-ins and sign-outs",
  "Switching between your roles",
  "Every saved revision of a proposal",
  "Changes made by administrators",
];

function AboutYourAccount() {
  return (
    <div className="auth__aside">
      <Disclosure summary="What ResearchMAP records">
        <p className="muted">
          So that every decision can be traced, these actions are written to an
          audit log that cannot be edited:
        </p>
        <ul className="checklist">
          {RECORDED.map((item) => (
            <li key={item}>
              <Icon name="check" size={18} />
              {item}
            </li>
          ))}
        </ul>
      </Disclosure>
      <section className="auth__privacy" aria-labelledby="privacy-heading">
        <h2 id="privacy-heading" className="disclosure__title">
          Your privacy
        </h2>
        <p className="muted">
          Drafts stay private to you until you submit them. You are signed out
          after 30 minutes without activity.
        </p>
      </section>
    </div>
  );
}

type Method = "email" | "password";

export function SignInPage() {
  const session = useSession();
  const resetCache = useResetWorkspaceCache();
  const navigate = useNavigate();
  const location = useLocation();
  const returnTo =
    (location.state as { from?: string } | null)?.from ?? "/workspace";
  // RM-094: university-email sign-in comes first whenever it is switched on.
  const options = useQuery({
    queryKey: ["identity", "sign-in-options"],
    queryFn: ({ signal }) => getSignInOptions(signal),
    retry: false,
    staleTime: 300_000,
  });
  const emailEnabled = options.data?.email_code_enabled ?? false;
  const [chosen, setChosen] = useState<Method | null>(null);
  const method: Method = chosen ?? (emailEnabled ? "email" : "password");
  const signedIn = (me: Me) => {
    resetCache(me);
    navigate(returnTo, { replace: true });
  };

  if (session.data) {
    return <Navigate to={returnTo} replace />;
  }

  return (
    <AuthLayout aside={<AboutYourAccount />}>
      <section className="auth__card" aria-labelledby="sign-in-heading">
        <div className="auth__intro">
          <h1 id="sign-in-heading" className="auth__title">
            Sign in
          </h1>
          <p className="auth__lede">
            {method === "email"
              ? "Students and staff: sign in with your university email and the personal code we email you."
              : "Use the account your ResearchMAP administrator created for you."}
          </p>
        </div>
        {options.isError ? (
          // A failed check must not look like "university sign-in is off": people
          // with university-email accounts have no password to fall back on.
          <ProblemNotice
            error={options.error}
            fallback="Try again in a moment. Password accounts can still sign in below."
            title="University-email sign-in isn't available right now"
            onRetry={() => void options.refetch()}
          />
        ) : null}
        {emailEnabled ? (
          <SegmentedControl<Method>
            label="Sign-in method"
            value={method}
            options={[
              { value: "email", label: "University email" },
              { value: "password", label: "Password" },
            ]}
            onValueChange={setChosen}
          />
        ) : null}
        {options.isPending ? (
          <Skeleton label="Loading sign-in options…" rows={2} />
        ) : method === "email" ? (
          <EmailCodeSignIn
            domains={options.data?.email_code_domains ?? []}
            onSignedIn={signedIn}
          />
        ) : (
          <PasswordSignIn
            onSignedIn={signedIn}
            resetEnabled={options.data?.password_reset_enabled ?? false}
          />
        )}
      </section>
    </AuthLayout>
  );
}

function PasswordSignIn({
  onSignedIn,
  resetEnabled,
}: {
  onSignedIn: (me: Me) => void;
  /** RM-104: whether a reset link can be emailed. */
  resetEnabled: boolean;
}) {
  const [summaryFocus, setSummaryFocus] = useState(0);
  const form = useForm({
    // The error summary takes focus instead of the first invalid field.
    shouldFocusError: false,
    resolver: zodResolver(signInSchema),
    defaultValues: { email: "", password: "" },
  });

  const mutation = useMutation({
    mutationFn: (values: SignInValues) => signIn(values.email, values.password),
    onSuccess: (me) => {
      form.resetField("password");
      onSignedIn(me);
    },
    onError: (error) => {
      if (applyServerErrors(error, form.setError, FIELDS)) {
        setSummaryFocus((count) => count + 1);
      }
    },
  });

  const errors = form.formState.errors;
  const submit = form.handleSubmit(
    (values) => mutation.mutate(values),
    () => setSummaryFocus((count) => count + 1),
  );

  return (
    <>
      <form className="form" noValidate onSubmit={submit}>
        <ErrorSummary
          action="signing in"
          items={summaryItems(errors, FIELDS)}
          focusKey={summaryFocus}
        />
        <ProblemNotice
          error={formLevelError(mutation.error)}
          fallback="Sign-in failed. Try again."
        />
        <Field id="sign-in-email" label="Email" error={errors.email?.message}>
          <input
            className="input"
            type="email"
            autoComplete="username"
            {...form.register("email")}
          />
        </Field>
        <Field
          id="sign-in-password"
          label="Password"
          error={errors.password?.message}
        >
          <PasswordInput
            autoComplete="current-password"
            {...form.register("password")}
          />
        </Field>
        <Button
          type="submit"
          variant="primary"
          size="lg"
          disabled={mutation.isPending}
        >
          {mutation.isPending ? "Signing in…" : "Sign in"}
        </Button>
      </form>
      <p className="auth__note">
        {resetEnabled ? (
          <Link to="/forgot-password">Forgot password?</Link>
        ) : (
          "Forgotten your password? Your ResearchMAP administrator can reset it."
        )}
      </p>
    </>
  );
}
