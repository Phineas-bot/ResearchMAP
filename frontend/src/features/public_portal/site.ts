/**
 * Homepage settings a deployment sets at build time, like the institution's logo
 * (RM-097). Each is optional: without an introduction the default line shows, and a
 * contact, privacy or accessibility link appears only once it is set.
 */
export interface PublicSite {
  introduction: string | null;
  contactEmail: string | null;
  privacyUrl: string | null;
  accessibilityUrl: string | null;
}

export const DEFAULT_INTRODUCTION =
  "Theses, projects and faculty research that the university has approved for public release, with full text where the authors allow it.";

function setting(value: string | undefined): string | null {
  const trimmed = value?.trim();
  return trimmed ? trimmed : null;
}

export function publicSiteFromEnv(env: {
  VITE_PUBLIC_INTRODUCTION?: string;
  VITE_PUBLIC_CONTACT_EMAIL?: string;
  VITE_PUBLIC_PRIVACY_URL?: string;
  VITE_PUBLIC_ACCESSIBILITY_URL?: string;
}): PublicSite {
  return {
    introduction: setting(env.VITE_PUBLIC_INTRODUCTION),
    contactEmail: setting(env.VITE_PUBLIC_CONTACT_EMAIL),
    privacyUrl: setting(env.VITE_PUBLIC_PRIVACY_URL),
    accessibilityUrl: setting(env.VITE_PUBLIC_ACCESSIBILITY_URL),
  };
}
