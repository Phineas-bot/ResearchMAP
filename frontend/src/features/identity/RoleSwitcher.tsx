import { cx } from "../../ui/cx";
import { Icon } from "../../ui/Icon";
import type { Me } from "./api";
import { describeScope } from "./navigation";

/**
 * Chooses the active role. A native select keeps the platform's own picker on
 * phones and full keyboard support everywhere.
 */
export function RoleSwitcher({
  me,
  pending,
  onSwitch,
  className,
}: {
  me: Me;
  pending: boolean;
  onSwitch: (assignmentId: string) => void;
  className?: string;
}) {
  if (me.roles.length === 0) {
    return (
      <p className={cx("role-switcher", "role-switcher--empty", className)}>
        No active role assigned
      </p>
    );
  }

  return (
    <div className={cx("role-switcher", className)}>
      <span className="role-switcher__prefix" aria-hidden="true">
        Role
      </span>
      <select
        className="role-switcher__select"
        aria-label="Active role"
        value={me.active_role?.assignment_id ?? ""}
        disabled={pending}
        onChange={(event) => onSwitch(event.target.value)}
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
      <Icon name="chevronDown" className="role-switcher__chevron" />
    </div>
  );
}
