import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field, PasswordInput } from "../../ui/Field";
import {
  applyServerErrors,
  type FormField,
  formLevelError,
  summaryItems,
} from "../../ui/forms";
import { ProblemNotice } from "../../ui/States";
import { changePassword, fetchMe, type Me } from "./api";
import { AuthLayout } from "./AuthLayout";
import { changePasswordSchema, MIN_PASSWORD_LENGTH } from "./schemas";
import { useSetSession } from "./session";

type PasswordValues = { current: string; next: string; confirmation: string };

const FIELDS: readonly FormField<PasswordValues>[] = [
  {
    name: "current",
    id: "password-current",
    label: "Temporary password",
    server: "current_password",
  },
  {
    name: "next",
    id: "password-next",
    label: "New password",
    server: "new_password",
  },
  {
    name: "confirmation",
    id: "password-confirmation",
    label: "Confirm new password",
  },
];

export function ChangePasswordPage({ me }: { me: Me }) {
  const setSession = useSetSession();
  const [summaryFocus, setSummaryFocus] = useState(0);
  const form = useForm({
    // The error summary takes focus instead of the first invalid field.
    shouldFocusError: false,
    resolver: zodResolver(changePasswordSchema),
    defaultValues: { current: "", next: "", confirmation: "" },
  });

  const mutation = useMutation({
    mutationFn: async (values: PasswordValues) => {
      await changePassword(me.csrf_token, values.current, values.next);
      return fetchMe();
    },
    onSuccess: (updated) => setSession(updated),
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
    <AuthLayout>
      <section className="auth__card" aria-labelledby="password-heading">
        <div className="auth__intro">
          <h1 id="password-heading" className="auth__title">
            Choose a new password
          </h1>
          <p className="auth__lede">
            Your account uses a temporary password. Choose your own password to
            continue.
          </p>
        </div>
        <form className="form" noValidate onSubmit={submit}>
          <ErrorSummary
            action="continuing"
            items={summaryItems(errors, FIELDS)}
            focusKey={summaryFocus}
          />
          <ProblemNotice
            error={formLevelError(mutation.error)}
            fallback="The password could not be changed."
          />
          <Field
            id="password-current"
            label="Temporary password"
            error={errors.current?.message}
          >
            <PasswordInput
              autoComplete="current-password"
              {...form.register("current")}
            />
          </Field>
          <Field
            id="password-next"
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
            id="password-confirmation"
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
      </section>
    </AuthLayout>
  );
}
