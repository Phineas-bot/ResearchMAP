import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link } from "react-router-dom";

import { isApiProblemError } from "../../api/client";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field, PasswordInput } from "../../ui/Field";
import {
  applyServerErrors,
  type FormField,
  formLevelError,
  summaryItems,
} from "../../ui/forms";
import { Notice, ProblemNotice } from "../../ui/States";
import { completePasswordReset, requestPasswordReset } from "./api";
import { AuthLayout } from "./AuthLayout";
import {
  forgotPasswordSchema,
  MIN_PASSWORD_LENGTH,
  chooseNewPasswordSchema,
} from "./schemas";

type ForgotValues = { email: string };
type ResetValues = { next: string; confirmation: string };

const FORGOT_FIELDS: readonly FormField<ForgotValues>[] = [
  { name: "email", id: "forgot-email", label: "Email" },
];
const RESET_FIELDS: readonly FormField<ResetValues>[] = [
  {
    name: "next",
    id: "reset-next",
    label: "New password",
    server: "new_password",
  },
  {
    name: "confirmation",
    id: "reset-confirmation",
    label: "Confirm new password",
  },
];

/**
 * RM-104: ask for a reset link. The answer is the same whatever the address, so the
 * page never reveals whether an account exists.
 */
export function ForgotPasswordPage() {
  const [summaryFocus, setSummaryFocus] = useState(0);
  const form = useForm({
    shouldFocusError: false,
    resolver: zodResolver(forgotPasswordSchema),
    defaultValues: { email: "" },
  });
  const mutation = useMutation({
    mutationFn: (values: ForgotValues) => requestPasswordReset(values.email),
    onError: (error) => {
      if (applyServerErrors(error, form.setError, FORGOT_FIELDS)) {
        setSummaryFocus((count) => count + 1);
      }
    },
  });
  const errors = form.formState.errors;

  return (
    <AuthLayout>
      <section className="auth__card" aria-labelledby="forgot-heading">
        <div className="auth__intro">
          <h1 id="forgot-heading" className="auth__title">
            Reset your password
          </h1>
          <p className="auth__lede">
            Enter the email address of your ResearchMAP account. We'll email you
            a link to choose a new password.
          </p>
        </div>
        {mutation.isSuccess ? (
          <Notice tone="success" title="Check your email" role="status">
            If {mutation.variables.email.trim()} has a ResearchMAP account that
            signs in with a password, we've emailed it a link to reset the
            password. The link works once, for 30 minutes. It can take a few
            minutes to arrive; check your spam folder too.
          </Notice>
        ) : (
          <form
            className="form"
            noValidate
            onSubmit={form.handleSubmit(
              (values) => mutation.mutate(values),
              () => setSummaryFocus((count) => count + 1),
            )}
          >
            <ErrorSummary
              action="asking for a reset link"
              items={summaryItems(errors, FORGOT_FIELDS)}
              focusKey={summaryFocus}
            />
            <ProblemNotice
              error={formLevelError(mutation.error)}
              fallback="The reset link couldn't be sent. Try again."
            />
            <Field
              id="forgot-email"
              label="Email"
              error={errors.email?.message}
            >
              <input
                className="input"
                type="email"
                autoComplete="username"
                {...form.register("email")}
              />
            </Field>
            <Button
              type="submit"
              variant="primary"
              size="lg"
              disabled={mutation.isPending}
            >
              {mutation.isPending ? "Sending…" : "Email me a reset link"}
            </Button>
          </form>
        )}
        <p className="auth__note">
          <Link to="/sign-in">Back to sign in</Link>
        </p>
      </section>
    </AuthLayout>
  );
}

/** The token from the link's fragment, which never reaches a server log. */
function tokenFromLocation(): string | null {
  const hash = new URLSearchParams(window.location.hash.replace(/^#/, ""));
  const token = hash.get("token");
  if (token) {
    // Keep it out of the address bar and history once read.
    window.history.replaceState(
      window.history.state,
      "",
      window.location.pathname + window.location.search,
    );
  }
  return token;
}

/** RM-104: choose a new password from an emailed link. Every session then ends. */
export function ResetPasswordPage() {
  const [token] = useState(tokenFromLocation);
  const [summaryFocus, setSummaryFocus] = useState(0);
  const form = useForm({
    shouldFocusError: false,
    resolver: zodResolver(chooseNewPasswordSchema),
    defaultValues: { next: "", confirmation: "" },
  });
  const mutation = useMutation({
    mutationFn: (values: ResetValues) =>
      completePasswordReset(token ?? "", values.next),
    onError: (error) => {
      if (applyServerErrors(error, form.setError, RESET_FIELDS)) {
        setSummaryFocus((count) => count + 1);
      }
    },
  });
  const errors = form.formState.errors;
  const linkInvalid =
    token === null ||
    (isApiProblemError(mutation.error) &&
      mutation.error.code === "reset_link_invalid");

  return (
    <AuthLayout>
      <section className="auth__card" aria-labelledby="reset-heading">
        <div className="auth__intro">
          <h1 id="reset-heading" className="auth__title">
            Choose a new password
          </h1>
        </div>
        {mutation.isSuccess ? (
          <Notice
            tone="success"
            title="Your password has been changed"
            role="status"
            actions={
              <Button asChild variant="primary">
                <Link to="/sign-in">Sign in</Link>
              </Button>
            }
          >
            You've been signed out everywhere, and any AI agents you connected
            have been disconnected. Sign in with your new password.
          </Notice>
        ) : linkInvalid ? (
          <Notice
            tone="warning"
            title="This link is invalid or has expired"
            role="alert"
            actions={
              <Button asChild variant="primary">
                <Link to="/forgot-password">Ask for a new link</Link>
              </Button>
            }
          >
            A reset link works once, for 30 minutes, and asking for another one
            replaces it.
          </Notice>
        ) : (
          <form
            className="form"
            noValidate
            onSubmit={form.handleSubmit(
              (values) => mutation.mutate(values),
              () => setSummaryFocus((count) => count + 1),
            )}
          >
            <ErrorSummary
              action="saving your password"
              items={summaryItems(errors, RESET_FIELDS)}
              focusKey={summaryFocus}
            />
            <ProblemNotice
              error={formLevelError(mutation.error)}
              fallback="The password couldn't be changed. Try again."
            />
            <Field
              id="reset-next"
              label="New password"
              hint={`At least ${MIN_PASSWORD_LENGTH} characters, without spaces at the start or end.`}
              error={errors.next?.message}
            >
              <PasswordInput
                autoComplete="new-password"
                {...form.register("next")}
              />
            </Field>
            <Field
              id="reset-confirmation"
              label="Confirm new password"
              error={errors.confirmation?.message}
            >
              <PasswordInput
                autoComplete="new-password"
                {...form.register("confirmation")}
              />
            </Field>
            <Button
              type="submit"
              variant="primary"
              size="lg"
              disabled={mutation.isPending}
            >
              {mutation.isPending ? "Saving…" : "Save password"}
            </Button>
          </form>
        )}
      </section>
    </AuthLayout>
  );
}
