import { createContext, useContext } from "react";

/**
 * The institution slot in the shell. Deployments set it with VITE_INSTITUTION_NAME,
 * VITE_INSTITUTION_LOGO_URL and VITE_INSTITUTION_ACCENT at build time.
 */
export interface Institution {
  /** Shown beside the product name; also the logo's text alternative. */
  name: string | null;
  logoUrl: string | null;
  /** Hex accent colour. Ignored unless it meets WCAG AA on Ledger surfaces. */
  accent: string | null;
}

export const NO_INSTITUTION: Institution = {
  name: null,
  logoUrl: null,
  accent: null,
};

function setting(value: string | undefined): string | null {
  const trimmed = value?.trim();
  return trimmed ? trimmed : null;
}

export function institutionFromEnv(env: {
  VITE_INSTITUTION_NAME?: string;
  VITE_INSTITUTION_LOGO_URL?: string;
  VITE_INSTITUTION_ACCENT?: string;
}): Institution {
  return {
    name: setting(env.VITE_INSTITUTION_NAME),
    logoUrl: setting(env.VITE_INSTITUTION_LOGO_URL),
    accent: setting(env.VITE_INSTITUTION_ACCENT),
  };
}

export const InstitutionContext = createContext<Institution>(NO_INSTITUTION);

export function useInstitution(): Institution {
  return useContext(InstitutionContext);
}
