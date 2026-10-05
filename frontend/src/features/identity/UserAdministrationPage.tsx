import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useForm, useWatch } from "react-hook-form";

import { isApiProblemError } from "../../api/client";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field, PasswordInput, SelectInput } from "../../ui/Field";
import {
  applyServerErrors,
  type FormField,
  formLevelError,
  summaryItems,
} from "../../ui/forms";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { EmptyState, Notice, ProblemNotice, Skeleton } from "../../ui/States";
import {
  type AdminUser,
  createUser,
  grantRole,
  listDepartments,
  listFaculties,
  listUsers,
  type Me,
  revokeRole,
  setUserStatus,
  unlockUser,
  USERS_KEY,
} from "./api";
import { ResearcherProfileForm, ResetPasswordForm } from "./AccountForms";
import { describeScope, ROLE_OPTIONS } from "./navigation";
import {
  createUserSchema,
  grantRoleSchema,
  MIN_PASSWORD_LENGTH,
} from "./schemas";

type CreateUserValues = {
  email: string;
  display_name: string;
  temporary_password: string;
};

const CREATE_FIELDS: readonly FormField<CreateUserValues>[] = [
  { name: "email", id: "create-user-email", label: "Email" },
  { name: "display_name", id: "create-user-name", label: "Display name" },
  {
    name: "temporary_password",
    id: "create-user-password",
    label: "Temporary password",
  },
];

