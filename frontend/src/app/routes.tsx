import { Navigate, Route, Routes, useLocation } from "react-router-dom";

import { WorkspacePage } from "../App";
import type { Me } from "../features/identity/api";
import { ChangePasswordPage } from "../features/identity/ChangePasswordPage";
import { NAVIGATION } from "../features/identity/navigation";
import { ProblemNotice } from "../features/identity/ProblemNotice";
import { useSession } from "../features/identity/session";
import { SignInPage } from "../features/identity/SignInPage";
import { UserAdministrationPage } from "../features/identity/UserAdministrationPage";
import { AppShell } from "./AppShell";

function WorkspaceArea({ label }: { label: string }) {
  return (
    <section className="status-panel" aria-labelledby="area-heading">
      <p className="eyebrow">Workspace</p>
      <h2 id="area-heading">{label}</h2>
      <p>
        This area opens with the upcoming research workflow milestones. Your
        access to it is decided by the server for your active role.
      </p>
    </section>
  );
}

function AuthenticatedApp({ me }: { me: Me }) {
  if (me.password_change_required) {
    return <ChangePasswordPage me={me} />;
  }
  return (
    <Routes>
      <Route element={<AppShell me={me} />}>
        <Route index element={<WorkspacePage />} />
        <Route
          path="admin/users"
          element={<UserAdministrationPage me={me} />}
        />
        {NAVIGATION.filter(
          (item) => item.to !== "/" && item.to !== "/admin/users",
        ).map((item) => (
          <Route
            key={item.to}
            path={item.to.slice(1)}
            element={<WorkspaceArea label={item.label} />}
          />
        ))}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

function RequireSession() {
  const session = useSession();
  const location = useLocation();

  if (session.isPending) {
    return (
      <main className="workspace">
        <div className="notice notice--loading" role="status">
          <span className="spinner" aria-hidden="true" />
          Checking your session…
        </div>
      </main>
    );
  }
  if (session.isError) {
    return (
      <main className="workspace">
        <ProblemNotice
          error={session.error}
          fallback="Your session could not be checked."
        />
        <button type="button" onClick={() => session.refetch()}>
          Retry
        </button>
      </main>
    );
  }
  if (!session.data) {
    return (
      <Navigate to="/sign-in" replace state={{ from: location.pathname }} />
    );
  }
  return <AuthenticatedApp me={session.data} />;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/sign-in" element={<SignInPage />} />
      <Route path="/*" element={<RequireSession />} />
    </Routes>
  );
}
