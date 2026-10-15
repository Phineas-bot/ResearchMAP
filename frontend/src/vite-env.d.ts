/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_INSTITUTION_NAME?: string;
  readonly VITE_INSTITUTION_LOGO_URL?: string;
  readonly VITE_INSTITUTION_ACCENT?: string;
  readonly VITE_PUBLIC_INTRODUCTION?: string;
  readonly VITE_PUBLIC_CONTACT_EMAIL?: string;
  readonly VITE_PUBLIC_CONTACT_PHONE?: string;
  readonly VITE_PUBLIC_CONTACT_ADDRESS?: string;
  readonly VITE_PUBLIC_PRIVACY_URL?: string;
  readonly VITE_PUBLIC_ACCESSIBILITY_URL?: string;
  readonly VITE_PUBLIC_HERO_PHOTOS?: string;
  readonly VITE_PUBLIC_INSIDE_PHOTO?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