function CreateUserForm({ me }: { me: Me }) {
  const queryClient = useQueryClient();
  const [summaryFocus, setSummaryFocus] = useState(0);
  const form = useForm({
    // The error summary takes focus instead of the first invalid field.
    shouldFocusError: false,
    resolver: zodResolver(createUserSchema),
    defaultValues: { email: "", display_name: "", temporary_password: "" },
  });
  const mutation = useMutation({
    mutationFn: (values: CreateUserValues) => createUser(me.csrf_token, values),
    onSuccess: () => {
      form.reset();
      void queryClient.invalidateQueries({ queryKey: USERS_KEY });
    },
    onError: (error) => {
      if (applyServerErrors(error, form.setError, CREATE_FIELDS)) {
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
    <section className="panel" aria-labelledby="create-user-heading">
      <div className="panel__head">
        <h2 id="create-user-heading" className="panel__title">
          Create user
        </h2>
      </div>
      <form
        className="form panel__body"
        noValidate
        onSubmit={submit}
        aria-labelledby="create-user-heading"
      >
        <ErrorSummary
          action="creating the user"
          items={summaryItems(errors, CREATE_FIELDS)}
          focusKey={summaryFocus}
        />
        {mutation.isSuccess ? (
          <Notice tone="success" role="status" title="User created.">
            They must change the temporary password at sign-in.
          </Notice>
        ) : null}
        <ProblemNotice
          error={formLevelError(mutation.error)}
          fallback="The user could not be created."
        />
        <Field
          id="create-user-email"
          label="Email"
          error={errors.email?.message}
        >
          <input
            className="input"
            type="email"
            autoComplete="off"
            {...form.register("email")}
          />
        </Field>
        <Field
          id="create-user-name"
          label="Display name"
          error={errors.display_name?.message}
        >
          <input
            className="input"
            autoComplete="off"
            {...form.register("display_name")}
          />
        </Field>
        <Field
          id="create-user-password"
          label="Temporary password"
          hint={`At least ${MIN_PASSWORD_LENGTH} characters. Share it securely; they must change it at sign-in.`}
          error={errors.temporary_password?.message}
        >
          <PasswordInput
            autoComplete="new-password"
            {...form.register("temporary_password")}
          />
        </Field>
        <div className="form-actions">
          <Button type="submit" variant="primary" disabled={mutation.isPending}>
            {mutation.isPending ? "Creating…" : "Create user"}
          </Button>
        </div>
      </form>
    </section>
  );
}

type GrantValues = { role_code: string; unit_id: string };

function GrantRoleForm({ me, user }: { me: Me; user: AdminUser }) {
  const queryClient = useQueryClient();
  const baseId = useId();
  const fields: readonly FormField<GrantValues>[] = [
    { name: "role_code", id: `${baseId}-role`, label: "Role" },
    { name: "unit_id", id: `${baseId}-unit`, label: "Unit" },
  ];
  const [summaryFocus, setSummaryFocus] = useState(0);
  const form = useForm({
    // The error summary takes focus instead of the first invalid field.
    shouldFocusError: false,
    resolver: zodResolver(grantRoleSchema),
    defaultValues: { role_code: "researcher", unit_id: "" },
  });
  const roleCode = useWatch({ control: form.control, name: "role_code" });
  const role = ROLE_OPTIONS.find((option) => option.code === roleCode);
  const departments = useQuery({
    queryKey: ["identity", "admin", "departments"],
    queryFn: ({ signal }) => listDepartments(signal),
    enabled: role?.scope === "department",
  });
  const faculties = useQuery({
    queryKey: ["identity", "admin", "faculties"],
    queryFn: ({ signal }) => listFaculties(signal),
    enabled: role?.scope === "faculty",
  });
  const units =
    role?.scope === "department"
      ? (departments.data?.items ?? [])
      : role?.scope === "faculty"
        ? (faculties.data?.items ?? [])
        : [];
  const mutation = useMutation({
    mutationFn: (values: GrantValues) =>
      grantRole(me.csrf_token, user.id, {
        role_code: values.role_code,
        ...(role?.scope === "department"
          ? { department_id: values.unit_id }
          : {}),
        ...(role?.scope === "faculty" ? { faculty_id: values.unit_id } : {}),
      }),
    onSuccess: () => {
      form.setValue("unit_id", "");
      void queryClient.invalidateQueries({ queryKey: USERS_KEY });
    },
  });
  const errors = form.formState.errors;
  const unitLabel = role?.scope === "faculty" ? "Faculty" : "Department";
  const submit = form.handleSubmit(
    (values) => mutation.mutate(values),
    () => setSummaryFocus((count) => count + 1),
  );

  return (
    <form
      className="form grant__form"
      noValidate
      onSubmit={submit}
      aria-label={`Grant role to ${user.display_name}`}
    >
      <ErrorSummary
        action="granting the role"
        items={summaryItems(errors, fields).map((item) =>
          item.fieldId === `${baseId}-unit`
            ? { ...item, label: unitLabel }
            : item,
        )}
        focusKey={summaryFocus}
      />
      <div className="grant__fields">
        <Field id={`${baseId}-role`} label="Role">
          <SelectInput
            {...form.register("role_code", {
              onChange: () => form.setValue("unit_id", ""),
            })}
          >
            {ROLE_OPTIONS.map((option) => (
              <option key={option.code} value={option.code}>
                {option.name}
              </option>
            ))}
          </SelectInput>
        </Field>
        {role && role.scope !== "institution" ? (
          <Field
            id={`${baseId}-unit`}
            label={unitLabel}
            error={errors.unit_id?.message}
          >
            <SelectInput {...form.register("unit_id")}>
              <option value="" disabled>
                Choose…
              </option>
              {units.map((unit) => (
                <option key={unit.id} value={unit.id}>
                  {unit.name}
                </option>
              ))}
            </SelectInput>
          </Field>
        ) : null}
      </div>
      <ProblemNotice
        error={mutation.error}
        fallback="The role could not be granted."
      />
      <div>
        <Button
          type="submit"
          variant="secondary"
          size="sm"
          disabled={mutation.isPending}
        >
          Grant role{" "}
          <span className="visually-hidden">to {user.display_name}</span>
        </Button>
      </div>
    </form>
  );
}

function UserRow({ me, user }: { me: Me; user: AdminUser }) {
  const queryClient = useQueryClient();
  const refresh = () =>
    void queryClient.invalidateQueries({ queryKey: USERS_KEY });
  const active = user.status === "active";
  const status = useMutation({
    mutationFn: () =>
      setUserStatus(me.csrf_token, user.id, active ? "inactive" : "active"),
    onSuccess: refresh,
  });
  const revoke = useMutation({
    mutationFn: (assignmentId: string) =>
      revokeRole(me.csrf_token, user.id, assignmentId),
    onSuccess: refresh,
  });
  const unlock = useMutation({
    mutationFn: () => unlockUser(me.csrf_token, user.id),
    onSuccess: refresh,
  });
  const emailCode = user.sign_in_method === "email_code";

  return (
    <li className="rows__row user-row">
      <div className="user-row__who">
        <span className="user-row__name">{user.display_name}</span>
        <span className="user-row__email">{user.email}</span>
      </div>
      <div className="user-row__status">
        <Badge tone={active ? "success" : "neutral"}>
          {active ? "Active" : "Inactive"}
        </Badge>
        {user.locked_until ? <Badge tone="warning">Locked</Badge> : null}
        <span className="muted">
          {emailCode ? "University email" : "Password"}
        </span>
        {user.password_change_required ? (
          <span className="muted">Temporary password</span>
        ) : null}
      </div>
      <div className="user-row__roles">
        <ul className="role-list" aria-label={`Roles of ${user.display_name}`}>
          {user.roles.length === 0 ? <li className="muted">No roles</li> : null}
          {user.roles.map((role) => (
            <li className="role-list__item" key={role.assignment_id}>
              <span>
                {role.role_name} · {describeScope(role)}
              </span>
              <Button
                variant="ghost"
                size="sm"
                disabled={revoke.isPending}
                onClick={() => revoke.mutate(role.assignment_id)}
              >
                Revoke{" "}
                <span className="visually-hidden">
                  {role.role_name} from {user.display_name}
                </span>
              </Button>
            </li>
          ))}
        </ul>
        <details className="grant">
          <summary className="grant__summary">
            <Icon name="plus" />
            Grant a role
          </summary>
          <GrantRoleForm me={me} user={user} />
        </details>
        <details className="grant">
          <summary className="grant__summary">
            <Icon name="doc" />
            Researcher profile
          </summary>
          <ResearcherProfileForm me={me} user={user} />
        </details>
        {emailCode ? null : (
          <details className="grant">
            <summary className="grant__summary">
              <Icon name="lock" />
              Reset password
            </summary>
            <ResetPasswordForm me={me} user={user} />
          </details>
        )}
        <ProblemNotice
          error={revoke.error ?? status.error ?? unlock.error}
          fallback="The change could not be saved."
        />
      </div>
      <div className="user-row__actions">
        {user.locked_until ? (
          <Button
            variant="secondary"
            size="sm"
            disabled={unlock.isPending}
            onClick={() => unlock.mutate()}
          >
            Unlock <span className="visually-hidden">{user.display_name}</span>
          </Button>
        ) : null}
        <Button
          variant={active ? "danger" : "secondary"}
          size="sm"
          disabled={status.isPending}
          onClick={() => status.mutate()}
        >
          {active ? "Deactivate" : "Activate"}{" "}
          <span className="visually-hidden">{user.display_name}</span>
        </Button>
      </div>
    </li>
  );
}

export function UserAdministrationPage({ me }: { me: Me }) {
  const usersHeadingId = useId();
  const users = useQuery({
    queryKey: USERS_KEY,
    queryFn: ({ signal }) => listUsers(signal),
    retry: false,
  });
  const forbidden =
    isApiProblemError(users.error) && users.error.code === "forbidden";

  return (
    <div className="page">
      <PageHeader
        title="Users and roles"
        description="Create accounts, grant roles, unlock and reset sign-in, and edit researcher profiles. People with a university email can also create their own researcher account. Every change is written to the audit log."
      />
      {forbidden ? (
        <Notice
          tone="warning"
          role="alert"
          title="Your active role cannot administer users."
        >
          Switch to a system administrator role if you hold one.
        </Notice>
      ) : users.isPending ? (
        <Skeleton label="Loading users…" rows={4} />
      ) : users.isError ? (
        <ProblemNotice
          variant="page"
          error={users.error}
          title="Users couldn't be loaded"
          fallback="Check your connection, then try again."
          onRetry={() => void users.refetch()}
        />
      ) : (
        <div className="split">
          <div className="split__main">
            <section className="section" aria-labelledby={usersHeadingId}>
              <div className="section__head">
                <h2 id={usersHeadingId} className="section__title">
                  People
                </h2>
                <span className="muted num">
                  {users.data.total === 1
                    ? "1 user"
                    : `${users.data.total} users`}
                </span>
              </div>
              {users.data.items.length === 0 ? (
                <EmptyState icon="info" title="No users yet">
                  <p>Create the first account with the form on this page.</p>
                </EmptyState>
              ) : (
                <div className="rows rows--users">
                  <div className="rows__head" aria-hidden="true">
                    <span>Person</span>
                    <span>Status</span>
                    <span>Roles</span>
                    <span />
                  </div>
                  <ul className="rows__list" aria-label="Users">
                    {users.data.items.map((user) => (
                      <UserRow key={user.id} me={me} user={user} />
                    ))}
                  </ul>
                </div>
              )}
            </section>
          </div>
          <div className="split__aside">
            <CreateUserForm me={me} />
          </div>
        </div>
      )}
    </div>
  );
}
