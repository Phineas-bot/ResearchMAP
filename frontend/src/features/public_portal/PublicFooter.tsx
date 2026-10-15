import { useId } from "react";
import { Link } from "react-router-dom";

import { useInstitution } from "../../design/institution";
import { Brand } from "../../ui/Brand";
import type { PublicSite } from "./site";

/** A phone number as a dialable link: digits and a leading plus only. */
function telephone(phone: string): string {
  return "tel:" + phone.replace(/[^+\d]/g, "");
}

/**
 * The public pages' footer (RM-116, approved on #130): ResearchMAP and the institution,
 * the institution's contacts, links to Docs, Privacy and Terms, and the copyright line,
 * whose year follows today's date. Contacts appear only when the deployment sets them.
 */
export function PublicFooter({ site }: { site: PublicSite }) {
  const institution = useInstitution();
  const contactId = useId();
  const linksId = useId();
  const year = new Date().getFullYear();
  const hasContact =
    site.contactAddress.length > 0 || site.contactPhone || site.contactEmail;

  return (
    <footer className="site-footer">
      <div className="home-wrap site-footer__grid">
        <div className="site-footer__brand">
          <Brand home="/" />
          <p>
            Theses, projects and faculty research
            {institution.name ? ` from ${institution.name}` : ""}, published
            once the university approves them for public release.
          </p>
        </div>
        {hasContact ? (
          <section aria-labelledby={contactId}>
            <h2 id={contactId} className="site-footer__title">
              Contact
            </h2>
            <address className="site-footer__contact">
              {site.contactAddress.length ? (
                <span>
                  {site.contactAddress.map((line) => (
                    <span key={line} className="site-footer__line">
                      {line}
                    </span>
                  ))}
                </span>
              ) : null}
              {site.contactPhone ? (
                <a href={telephone(site.contactPhone)}>{site.contactPhone}</a>
              ) : null}
              {site.contactEmail ? (
                <a href={`mailto:${site.contactEmail}`}>{site.contactEmail}</a>
              ) : null}
            </address>
          </section>
        ) : null}
        <nav aria-labelledby={linksId}>
          <h2 id={linksId} className="site-footer__title">
            ResearchMAP
          </h2>
          <ul className="site-footer__links">
            <li>
              <Link to="/docs">Docs</Link>
            </li>
            <li>
              {site.privacyUrl ? (
                <a href={site.privacyUrl}>Privacy</a>
              ) : (
                <Link to="/privacy">Privacy</Link>
              )}
            </li>
            <li>
              <Link to="/terms">Terms</Link>
            </li>
            {site.accessibilityUrl ? (
              <li>
                <a href={site.accessibilityUrl}>Accessibility</a>
              </li>
            ) : null}
          </ul>
        </nav>
      </div>
      <div className="site-footer__bar">
        <div className="home-wrap site-footer__bar-row">
          <span>© {year} ResearchMAP</span>
          {institution.name ? <span>Run by {institution.name}</span> : null}
        </div>
      </div>
    </footer>
  );
}
