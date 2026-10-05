import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";

import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field, PasswordInput, SelectInput } from "../../ui/Field";
import {
  applyServerErrors,
  type FormField,
  formLevelError,
  summaryItems,
} from "../../ui/forms";
import { Notice, ProblemNotice } from "../../ui/States";
import {
  type AdminUser,
  listDepartments,
  type Me,
  type ResearcherType,
  resetPassword,
  setResearcherProfile,
  USERS_KEY,
} from "./api";
import {
  MIN_PASSWORD_LENGTH,
  researcherProfileSchema,
  resetPasswordSchema,
} from "./schemas";

type ResetValues = { temporary_password: string };

/** RM-094: a new temporary password for a password account. */
export function ResetPasswordForm({ me, user }: { me: Me; user: AdminUser }) {
  const baseId = useId();
  const fields: readonly FormField<ResetValues>[] = [
    {
      name: "temporary_password",
      id: `${baseId}-password`,
      label: "New temporary password",
    },
  ];
  const queryClient = useQueryClient();
  const [summaryFocus, setSummaryFocus] = useState(0);
  const form = useForm<ResetValues>({
    shouldFocusError: false,
    resolver: zodResolver(resetPasswordSchema),
    defaultValues: { temporary_password: "" },
  });
  const mutation = useMutation({
    mutationFn: (values: ResetValues) =>
      resetPassword(me.csrf_token, user.id, values.temporary_password),
    onSuccess: () => {
      form.reset();
      void queryClient.invalidateQueries({ queryKey: USERS_KEY });
    },
    onError: (error) => {
      if (applyServerErrors(error, form.setError, fields)) {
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
    <form
      className="form grant__form"
      noValidate
      onSubmit={submit}
      aria-label={`Reset the password of ${user.display_name}`}
    >
      <ErrorSummary
        action="resetting the password"
        items={summaryItems(errors, fields)}
        focusKey={summaryFocus}
      />
      {mutation.isSuccess ? (
        <Notice tone="success" role="status" title="Password reset.">
          They are signed out everywhere and must change it at sign-in.
        </Notice>
      ) : null}
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The password could not be reset."
      />
      <Field
        id={`${baseId}-password`}
        label="New temporary password"
        hint={`At least ${MIN_PASSWORD_LENGTH} characters. Share it securely.`}
        error={errors.temporary_password?.message}
      >
        <PasswordInput
          autoComplete="new-password"
          {...form.register("temporary_password")}
        />
      </Field>
      <div>
        <Button
          type="submit"
          variant="secondary"
          size="sm"
          disabled={mutation.isPending}
        >
          Reset password{" "}
          <span className="visually-hidden">of {user.display_name}</span>
        </Button>
      </div>
    </form>
  );
}

type ProfileValues = {
  department_id: string;
  researcher_type: ResearcherType;
  institutional_identifier: string;
  orcid: string;
  profile_visibility: "internal" | "restricted";
};

const TYPE_LABELS: Record<ResearcherType, string> = {
  bsc_student: "BSc student",
  masters_student: "Master's student",
  faculty_researcher: "Faculty researcher",
};

/** RM-094: department, researcher type, identifiers and visibility. */
export function ResearcherProfileForm({
  me,
  user,
}: {
  me: Me;
  user: AdminUser;
}) {
  const baseId = useId();
  const fields: readonly FormField<ProfileValues>[] = [
    { name: "department_id", id: `${baseId}-department`, label: "Department" },
    { name: "researcher_type", id: `${baseId}-type`, label: "Researcher type" },
    {
      name: "institutional_identifier",
      id: `${baseId}-identifier`,
      label: "Institutional identifier",
    },
    { name: "orcid", id: `${baseId}-orcid`, label: "ORCID iD" },
    {
      name: "profile_visibility",
      id: `${baseId}-visibility`,
      label: "Visibility",
    },
  ];
  const queryClient = useQueryClient();
  const [summaryFocus, setSummaryFocus] = useState(0);
  const profile = user.researcher_profile;
  const departments = useQuery({
    queryKey: ["identity", "admin", "departments"],
    queryFn: ({ signal }) => listDepartments(signal),
  });
  const form = useForm<ProfileValues>({
    shouldFocusError: false,
    resolver: zodResolver(researcherProfileSchema),
    defaultValues: {
      department_id: profile?.department.id ?? "",
      researcher_type: profile?.researcher_type ?? "bsc_student",
      institutional_identifier: profile?.institutional_identifier ?? "",
      orcid: profile?.orcid ?? "",
      profile_visibility: profile?.profile_visibility ?? "internal",
    },
  });
  const mutation = useMutation({
    mutationFn: (values: ProfileValues) =>
      setResearcherProfile(me.csrf_token, user.id, {
        department_id: values.department_id,
        researcher_type: values.researcher_type,
        institutional_identifier:
          values.institutional_identifier.trim() || null,
        orcid: values.orcid.trim() || null,
        profile_visibility: values.profile_visibility,
      }),
    onSuccess: () =>
      void queryClient.invalidateQueries({ queryKey: USERS_KEY }),
    onError: (error) => {
      if (applyServerErrors(error, form.setError, fields)) {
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
    <form
      className="form grant__form"
      noValidate
      onSubmit={submit}
      aria-label={`Researcher profile of ${user.display_name}`}
    >
      <ErrorSummary
        action="saving the profile"
        items={summaryItems(errors, fields)}
        focusKey={summaryFocus}
      />
      {mutation.isSuccess ? (
        <Notice tone="success" role="status" title="Profile saved." />
      ) : null}
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The profile could not be saved."
      />
      <Field
        id={`${baseId}-department`}
        label="Department"
        error={errors.department_id?.message}
      >
        <SelectInput {...form.register("department_id")}>
          <option value="">Choose…</option>
          {(departments.data?.items ?? []).map((department) => (
            <option key={department.id} value={department.id}>
              {department.name}
            </option>
          ))}
        </SelectInput>
      </Field>
      <Field
        id={`${baseId}-type`}
        label="Researcher type"
        error={errors.researcher_type?.message}
      >
        <SelectInput {...form.register("researcher_type")}>
          {Object.entries(TYPE_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </SelectInput>
      </Field>
      <Field
        id={`${baseId}-identifier`}
        label="Institutional identifier"
        hint="Optional, such as a student number."
        error={errors.institutional_identifier?.message}
      >
        <input
          className="input"
          autoComplete="off"
          {...form.register("institutional_identifier")}
        />
      </Field>
      <Field
        id={`${baseId}-orcid`}
        label="ORCID iD"
        hint="Optional, for example 0000-0002-1825-0097."
        error={errors.orcid?.message}
      >
        <input
          className="input num"
          autoComplete="off"
          {...form.register("orcid")}
        />
      </Field>
      <Field
        id={`${baseId}-visibility`}
        label="Visibility"
        error={errors.profile_visibility?.message}
      >
        <SelectInput {...form.register("profile_visibility")}>
          <option value="internal">Internal</option>
          <option value="restricted">Restricted</option>
        </SelectInput>
      </Field>
      <div>
        <Button
          type="submit"
          variant="secondary"
          size="sm"
          disabled={mutation.isPending}
        >
          Save profile{" "}
          <span className="visually-hidden">of {user.display_name}</span>
        </Button>
      </div>
    </form>
  );
}
