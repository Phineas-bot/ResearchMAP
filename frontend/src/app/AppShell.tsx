import { useMutation } from "@tanstack/react-query";
import { NavLink, Outlet, useNavigate } from "react-router-dom";

import { signOut, type Me } from "../features/identity/api";
import { navigationFor } from "../features/identity/navigation";
import { ProblemNotice } from "../features/identity/ProblemNotice";
import { RoleSwitcher } from "../features/identity/RoleSwitcher";
import { useResetWorkspaceCache } from "../features/identity/session";

export function AppShell({ me }: { me: Me }) {
  const resetCache = useResetWorkspaceCache();
  const navigate = useNavigate();
  const signOutMutation = useMutation({
    mutationFn: () => signOut(me.csrf_token),
    onSuccess: () => {
      resetCache(null);
      navigate("/sign-in", { replace: true });
    },
  });

  return (
    <div className="workspace">
      <header className="app-header">
        <div>
          <p className="eyebrow">ResearchMAP</p>
          <p className="app-header__user">{me.user.display_name}</p>
        </div>
        <RoleSwitcher me={me} />
        <button
          type="button"
          onClick={() => signOutMutation.mutate()}
          disabled={signOutMutation.isPending}
        >
          Sign out
        </button>
      </header>
      <ProblemNotice
        error={signOutMutation.error}
        fallback="Sign-out failed. Try again."
      />
      <nav aria-label="Workspace" className="app-nav">
        <ul>
          {navigationFor(me.capabilities).map((item) => (
            <li key={item.to}>
              <NavLink to={item.to} end={item.to === "/"}>
                {item.label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
      <main id="content">
        <Outlet />
      </main>
    </div>
  );
}
