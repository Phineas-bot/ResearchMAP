import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";

import { isApiProblemError } from "../../api/client";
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
} from "./api";
import { describeScope, ROLE_OPTIONS } from "./navigation";
import { ProblemNotice } from "./ProblemNotice";

const USERS_KEY = ["identity", "admin", "users"] as const;

function CreateUserForm({ me }: { me: Me }) {
  const queryClient = useQueryClient();
  const [email, setEmail] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [temporaryPassword, setTemporaryPassword] = useState("");
  const mutation = useMutation({
    mutationFn: () =>
      createUser(me.csrf_token, {
        email,
        display_name: displayName,
        temporary_password: temporaryPassword,
      }),
    onSuccess: () => {
      setEmail("");
      setDisplayName("");
      setTemporaryPassword("");
      void queryClient.invalidateQueries({ queryKey: USERS_KEY });
    },
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    mutation.mutate();
  }

  return (
    <form
      className="form form--inline"
      onSubmit={submit}
      aria-labelledby="create-user-heading"
    >
      <h3 id="create-user-heading">Create user</h3>
      <label>
        Email
        <input
          type="email"
          required
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
      </label>
      <label>
        Display name
        <input
          required
          value={displayName}
          onChange={(event) => setDisplayName(event.target.value)}
        />
      </label>
      <label>
        Temporary password
        <input
          type="password"
          autoComplete="new-password"
          required
          minLength={12}
          value={temporaryPassword}
          onChange={(event) => setTemporaryPassword(event.target.value)}
        />
      </label>
      <ProblemNotice
        error={mutation.error}
        fallback="The user could not be created."
      />
      {mutation.isSuccess ? (
        <p role="status">
          User created. They must change the temporary password at sign-in.
        </p>
      ) : null}
      <button type="submit" disabled={mutation.isPending}>
        {mutation.isPending ? "Creating…" : "Create user"}
      </button>
    </form>
  );
}

function GrantRoleForm({ me, user }: { me: Me; user: AdminUser }) {
  const queryClient = useQueryClient();
  const [roleCode, setRoleCode] = useState("researcher");
  const [unitId, setUnitId] = useState("");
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
    mutationFn: () =>
      grantRole(me.csrf_token, user.id, {
        role_code: roleCode,
        ...(role?.scope === "department" ? { department_id: unitId } : {}),
        ...(role?.scope === "faculty" ? { faculty_id: unitId } : {}),
      }),
    onSuccess: () => {
      setUnitId("");
      void queryClient.invalidateQueries({ queryKey: USERS_KEY });
    },
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    mutation.mutate();
  }

  return (
    <form
      className="form form--inline"
      onSubmit={submit}
      aria-label={`Grant role to ${user.display_name}`}
    >
      <label>
        Role
        <select
          value={roleCode}
          onChange={(event) => {
            setRoleCode(event.target.value);
            setUnitId("");
          }}
        >
          {ROLE_OPTIONS.map((option) => (
            <option key={option.code} value={option.code}>
              {option.name}
            </option>
          ))}
        </select>
      </label>
      {role && role.scope !== "institution" ? (
        <label>
          {role.scope === "department" ? "Department" : "Faculty"}
          <select
            required
            value={unitId}
            onChange={(event) => setUnitId(event.target.value)}
          >
            <option value="" disabled>
              Choose…
            </option>
            {units.map((unit) => (
              <option key={unit.id} value={unit.id}>
                {unit.name}
              </option>
            ))}
          </select>
        </label>
      ) : null}
      <ProblemNotice
        error={mutation.error}
        fallback="The role could not be granted."
      />
      <button type="submit" disabled={mutation.isPending}>
        Grant role
      </button>
    </form>
  );
}

function UserRow({ me, user }: { me: Me; user: AdminUser }) {
  const queryClient = useQueryClient();
  const refresh = () =>
    void queryClient.invalidateQueries({ queryKey: USERS_KEY });
  const status = useMutation({
    mutationFn: () =>
      setUserStatus(
        me.csrf_token,
        user.id,
        user.status === "active" ? "inactive" : "active",
      ),
    onSuccess: refresh,
  });
  const revoke = useMutation({
    mutationFn: (assignmentId: string) =>
      revokeRole(me.csrf_token, user.id, assignmentId),
    onSuccess: refresh,
  });

  return (
    <li className="dependency-card admin-user">
      <div>
        <h3>{user.display_name}</h3>
        <p>
          {user.email} · {user.status}
          {user.password_change_required ? " · temporary password" : ""}
        </p>
        <ul aria-label={`Roles of ${user.display_name}`}>
          {user.roles.length === 0 ? <li>No roles</li> : null}
          {user.roles.map((role) => (
            <li key={role.assignment_id}>
              {role.role_name} · {describeScope(role)}{" "}
              <button
                type="button"
                disabled={revoke.isPending}
                onClick={() => revoke.mutate(role.assignment_id)}
              >
                Revoke {role.role_name}
              </button>
            </li>
          ))}
        </ul>
        <ProblemNotice
          error={revoke.error ?? status.error}
          fallback="The change could not be saved."
        />
        <GrantRoleForm me={me} user={user} />
      </div>
      <button
        type="button"
        disabled={status.isPending}
        onClick={() => status.mutate()}
      >
        {user.status === "active" ? "Deactivate" : "Activate"}
      </button>
    </li>
  );
}

export function UserAdministrationPage({ me }: { me: Me }) {
  const users = useQuery({
    queryKey: USERS_KEY,
    queryFn: ({ signal }) => listUsers(signal),
    retry: false,
  });
  const forbidden =
    isApiProblemError(users.error) && users.error.code === "forbidden";

  return (
    <section className="status-panel" aria-labelledby="admin-heading">
      <p className="eyebrow">Identity administration</p>
      <h2 id="admin-heading">Users and roles</h2>
      {forbidden ? (
        <div className="notice notice--warning" role="alert">
          <strong>Your active role cannot administer users.</strong>
          <span>Switch to a system administrator role if you hold one.</span>
        </div>
      ) : (
        <>
          {users.isPending ? (
            <div className="notice notice--loading" role="status">
              <span className="spinner" aria-hidden="true" />
              Loading users…
            </div>
          ) : null}
          <ProblemNotice
            error={users.error}
            fallback="Users could not be loaded."
          />
          {users.data ? (
            <>
              <CreateUserForm me={me} />
              {users.data.items.length === 0 ? (
                <p>No users yet.</p>
              ) : (
                <ul className="dependency-grid" aria-label="Users">
                  {users.data.items.map((user) => (
                    <UserRow key={user.id} me={me} user={user} />
                  ))}
                </ul>
              )}
            </>
          ) : null}
        </>
      )}
    </section>
  );
}
