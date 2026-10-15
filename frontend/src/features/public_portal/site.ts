/**
 * Homepage settings a deployment sets at build time, like the institution's logo
 * (RM-097). Each is optional: without an introduction the default line shows, and a
 * contact, privacy or accessibility link appears only once it is set.
 */
export interface PublicSite {
  introduction: string | null;
  contactEmail: string | null;
  /** The footer's phone number and address lines (RM-116). */
  contactPhone: string | null;
  contactAddress: string[];
  privacyUrl: string | null;
  accessibilityUrl: string | null;
  /**
   * The hero's photos (RM-114): the first fills the right half, the others follow it in
   * a slideshow. Empty keeps the plain hero.
   */
  heroPhotos: HeroPhoto[];
  /** A photo beside "For students and staff" (RM-114); none keeps the panel plain. */
  insidePhoto: HeroPhoto | null;
}

export interface HeroPhoto {
  src: string;
  /** What the photo shows, for people who can't see it. */
  alt: string;
}

export const DEFAULT_INTRODUCTION =
  "Theses, projects and faculty research that the university has approved for public release, with full text where the authors allow it.";

function setting(value: string | undefined): string | null {
  const trimmed = value?.trim();
  return trimmed ? trimmed : null;
}

function photoFrom(item: unknown): HeroPhoto | null {
  const photo = (item ?? {}) as Partial<Record<keyof HeroPhoto, unknown>>;
  const src = typeof photo.src === "string" ? photo.src.trim() : "";
  const alt = typeof photo.alt === "string" ? photo.alt.trim() : "";
  if (!alt || !(src.startsWith("/") || src.startsWith("https://"))) {
    console.warn("Leaving out a photo without a usable src and alt.");
    return null;
  }
  return { src, alt };
}

function json(name: string, value: string | undefined): unknown {
  const raw = setting(value);
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch {
    console.warn(`${name} is not valid JSON; it is ignored.`);
    return null;
  }
}

/**
 * Reads `VITE_PUBLIC_HERO_PHOTOS`, a JSON list of `{"src", "alt"}`. A photo needs a
 * path on this site or an https address, and a description; anything else is left out
 * with a console warning, so a typo never breaks the homepage.
 */
export function heroPhotosFrom(value: string | undefined): HeroPhoto[] {
  const parsed = json("VITE_PUBLIC_HERO_PHOTOS", value);
  if (parsed === null) return [];
  if (!Array.isArray(parsed)) {
    console.warn("VITE_PUBLIC_HERO_PHOTOS must be a list; no hero photos.");
    return [];
  }
  return parsed.flatMap((item: unknown) => photoFrom(item) ?? []);
}

/** Reads `VITE_PUBLIC_INSIDE_PHOTO`, one JSON `{"src", "alt"}`. */
export function insidePhotoFrom(value: string | undefined): HeroPhoto | null {
  const parsed = json("VITE_PUBLIC_INSIDE_PHOTO", value);
  return parsed === null ? null : photoFrom(parsed);
}

export function publicSiteFromEnv(env: {
  VITE_PUBLIC_INTRODUCTION?: string;
  VITE_PUBLIC_CONTACT_EMAIL?: string;
  VITE_PUBLIC_CONTACT_PHONE?: string;
  VITE_PUBLIC_CONTACT_ADDRESS?: string;
  VITE_PUBLIC_PRIVACY_URL?: string;
  VITE_PUBLIC_ACCESSIBILITY_URL?: string;
  VITE_PUBLIC_HERO_PHOTOS?: string;
  VITE_PUBLIC_INSIDE_PHOTO?: string;
}): PublicSite {
  return {
    introduction: setting(env.VITE_PUBLIC_INTRODUCTION),
    contactEmail: setting(env.VITE_PUBLIC_CONTACT_EMAIL),
    contactPhone: setting(env.VITE_PUBLIC_CONTACT_PHONE),
    // Address lines separated by "|", such as "1 Main Street | Yaoundé, Cameroon".
    contactAddress: (setting(env.VITE_PUBLIC_CONTACT_ADDRESS) ?? "")
      .split("|")
      .map((line) => line.trim())
      .filter(Boolean),
    privacyUrl: setting(env.VITE_PUBLIC_PRIVACY_URL),
    accessibilityUrl: setting(env.VITE_PUBLIC_ACCESSIBILITY_URL),
    heroPhotos: heroPhotosFrom(env.VITE_PUBLIC_HERO_PHOTOS),
    insidePhoto: insidePhotoFrom(env.VITE_PUBLIC_INSIDE_PHOTO),
  };
}
