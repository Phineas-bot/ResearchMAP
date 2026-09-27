import type { ReactNode } from "react";

import { Brand } from "../../ui/Brand";

/** Layout for pages outside the signed-in shell: sign-in and password change. */
export function AuthLayout({
  children,
  aside,
}: {
  children: ReactNode;
  aside?: ReactNode;
}) {
  return (
    <div className="auth">
      <header className="auth__header">
        <Brand />
      </header>
      <main id="content" className="auth__main">
        {children}
        {aside}
      </main>
    </div>
  );
}
