import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import { switchActiveRole, type Me } from "./api";
import { describeScope } from "./navigation";
import { ProblemNotice } from "./ProblemNotice";
import { useResetWorkspaceCache } from "./session";

export function RoleSwitcher({ me }: { me: Me }) {
  const resetCache = useResetWorkspaceCache();
  const navigate = useNavigate();
  const mutation = useMutation({
    mutationFn: (assignmentId: string) =>
      switchActiveRole(me.csrf_token, assignmentId),
    onSuccess: (updated) => {
      resetCache(updated);
      navigate("/", { replace: true });
    },
  });

  if (me.roles.length === 0) {
    return <p className="role-switcher__empty">No active role assigned</p>;
  }

  return (
    <div className="role-switcher">
      <label>
        Active role
        <select
          value={me.active_role?.assignment_id ?? ""}
          disabled={mutation.isPending}
          onChange={(event) => mutation.mutate(event.target.value)}
        >
          {me.active_role ? null : (
            <option value="" disabled>
              Choose a role
            </option>
          )}
          {me.roles.map((role) => (
            <option key={role.assignment_id} value={role.assignment_id}>
              {role.role_name} · {describeScope(role)}
            </option>
          ))}
        </select>
      </label>
      <ProblemNotice
        error={mutation.error}
        fallback="The role could not be switched."
      />
    </div>
  );
}
