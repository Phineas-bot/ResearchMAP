import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import { type Me, signOut, switchActiveRole } from "./api";
import { useResetWorkspaceCache } from "./session";

/** Ends the session on the server, clears cached data and returns to sign-in. */
export function useSignOut(me: Me) {
  const resetCache = useResetWorkspaceCache();
  const navigate = useNavigate();
  return useMutation({
    mutationFn: () => signOut(me.csrf_token),
    onSuccess: () => {
      resetCache(null);
      navigate("/sign-in", { replace: true });
    },
  });
}

/** Switches the active role on the server; every cached view is dropped. */
export function useSwitchRole(me: Me) {
  const resetCache = useResetWorkspaceCache();
  const navigate = useNavigate();
  return useMutation({
    mutationFn: (assignmentId: string) =>
      switchActiveRole(me.csrf_token, assignmentId),
    onSuccess: (updated) => {
      resetCache(updated);
      navigate("/workspace", { replace: true });
    },
  });
}

/** Up to two initials for the account button, skipping titles such as "Prof.". */
export function initialsOf(displayName: string): string {
  const words = displayName
    .split(/\s+/)
    .filter((word) => /^\p{L}/u.test(word) && !word.endsWith("."));
  if (words.length === 0) return "?";
  const first = words[0].charAt(0);
  const last = words.length > 1 ? words[words.length - 1].charAt(0) : "";
  return `${first}${last}`.toUpperCase();
}
